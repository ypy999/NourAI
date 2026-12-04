"""Internal HMAC-SHA256 + Timestamp + Nonce authentication & OpenAI-compatible protocol for AI Inference Gateway."""
from __future__ import annotations

import hashlib
import hmac
import time


def sign_gateway_request(
    *,
    secret: str,
    timestamp: int,
    nonce: str,
    reservation_id: str,
    raw_body: bytes,
) -> str:
    body_sha = hashlib.sha256(raw_body).hexdigest()
    canonical = f"{timestamp}.{nonce}.{reservation_id}.{body_sha}".encode("ascii")
    return hmac.new(secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()


def verify_gateway_request(
    *,
    secret: str,
    timestamp: int,
    nonce: str,
    reservation_id: str,
    raw_body: bytes,
    signature: str,
    seen_nonces: set[str] | None = None,
    max_skew_seconds: int = 30,
    now_ts: int | None = None,
) -> bool:
    current = int(time.time()) if now_ts is None else int(now_ts)
    if abs(current - int(timestamp)) > max_skew_seconds:
        return False
    if not nonce or len(nonce) < 16:
        return False
    if seen_nonces is not None and nonce in seen_nonces:
        return False
    expected = sign_gateway_request(
        secret=secret,
        timestamp=timestamp,
        nonce=nonce,
        reservation_id=reservation_id,
        raw_body=raw_body,
    )
    if not hmac.compare_digest(signature, expected):
        return False
    if seen_nonces is not None:
        seen_nonces.add(nonce)
    return True
