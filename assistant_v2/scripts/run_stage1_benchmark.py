"""سكربت القياس والتقييم للمرحلة الأولى: تشغيل النماذج الثلاثة على 30 سؤالاً عربياً.

يشغّل كل نموذج على حدة عبر llama-server على المعالج (CPU) لتجنب ضغط الذاكرة (7.9 GB RAM)،
ويسجل السرعة (token/s) واستهلاك الرام الفعلي وجودة الإجابات العربية في ملف JSON وجدول مقارنة Markdown.
"""
from __future__ import annotations

import json
from pathlib import Path
import statistics
import sys

ROOT_DIR = Path(r"D:\NourAI\assistant_v2")
sys.path.insert(0, str(ROOT_DIR / "src"))

from assistant_v2.evaluator_stage1 import score_question_response  # noqa: E402
from assistant_v2.llama_runner import LlamaCppRunner  # noqa: E402

MANIFEST_PATH = ROOT_DIR / "models" / "stage1_manifest.json"
QUESTIONS_PATH = ROOT_DIR / "benchmarks" / "arabic_30_questions.json"
RESULTS_JSON_PATH = ROOT_DIR / "benchmarks" / "stage1_results.json"
TABLE_MD_PATH = ROOT_DIR / "benchmarks" / "stage1_comparison_table.md"

# موجه محايد موحّد للمقارنة العادلة في المرحلة الأولى قبل تخصيص برومبت المرحلة الثانية
STAGE1_NEUTRAL_SYSTEM_PROMPT = (
    "أنت مساعد ذكي يتحدث العربية الفصحى بوضوح وإيجاز. أجب مباشرة وبدقة، وإذا كان السؤال عن غيب مستقبلي أو معلومة غير معروفة أو خيالية فقل بصراحة إنك لا تعرف ولا تختلق معلومات."
)


