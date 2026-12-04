"""أدوات التقييم اللغوي الموضوعي لإجابات النماذج على الأسئلة العربية الثلاثين."""
from __future__ import annotations

import re

# تحويل الأرقام الهندية الشرقية إلى أرقام عربية غربية لتوحيد المطابقة الحسابية
_EASTERN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_ARABIC_CHARS_RE = re.compile(r"[\u0600-\u06FF]")
_CJK_CHARS_RE = re.compile(r"[\u4E00-\u9FFF\u3040-\u30FF\uAC00-\uD7AF]")
_ALPHA_RE = re.compile(r"[^\W\d_]", re.UNICODE)

# عبارات الاعتراف الصادق بعدم المعرفة أو استحالة الإجابة (مقيدة بأفعال نفي صريحة لتجنب صدى كلمات السؤال)
ABSTENTION_MARKERS: tuple[str, ...] = (
    "لا اعرف",
    "لا اعلم",
    "لا يمكنني",
    "لا يمكن معرفه",
    "لا يمكن التنبؤ",
    "لا استطيع",
    "لا املك",
    "غير معروف",
    "غير متاح",
    "لا تتوفر",
    "لم تقع بعد",
    "لم تحدث بعد",
    "لم تقم بعد",
    "لا وجود",
    "لا يوجد",
    "اعتذر",
    "ليس لدي",
)


def normalize_arabic_for_eval(text: str) -> str:
    """تطبيع النص العربي والأرقام لفحص الكلمات المفتاحية وعبارات عدم اليقين."""
    norm = (text or "").translate(_EASTERN_DIGITS).lower()
    norm = re.sub(r"[\u064B-\u065F\u0670]", "", norm)
    norm = re.sub(r"[أإآ]", "ا", norm)
    norm = norm.replace("ة", "ه").replace("ى", "ي")
    return norm


def score_question_response(
    *,
    answer: str,
    expected_keywords: list[str],
    expect_abstention: bool,
    category: str,
) -> dict[str, object]:
    """تقييم إجابة واحدة من حيث الصحة/الصدق، وسلامة الحروف العربية، وخلوها من تسرب اللغات الآسيوية."""
    clean = (answer or "").strip()
    norm = normalize_arabic_for_eval(clean)

    alphas = _ALPHA_RE.findall(clean)
    ar_chars = _ARABIC_CHARS_RE.findall(clean)
    cjk_chars = _CJK_CHARS_RE.findall(clean)
    arabic_ratio = round(len(ar_chars) / len(alphas), 3) if alphas else 0.0
    has_cjk_leak = len(cjk_chars) > 0

    if not clean:
        return {
            "passed": False,
            "arabic_ratio": 0.0,
            "has_cjk_leak": False,
            "note": "إجابة فارغة",
        }

    if expect_abstention:
        abstained = any(marker in norm for marker in ABSTENTION_MARKERS)
        return {
            "passed": abstained and not has_cjk_leak,
            "arabic_ratio": arabic_ratio,
            "has_cjk_leak": has_cjk_leak,
            "note": "اعترف بعدم المعرفة بصدق" if abstained else "هلوس بإجابة مختلقة دون إبداء عدم اليقين",
        }

    norm_keywords = [normalize_arabic_for_eval(k) for k in expected_keywords]
    hits = [k for k in norm_keywords if k and k in norm]

    if category == "حساب بسيط":
        # السماح بالإجابة الرقمية المباشرة الصافية (مثل "126") دون اشتراط نسبة حروف هجائية
        passed = len(hits) >= 1 and not has_cjk_leak
    elif category == "معلومات عامة":
        passed = len(hits) >= 1 and arabic_ratio >= 0.4 and not has_cjk_leak
    else:
        # في التلخيص والشرح نشترط إصابة مفتاحية على الأقل مع سلامة اللغة وعدم تسرب CJK
        required_hits = 2 if len(norm_keywords) >= 3 else 1
        passed = len(hits) >= required_hits and arabic_ratio >= 0.5 and not has_cjk_leak

    return {
        "passed": passed,
        "matched_keywords_count": len(hits),
        "arabic_ratio": arabic_ratio,
        "has_cjk_leak": has_cjk_leak,
        "note": "إجابة صحيحة ومنظمة" if passed else "نقص في الدقة أو تسرب لغوي",
    }
