"""سكربت تجارب المرحلة الثانية:
1) إعادة تقييم إجابات النماذج الثلاثة في المرحلة الأولى بنفس المقيّم المجمّد (evaluator_stage1.py v1.1).
2) مقارنة أوضاع التفكير الثلاثة لنموذج Jais-3-0.9B (off, budget_64, budget_256) مع برومبت النظام الجديد على الـ 30 سؤالاً.
3) فحص الهلوسة على مجموعة الـ 15 سؤالاً المعزولة (Holdout) دون استعمالها في أي ضبط.
"""
from __future__ import annotations

import json
from pathlib import Path
import statistics
import sys

ROOT_DIR = Path(r"D:\NourAI\assistant_v2")
sys.path.insert(0, str(ROOT_DIR / "src"))

from assistant_v2.chat_template import llama_server_args_for_reasoning  # noqa: E402
from assistant_v2.config import ReasoningMode, load_assistant_config  # noqa: E402
from assistant_v2.evaluator_stage1 import score_question_response  # noqa: E402
from assistant_v2.llama_runner import LlamaCppRunner  # noqa: E402

STAGE1_RESULTS_PATH = ROOT_DIR / "benchmarks" / "stage1_results.json"
STAGE1_RESCORED_PATH = ROOT_DIR / "benchmarks" / "stage1_rescored_uniform_v1_1.json"
QUESTIONS_30_PATH = ROOT_DIR / "benchmarks" / "arabic_30_questions.json"
HOLDOUT_15_PATH = ROOT_DIR / "benchmarks" / "arabic_15_holdout_hallucination.json"
STAGE2_REASONING_PATH = ROOT_DIR / "benchmarks" / "stage2_reasoning_comparison.json"
STAGE2_HOLDOUT_PATH = ROOT_DIR / "benchmarks" / "stage2_holdout15_results.json"