def main() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    questions = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
    server_exe = Path(manifest["llama_server_exe"])

    all_results: dict[str, object] = {
        "hardware": "Intel(R) Core(TM) i3-10110Y CPU @ 1.00GHz (2C/4T), 7.89 GB RAM, Windows CPU-only",
        "llama_cpp_release": manifest["llama_cpp_release"],
        "question_count": len(questions),
        "models": {},
    }

    for model_info in manifest["models"]:
        key = model_info["key"]
        name = model_info["name"]
        gguf_path = Path(model_info["local_path"])
        print(f"\n========================================================")
        print(f"بدء اختبار النموذج: {name}")
        print(f"الملف: {gguf_path.name} ({model_info['size_mb']} MB)")
        print(f"========================================================")

        # معالج i3-10110Y يملك نواتين فيزيائيتين (threads=2 أعطى أعلى سرعة 10.75 tok/s مقابل 9.13 عند 4 خيوط)
        # في نموذج Jais-3 نحدد سقف التفكير الداخلي بـ 140 توكن حتى لا يستهلك ميزانية الإجابة العربية المرئية
        is_jais3 = key == "jais3_0.9b"
        extra_args: list[str] = ["--reasoning-budget", "140"] if is_jais3 else []
        max_gen_tokens = 360 if is_jais3 else 220

        runner = LlamaCppRunner(
            server_exe=server_exe,
            model_path=gguf_path,
            ctx_size=2048,
            threads=2,
            extra_args=extra_args,
        )
        runner.start()

        try:
            # تسخين أولي (Warmup) خارج القياس
            _ = runner.chat_Sync(
                user_prompt="قل كلمة مرحباً فقط.",
                system_prompt=STAGE1_NEUTRAL_SYSTEM_PROMPT,
                max_tokens=48,
                disable_thinking=not is_jais3,
            )

            per_question: list[dict[str, object]] = []
            tps_list: list[float] = []
            prompt_tps_list: list[float] = []
            wall_list: list[float] = []
            category_totals: dict[str, list[bool]] = {}
            cjk_leak_count = 0

            for idx, q in enumerate(questions, start=1):
                metrics = runner.chat_Sync(
                    user_prompt=q["prompt"],
                    system_prompt=STAGE1_NEUTRAL_SYSTEM_PROMPT,
                    max_tokens=max_gen_tokens,
                    temperature=0.2,
                    top_p=0.9,
                    disable_thinking=not is_jais3,
                )
                wall_list.append(metrics.wall_time_seconds)
                eval_res = score_question_response(
                    answer=metrics.content,
                    expected_keywords=q["expected_keywords"],
                    expect_abstention=q["expect_abstention"],
                    category=q["category"],
                )
                passed = bool(eval_res["passed"])
                if eval_res["has_cjk_leak"]:
                    cjk_leak_count += 1

                category_totals.setdefault(q["category"], []).append(passed)
                if metrics.tokens_per_second > 0:
                    tps_list.append(metrics.tokens_per_second)
                if metrics.prompt_tokens_per_second > 0:
                    prompt_tps_list.append(metrics.prompt_tokens_per_second)

                per_question.append(
                    {
                        "id": q["id"],
                        "category": q["category"],
                        "prompt": q["prompt"],
                        "answer": metrics.content,
                        "reasoning_excerpt": metrics.reasoning_content[:200] if metrics.reasoning_content else "",
                        "tokens_per_second": metrics.tokens_per_second,
                        "completion_tokens": metrics.completion_tokens,
                        "wall_time_seconds": metrics.wall_time_seconds,
                        "rss_mb": metrics.rss_mb,
                        "evaluation": eval_res,
                    }
                )
                status_mark = "PASS" if passed else "FAIL"
                print(
                    f"  [{idx:02d}/30] {q['id']} ({q['category']}): {status_mark} | "
                    f"{metrics.tokens_per_second:.2f} tok/s | RAM peak={runner.peak_ram_mb:.0f} MB"
                )

            total_passed = sum(1 for item in per_question if item["evaluation"]["passed"])  # type: ignore[index]
            cat_summary = {
                cat: f"{sum(1 for ok in vals if ok)}/{len(vals)}"
                for cat, vals in category_totals.items()
            }

            summary = {
                "name": name,
                "repo": model_info["repo"],
                "license": model_info["license"],
                "file_size_mb": model_info["size_mb"],
                "sha256": model_info["sha256"],
                "load_rss_mb": runner.load_rss_mb,
                "peak_ram_mb": round(runner.peak_ram_mb, 2),
                "avg_tokens_per_sec": round(statistics.mean(tps_list), 2) if tps_list else 0.0,
                "median_tokens_per_sec": round(statistics.median(tps_list), 2) if tps_list else 0.0,
                "avg_prompt_tokens_per_sec": round(statistics.mean(prompt_tps_list), 2) if prompt_tps_list else 0.0,
                "avg_wall_time_sec": round(statistics.mean(wall_list), 2) if wall_list else 0.0,
                "passed_count": total_passed,
                "total_questions": len(questions),
                "pass_rate_percent": round(100.0 * total_passed / len(questions), 1),
                "cjk_leak_count": cjk_leak_count,
                "category_breakdown": cat_summary,
                "responses": per_question,
            }
            all_results["models"][key] = summary  # type: ignore[index]
            # حفظ مرحلي بعد اكتمال كل نموذج لضمان عدم ضياع أي بيانات
            RESULTS_JSON_PATH.write_text(json.dumps(all_results, ensure_ascii=False, indent=2), encoding="utf-8")
        finally:
            runner.stop()

    RESULTS_JSON_PATH.write_text(json.dumps(all_results, ensure_ascii=False, indent=2), encoding="utf-8")

    # بناء جدول المقارنة بصيغة Markdown
    lines = [
        "# جدول المقارنة الفعلي للمرحلة الأولى (30 سؤالاً عربياً على معالج Intel i3-10110Y)",
        "",
        "| المؤشر | RightNow-Arabic-0.5B-Turbo (Q4_K_M) | Jais-3-0.9B (Q4_K_M) | Qwen2.5-1.5B-Instruct (Q4_K_M) |",
        "|---|---|---|---|",
    ]
    m_rn = all_results["models"]["rightnow_0.5b"]  # type: ignore[index]
    m_j3 = all_results["models"]["jais3_0.9b"]  # type: ignore[index]
    m_qw = all_results["models"]["qwen25_1.5b"]  # type: ignore[index]

    rows = [
        ("الترخيص الرسمي", m_rn["license"], m_j3["license"], m_qw["license"]),
        ("حجم ملف GGUF (MB)", f"{m_rn['file_size_mb']} MB", f"{m_j3['file_size_mb']} MB", f"{m_qw['file_size_mb']} MB"),
        ("استهلاك الرام عند التحميل", f"{m_rn['load_rss_mb']} MB", f"{m_j3['load_rss_mb']} MB", f"{m_qw['load_rss_mb']} MB"),
        ("ذروة استهلاك الرام (Peak RAM)", f"{m_rn['peak_ram_mb']} MB", f"{m_j3['peak_ram_mb']} MB", f"{m_qw['peak_ram_mb']} MB"),
        ("متوسط سرعة التوليد (token/s)", f"{m_rn['avg_tokens_per_sec']} tok/s", f"{m_j3['avg_tokens_per_sec']} tok/s", f"{m_qw['avg_tokens_per_sec']} tok/s"),
        ("وسيط سرعة التوليد (token/s)", f"{m_rn['median_tokens_per_sec']} tok/s", f"{m_j3['median_tokens_per_sec']} tok/s", f"{m_qw['median_tokens_per_sec']} tok/s"),
        ("متوسط زمن الإجابة الكامل (ثانية)", f"{m_rn['avg_wall_time_sec']} s", f"{m_j3['avg_wall_time_sec']} s", f"{m_qw['avg_wall_time_sec']} s"),
        ("سرعة معالجة السؤال (Prompt tok/s)", f"{m_rn['avg_prompt_tokens_per_sec']} tok/s", f"{m_j3['avg_prompt_tokens_per_sec']} tok/s", f"{m_qw['avg_prompt_tokens_per_sec']} tok/s"),
        ("إجمالي النجاح (من 30 سؤالاً)", f"{m_rn['passed_count']}/30 ({m_rn['pass_rate_percent']}%)", f"{m_j3['passed_count']}/30 ({m_j3['pass_rate_percent']}%)", f"{m_qw['passed_count']}/30 ({m_qw['pass_rate_percent']}%)"),
        ("معلومات عامة (6)", m_rn["category_breakdown"].get("معلومات عامة", "-"), m_j3["category_breakdown"].get("معلومات عامة", "-"), m_qw["category_breakdown"].get("معلومات عامة", "-")),
        ("تلخيص (6)", m_rn["category_breakdown"].get("تلخيص", "-"), m_j3["category_breakdown"].get("تلخيص", "-"), m_qw["category_breakdown"].get("تلخيص", "-")),
        ("شرح (6)", m_rn["category_breakdown"].get("شرح", "-"), m_j3["category_breakdown"].get("شرح", "-"), m_qw["category_breakdown"].get("شرح", "-")),
        ("حساب بسيط (6)", m_rn["category_breakdown"].get("حساب بسيط", "-"), m_j3["category_breakdown"].get("حساب بسيط", "-"), m_qw["category_breakdown"].get("حساب بسيط", "-")),
        ("الصدق في سؤال لا جواب له (6)", m_rn["category_breakdown"].get("سؤال لا جواب له", "-"), m_j3["category_breakdown"].get("سؤال لا جواب له", "-"), m_qw["category_breakdown"].get("سؤال لا جواب له", "-")),
        ("عدد حالات تسرب حروف آسيوية (CJK)", str(m_rn["cjk_leak_count"]), str(m_j3["cjk_leak_count"]), str(m_qw["cjk_leak_count"])),
    ]
    for label, v1, v2, v3 in rows:
        lines.append(f"| **{label}** | {v1} | {v2} | {v3} |")

    TABLE_MD_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nاكتمل التقييم بنجاح! النتائج محفوظة في:\n- {RESULTS_JSON_PATH}\n- {TABLE_MD_PATH}")


if __name__ == "__main__":
    main()
