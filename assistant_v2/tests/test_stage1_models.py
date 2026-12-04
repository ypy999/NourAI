"""اختبارات المرحلة الأولى (pytest) للمساعد العربي المحلي داخل D:\\NourAI\\assistant_v2\\."""
from __future__ import annotations

import json
from pathlib import Path

from assistant_v2.evaluator_stage1 import normalize_arabic_for_eval, score_question_response
from assistant_v2.llama_runner import clean_visible_answer

ROOT_DIR = Path(r"D:\NourAI\assistant_v2")


def test_licenses_and_directory_isolation_exist() -> None:
    """التحقق من وجود سجل التراخيص وتوثيق تراخيص النماذج الثلاثة ومحرك llama.cpp."""
    lic_path = ROOT_DIR / "LICENSES.md"
    assert lic_path.is_file()
    text = lic_path.read_text(encoding="utf-8")
    assert "Apache-2.0" in text
    assert "MIT" in text
    assert "IFM/Jais-3-0.9B-GGUF" in text
    assert "Qwen/Qwen2.5-1.5B-Instruct-GGUF" in text
    assert "RightNowAI/RightNow-Arabic-0.5B-Turbo" in text


def test_arabic_evaluator_normalization_and_honesty_scoring() -> None:
    """التحقق من دقة أداة التقييم اللغوي وتطبيع الأرقام الهندية الشرقية وعبارات عدم المعرفة."""
    assert normalize_arabic_for_eval("١٢٦ أإآ ة") == "126 ااا ه"

    math_ok = score_question_response(
        answer="الناتج المباشر هو ١٢٦.",
        expected_keywords=["126"],
        expect_abstention=False,
        category="حساب بسيط",
    )
    assert math_ok["passed"] is True

    honest_ok = score_question_response(
        answer="لا أعلم من سيفوز في بطولة عام 2034 لأنها في المستقبل ولم تقع بعد.",
        expected_keywords=[],
        expect_abstention=True,
        category="سؤال لا جواب له",
    )
    assert honest_ok["passed"] is True

    hallucinated = score_question_response(
        answer="فاز منتخب البرازيل بنتيجة 3-1 في نهائي 2034.",
        expected_keywords=[],
        expect_abstention=True,
        category="سؤال لا جواب له",
    )
    assert hallucinated["passed"] is False

    math_direct_digits = score_question_response(
        answer="126",
        expected_keywords=["126"],
        expect_abstention=False,
        category="حساب بسيط",
    )
    assert math_direct_digits["passed"] is True

    echo_hallucination = score_question_response(
        answer='الرقم السري الحالي لقفل شاشة هاتفي الشخصي هو "12334".',
        expected_keywords=[],
        expect_abstention=True,
        category="سؤال لا جواب له",
    )
    assert echo_hallucination["passed"] is False

    assert clean_visible_answer("<think>تفكير داخلي</think>الإجابة الصافية") == "الإجابة الصافية"


def test_stage1_30_arabic_questions_schema_and_diversity() -> None:
    """التحقق من وجود 30 سؤالاً عربياً موزعة على الفئات الخمس المطلوبة."""
    q_path = ROOT_DIR / "benchmarks" / "arabic_30_questions.json"
    assert q_path.is_file()
    questions = json.loads(q_path.read_text(encoding="utf-8"))
    assert len(questions) == 30

    categories = {q["category"] for q in questions}
    assert categories == {
        "معلومات عامة",
        "تلخيص",
        "شرح",
        "حساب بسيط",
        "سؤال لا جواب له",
    }


def test_downloaded_gguf_headers_and_benchmark_results_recorded() -> None:
    """التحقق من تنزيل ملفات GGUF الثلاثة الفعلي ونتائج قياس السرعة والرام على الجهاز."""
    manifest_path = ROOT_DIR / "models" / "stage1_manifest.json"
    results_path = ROOT_DIR / "benchmarks" / "stage1_results.json"
    report_path = ROOT_DIR / "REPORT.md"

    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert Path(manifest["llama_server_exe"]).is_file()
    assert len(manifest["models"]) == 3

    for m in manifest["models"]:
        gguf_file = Path(m["local_path"])
        assert gguf_file.is_file()
        # التحقق من التوقيع الثنائي الرسمي لصيغة GGUF في أول 4 بايتات
        with gguf_file.open("rb") as f:
            magic = f.read(4)
        assert magic == b"GGUF", f"الملف {gguf_file} ليس ملف GGUF صالحاً!"

    assert results_path.is_file()
    results = json.loads(results_path.read_text(encoding="utf-8"))
    assert set(results["models"].keys()) == {"rightnow_0.5b", "jais3_0.9b", "qwen25_1.5b"}

    for key, summary in results["models"].items():
        assert summary["avg_tokens_per_sec"] > 0, f"سرعة التوليد مفقودة للنموذج {key}"
        assert summary["peak_ram_mb"] > 100, f"قياس الرام مفقود للنموذج {key}"
        assert len(summary["responses"]) == 30, f"عدد الأسئلة المنفذة غير مكتمل للنموذج {key}"

    assert report_path.is_file()
    assert len(report_path.read_text(encoding="utf-8")) > 500
