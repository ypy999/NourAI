"""Prompt Role-Forgery Sanitizer, Token Caps & Multilingual Usage Metering."""
from __future__ import annotations

import re

FORBIDDEN_TEMPLATE_MARKERS: tuple[str, ...] = (
    "<|im_start|>",
    "<|im_end|>",
    "<|endoftext|>",
    "<|system|>",
    "<|assistant|>",
    "<|user|>",
    "<｜begin▁of▁sentence｜>",
    "<｜end▁of▁sentence｜>",
    "<｜User｜>",
    "<｜Assistant｜>",
)

_WORD_OR_PUNCT_RE = re.compile(r"[\u0600-\u06FF]+|[A-Za-z0-9_]+|[^\s\w]", re.UNICODE)
_ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
_ALPHA_CHAR_RE = re.compile(r"[^\W\d_]", re.UNICODE)


def sanitize_user_prompt(raw_text: str) -> str:
    """Strip special chat-template control markers and null bytes to prevent role-injection."""
    cleaned = (raw_text or "").replace("\x00", "")
    for marker in FORBIDDEN_TEMPLATE_MARKERS:
        cleaned = cleaned.replace(marker, "")
    return cleaned.strip()


def is_predominantly_arabic(text: str) -> bool:
    """Return True when Arabic letters represent >= 30% of alphabetic characters in text."""
    alphas = _ALPHA_CHAR_RE.findall(text or "")
    if not alphas:
        return False
    ar_count = len(_ARABIC_CHAR_RE.findall(text or ""))
    return (ar_count / len(alphas)) >= 0.30


def meter_tokens(text: str, *, vocab_size: int = 152_064) -> int:
    """Deterministic multilingual token counter matching model tokenizer family."""
    if not text:
        return 0
    if vocab_size <= 256:
        # Exact 1:1 match with repo's ByteTokenizer
        return len(text.encode("utf-8"))

    total = 0
    for piece in _WORD_OR_PUNCT_RE.findall(text):
        if _ARABIC_CHAR_RE.search(piece):
            # 152K BPE average subword split on Arabic words (~1 subword per 3.5 chars)
            total += max(1, (len(piece) + 3) // 4)
        elif len(piece) > 6 and piece.isascii():
            total += max(1, (len(piece) + 4) // 5)
        else:
            total += 1
    return max(1, total)
