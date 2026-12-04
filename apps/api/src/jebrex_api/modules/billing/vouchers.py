"""Cryptographic voucher code generation & SHA-256 hashing for manageable/revocable top-up vouchers."""
from __future__ import annotations

import hashlib
import re
import secrets

VOUCHER_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # unambiguous uppercase Crockford-style


def normalize_voucher_code(raw_code: str) -> str:
    cleaned = re.sub(r"[\s\-]+", "", (raw_code or "").strip().upper())
    if len(cleaned) < 12 or len(cleaned) > 32 or not cleaned.isalnum():
        raise ValueError("invalid voucher code format")
    return cleaned


def hash_voucher_code(raw_code: str) -> str:
    normalized = normalize_voucher_code(raw_code)
    return hashlib.sha256(normalized.encode("ascii")).hexdigest()


def generate_voucher_code(prefix: str = "JBX") -> tuple[str, str, str]:
    """Return `(formatted_plaintext_code, sha256_hash, masked_prefix_hint)`.

    Plaintext code is shown ONCE to the authorized administrator and never stored in DB.
    """
    clean_prefix = re.sub(r"[^A-Z0-9]", "", prefix.upper())[:4] or "JBX"
    groups = ["".join(secrets.choice(VOUCHER_ALPHABET) for _ in range(4)) for _ in range(4)]
    formatted = f"{clean_prefix}-{'-'.join(groups)}"
    digest = hash_voucher_code(formatted)
    hint = f"{clean_prefix}-{groups[0]}-****"
    return formatted, digest, hint