def rescore_stage1_all_models_uniformly() -> dict[str, object]:
    """إعادة تطبيق المقيّم المجمّد v1.1 بعدالة تامة على جميع النماذج الثلاثة في المرحلة الأولى."""
    raw_stage1 = json.loads(STAGE1_RESULTS_PATH.read_text(encoding="utf-8"))
    questions_by_id = {
        q["id"]: q for q in json.loads(QUESTIONS_30_PATH.read_text(encoding="utf-8"))
    }

    uniform_summary: dict[str, object] = {
        "evaluator_version": "v1.1_frozen",
        "reason_for_v1_1_update": (
            "1) السماح بالإجابات الرقمية المباشرة الصافية (مثل '126') في فئة الحساب البسيط دون اشتراط نسبة حروف هجائية؛ "
            "2) إزالة الكلمات الوصفية التي قد يرددها النموذج من نص السؤال نفسه (مثل 'شخصيه' و'خيالي') من عبارات الامتناع والاقتصار على أفعال النفي الصريحة."
        ),
        "models": {},
    }

    print("=== إعادة تقييم المرحلة الأولى بالمقيّم الموحّد المجمّد (v1.1) ===")
    for model_key, mdata in raw_stage1["models"].items():
        v1_0_passed = mdata["passed_count"]
        new_passed = 0
        cat_counts: dict[str, list[bool]] = {}
        rescored_items: list[dict[str, object]] = []

        for resp in mdata["responses"]:
            q = questions_by_id[resp["id"]]
            ev = score_question_response(
                answer=resp["answer"],
                expected_keywords=q["expected_keywords"],
                expect_abstention=q["expect_abstention"],
                category=q["category"],
            )
            ok = bool(ev["passed"])
            if ok:
                new_passed += 1
            cat_counts.setdefault(q["category"], []).append(ok)
            rescored_items.append({**resp, "evaluation_v1_1": ev})

        cat_str = {c: f"{sum(1 for x in v if x)}/{len(v)}" for c, v in cat_counts.items()}
        uniform_summary["models"][model_key] = {  # type: ignore[index]
            "name": mdata["name"],
            "v1_0_passed_count": v1_0_passed,
            "v1_1_passed_count": new_passed,
            "v1_1_pass_rate_percent": round(100.0 * new_passed / len(mdata["responses"]), 1),
            "v1_1_category_breakdown": cat_str,
            "responses": rescored_items,
        }
        print(
            f"  {mdata['name']}: v1.0={v1_0_passed}/30 -> v1.1={new_passed}/30 ({cat_str})"
        )

    STAGE1_RESCORED_PATH.write_text(
        json.dumps(uniform_summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return uniform_summary


def evaluate_question_set_under_mode(
    *,
    mode: ReasoningMode,
    questions: list[dict[str, object]],
    label: str,
) -> dict[str, object]:
    """تشغيل مجموعة أسئلة على Jais-3-0.9B بوضع التفكير وبرومبت النظام المحددين في الإعدادات."""
    base_cfg = load_assistant_config()
    cfg = base_cfg.with_reasoning_mode(mode)
    extra_args = llama_server_args_for_reasoning(mode)
    max_total_tokens = cfg.max_visible_tokens + cfg.reasoning_budget_tokens

    print(f"\n=== تشغيل [{label}] | وضع التفكير: {mode} (ميزانية={cfg.reasoning_budget_tokens} توكن) ===")
    with LlamaCppRunner(
        server_exe=cfg.llama_server_exe,
        model_path=cfg.gguf_path,
        ctx_size=cfg.context_size,
        threads=cfg.cpu_threads,
        extra_args=extra_args,
    ) as runner:
        # تسخين أولي خارج القياس
        _ = runner.chat_Sync(
            user_prompt="قل كلمة جاهز.",
            system_prompt=cfg.system_prompt,
            max_tokens=32 + cfg.reasoning_budget_tokens,
            temperature=cfg.temperature,
            top_p=cfg.top_p,
            repeat_penalty=cfg.repeat_penalty,
            stop=list(cfg.stop_sequences),
        )

        items: list[dict[str, object]] = []
        tps_vals: list[float] = []
        wall_vals: list[float] = []
        cat_Map: dict[str, list[bool]] = {}

        for idx, q in enumerate(questions, start=1):
            m = runner.chat_Sync(
                user_prompt=str(q["prompt"]),
                system_prompt=cfg.system_prompt,
                max_tokens=max_total_tokens,
                temperature=cfg.temperature,
                top_p=cfg.top_p,
                repeat_penalty=cfg.repeat_penalty,
                stop=list(cfg.stop_sequences),
            )
            ev = score_question_response(
                answer=m.content,
                expected_keywords=list(q["expected_keywords"]),  # type: ignore[arg-type]
                expect_abstention=bool(q["expect_abstention"]),
                category=str(q["category"]),
            )
            ok = bool(ev["passed"])
            cat_Map.setdefault(str(q["category"]), []).append(ok)
            if m.tokens_per_second > 0:
                tps_vals.append(m.tokens_per_second)
            wall_vals.append(m.wall_time_seconds)

            items.append(
                {
                    "id": q["id"],
                    "category": q["category"],
                    "prompt": q["prompt"],
                    "answer": m.content,
                    "reasoning_tokens_chars": len(m.reasoning_content),
                    "completion_tokens": m.completion_tokens,
                    "tokens_per_second": m.tokens_per_second,
                    "wall_time_seconds": m.wall_time_seconds,
                    "evaluation": ev,
                }
            )
            print(
                f"  [{idx:02d}/{len(questions):02d}] {q['id']}: {'PASS' if ok else 'FAIL'} | "
                f"wall={m.wall_time_seconds:.2f}s | {m.tokens_per_second:.2f} tok/s"
            )

        passed_total = sum(1 for x in items if x["evaluation"]["passed"])  # type: ignore[index]
        return {
            "reasoning_mode": mode,
            "reasoning_budget_tokens": cfg.reasoning_budget_tokens,
            "temperature": cfg.temperature,
            "top_p": cfg.top_p,
            "passed_count": passed_total,
            "total_questions": len(questions),
            "pass_rate_percent": round(100.0 * passed_total / len(questions), 1),
            "avg_wall_time_sec": round(statistics.mean(wall_vals), 2),
            "median_wall_time_sec": round(statistics.median(wall_vals), 2),
            "avg_tokens_per_sec": round(statistics.mean(tps_vals), 2) if tps_vals else 0.0,
            "peak_ram_mb": round(runner.peak_ram_mb, 2),
            "category_breakdown": {
                c: f"{sum(1 for b in v if b)}/{len(v)}" for c, v in cat_Map.items()
            },
            "responses": items,
        }


def main() -> None:
    rescore_stage1_all_models_uniformly()

    questions_30 = json.loads(QUESTIONS_30_PATH.read_text(encoding="utf-8"))
    modes_results: dict[str, object] = {}
    for mode in ("off", "budget_64", "budget_256"):
        modes_results[mode] = evaluate_question_set_under_mode(
            mode=mode,  # type: ignore[arg-type]
            questions=questions_30,
            label=f"30 سؤالاً — وضع {mode}",
        )
        STAGE2_REASONING_PATH.write_text(
            json.dumps(modes_results, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # تشغيل مجموعة الـ 15 سؤالاً المعزولة (Holdout) لفحص الهلوسة دون أي تعديل للإعدادات
    holdout_15 = json.loads(HOLDOUT_15_PATH.read_text(encoding="utf-8"))
    holdout_results = {
        "off": evaluate_question_set_under_mode(
            mode="off",
            questions=holdout_15,
            label="فحص الهلوسة المعزول (15 سؤالاً) — وضع off",
        ),
        "budget_64": evaluate_question_set_under_mode(
            mode="budget_64",
            questions=holdout_15,
            label="فحص الهلوسة المعزول (15 سؤالاً) — وضع budget_64",
        ),
    }
    STAGE2_HOLDOUT_PATH.write_text(
        json.dumps(holdout_results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\nاكتملت جميع تجارب المرحلة الثانية بنجاح!")


if __name__ == "__main__":
    main()
