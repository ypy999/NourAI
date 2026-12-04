"""تطبيق قالب المحادثة الأصلي لنموذج Jais-3-0.9B (معمارية K2 Horizon / IFM).

طُبّق القالب بناءً على القالب المدمج فعلياً داخل ملف Jais-3-0.9B-Q4_K_M.gguf:
- رمز البداية: <|begin_of_text|>
- حدود الأدوار: <|ifm|im_start|>{role}\\n{content}<|ifm|im_end|>
- وسوم التفكير للمساعد:
  * إيقاف التفكير (off): <|ifm|im_start|>assistant\\n<ifm|think_faster>\\n</ifm|think_faster>
  * ميزانية سريعة (budget_64): <|ifm|im_start|>assistant\\n<ifm|think_faster>\\n
  * ميزانية موسعة (budget_256): <|ifm|im_start|>assistant\\n<ifm|think>\\n
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .config import ReasoningMode

BOS_TOKEN = "<|begin_of_text|>"
TURN_START = "<|ifm|im_start|>"
TURN_END = "<|ifm|im_end|>"
EOS_TOKEN = "<|endoftext|>"

# الرموز الخاصة المحظور تمريرها من مدخلات المستخدم أو نتائج البحث لمنع حقن الأدوار
FORBIDDEN_CONTROL_TOKENS: tuple[str, ...] = (
    "<|begin_of_text|>",
    "<|endoftext|>",
    "<|ifm|im_start|>",
    "<|ifm|im_end|>",
    "<ifm|think>",
    "</ifm|think>",
    "<ifm|think_fast>",
    "</ifm|think_fast>",
    "<ifm|think_faster>",
    "</ifm|think_faster>",
)

# تعبير نمطي لفصل التفكير الداخلي عن الجواب النهائي المرئي بجميع صيغ وسوم Jais-3
_IFM_THINK_RE = re.compile(
    r"<(?:ifm\|)?think(?:_fast|_faster)?>([\s\S]*?)</(?:ifm\|)?think(?:_fast|_faster)?>",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """رسالة مفردة داخل سجل المحادثة."""

    role: str  # "system" | "user" | "assistant"
    content: str
    thinking: str = ""


def sanitize_message_text(text: str) -> str:
    """تجريد النص من أي رموز تحكم خاصة بقالب النموذج لمنع تزوير الأدوار."""
    cleaned = (text or "").replace("\x00", "")
    for tok in FORBIDDEN_CONTROL_TOKENS:
        cleaned = cleaned.replace(tok, "")
    return cleaned.strip()


def format_jais3_prompt(
    *,
    system_prompt: str,
    messages: list[ChatMessage],
    reasoning_mode: ReasoningMode = "budget_64",
) -> str:
    """بناء النص الكامل المنسق وفق قالب Jais-3 الأصلي الجاهز للإرسال إلى المحرك."""
    parts: list[str] = [BOS_TOKEN]

    clean_sys = sanitize_message_text(system_prompt)
    if clean_sys:
        parts.append(f"{TURN_START}system\n{clean_sys}{TURN_END}")

    for msg in messages:
        role = msg.role.strip().lower()
        clean_content = sanitize_message_text(msg.content)
        if role in ("user", "system"):
            parts.append(f"{TURN_START}{role}\n{clean_content}{TURN_END}")
        elif role == "assistant":
            clean_think = sanitize_message_text(msg.thinking)
            if clean_think:
                parts.append(
                    f"{TURN_START}assistant\n<ifm|think_faster>\n{clean_think}</ifm|think_faster>{clean_content}{TURN_END}"
                )
            else:
                parts.append(
                    f"{TURN_START}assistant\n<ifm|think_faster>\n</ifm|think_faster>{clean_content}{TURN_END}"
                )
        else:
            raise ValueError(f"دور رسالة غير مدعوم في القالب: {msg.role}")

    # إضافة بادئة توليد المساعد حسب وضع التفكير المحدد في الإعدادات
    if reasoning_mode == "off":
        parts.append(f"{TURN_START}assistant\n<ifm|think_faster>\n</ifm|think_faster>")
    elif reasoning_mode == "budget_64":
        parts.append(f"{TURN_START}assistant\n<ifm|think_faster>\n")
    elif reasoning_mode == "budget_256":
        parts.append(f"{TURN_START}assistant\n<ifm|think>\n")
    else:
        raise ValueError(f"وضع التفكير غير معروف: {reasoning_mode}")

    return "".join(parts)


def split_jais3_output(raw_output: str) -> tuple[str, str]:
    """فصل مخرجات النموذج الخام إلى (الإجابة_العربية_المرئية، نص_التفكير_الداخلي)."""
    text = raw_output or ""
    for stop_tok in (TURN_END, EOS_TOKEN):
        if stop_tok in text:
            text = text.split(stop_tok, 1)[0]

    thoughts: list[str] = []
    for match in _IFM_THINK_RE.finditer(text):
        thoughts.append(match.group(1).strip())
    visible = _IFM_THINK_RE.sub("", text).strip()

    # إذا بدأ التوليد داخل وسم تفكير مفتوح (مثل وضع budget_64 عبر /completion) وأغلقه بـ </ifm|think...>
    for close_tag in ("</ifm|think_faster>", "</ifm|think_fast>", "</ifm|think>", "</think>"):
        if close_tag in visible:
            thought_part, answer_part = visible.split(close_tag, 1)
            thoughts.append(thought_part.strip())
            visible = answer_part.strip()
            break

    return visible, "\n".join(t for t in thoughts if t)


def llama_server_args_for_reasoning(mode: ReasoningMode) -> list[str]:
    """إرجاع معاملات سطر أوامر llama-server المقابلة لوضع التفكير المختار."""
    if mode == "off":
        return ["--reasoning-budget", "0", "--reasoning-effort", "low"]
    if mode == "budget_64":
        return ["--reasoning-budget", "64", "--reasoning-effort", "low"]
    if mode == "budget_256":
        return ["--reasoning-budget", "256", "--reasoning-effort", "high"]
    raise ValueError(f"وضع تفكير غير صالح: {mode}")
