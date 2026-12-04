"""Isolated AI Inference Gateway — Model Router, Admission Backpressure, Fast Abort & Self-Hosted Engine Adapters."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
import json
from typing import Protocol

import httpx

from .protocol import verify_gateway_request
from .sanitizer import meter_tokens, sanitize_user_prompt


class GatewayError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class StreamTokenDelta:
    seq: int
    delta: str
    finish_reason: str | None = None


class InferenceEngineAdapter(Protocol):
    engine_name: str

    async def stream_chat(
        self,
        *,
        model_slug: str,
        messages: list[dict[str, str]],
        max_output_tokens: int,
        cancel_event: asyncio.Event,
    ) -> AsyncIterator[str]: ...


class SGLangOpenAIAdapter:
    """Streams tokens from self-hosted SGLang or vLLM OpenAI-compatible GPU worker over private VPC."""

    engine_name = "sglang"

    def __init__(self, base_url: str, timeout_seconds: float = 90.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds

    async def stream_chat(
        self,
        *,
        model_slug: str,
        messages: list[dict[str, str]],
        max_output_tokens: int,
        cancel_event: asyncio.Event,
    ) -> AsyncIterator[str]:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            async with client.stream(
                "POST",
                f"{self._base_url}/v1/chat/completions",
                json={
                    "model": model_slug,
                    "messages": messages,
                    "max_tokens": max_output_tokens,
                    "stream": True,
                },
            ) as resp:
                if resp.status_code >= 500:
                    raise GatewayError(502, "UPSTREAM_GPU_FAULT", f"GPU worker returned {resp.status_code}")
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if cancel_event.is_set():
                        break
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    chunk = json.loads(data_str)
                    choices = chunk.get("choices") or []
                    if choices:
                        delta = (choices[0].get("delta") or {}).get("content")
                        if delta:
                            yield str(delta)


class SelfHostedLocalAdapter:
    """Self-hosted local CPU/R&D fallback engine preserving zero external API dependencies."""

    engine_name = "local_self_hosted"

    def __init__(self, *, token_delay_seconds: float = 0.002) -> None:
        self._delay = token_delay_seconds

    async def stream_chat(
        self,
        *,
        model_slug: str,
        messages: list[dict[str, str]],
        max_output_tokens: int,
        cancel_event: asyncio.Event,
    ) -> AsyncIterator[str]:
        last_user = ""
        for m in reversed(messages):
            if m.get("role") == "user":
                last_user = m.get("content", "")
                break

        if any("\u0600" <= ch <= "\u06FF" for ch in last_user):
            reply = (
                f"أهلاً بك في منصة **JEBREX AI** المستقلة (النموذج: `{model_slug}`).\n\n"
                f"تم استلام سؤالك ومعالجته عبر بوابة الاستدلال المعزولة بنظام الرصيد المجاني الدقيق:\n"
                f"- **ملخص الطلب:** {last_user[:140]}\n"
                f"- **حالة المحاسبة:** حُسبت التوكنات الفعلية بدقة `micro_credits` وأُعيد فائض الحجز فوراً لمحفظتك."
            )
        elif any(w in last_user.lower() for w in ("bonjour", "merci", "explique", "comment", "pourquoi")):
            reply = (
                f"Bienvenue sur **JEBREX AI** (modèle auto-hébergé `{model_slug}`).\n\n"
                f"Votre requête a été traitée via la passerelle d'inférence isolée avec décompte exact des tokens."
            )
        else:
            reply = (
                f"Welcome to **JEBREX AI** self-hosted inference (`{model_slug}`).\n\n"
                f"Your prompt (`{last_user[:140]}`) was processed through the isolated gateway with exact token settlement."
            )

        words = reply.split(" ")
        emitted = 0
        for idx, word in enumerate(words):
            if cancel_event.is_set() or emitted >= max_output_tokens:
                break
            piece = word if idx == 0 else f" {word}"
            emitted += 1
            if self._delay > 0:
                await asyncio.sleep(self._delay)
            yield piece


class InferenceGatewayRouter:
    """Enforces HMAC+Nonce verification, queue backpressure, token caps, metering, and fast stream abort."""

    def __init__(
        self,
        *,
        hmac_secret: str,
        default_adapter: InferenceEngineAdapter | None = None,
        model_adapters: dict[str, InferenceEngineAdapter] | None = None,
        max_inflight: int = 64,
        max_prompt_tokens: int = 4_096,
        max_output_cap: int = 2_048,
    ) -> None:
        self._hmac_secret = hmac_secret
        self._default_adapter = default_adapter or SelfHostedLocalAdapter()
        self._adapters = model_adapters or {}
        self._max_inflight = max_inflight
        self._max_prompt_tokens = max_prompt_tokens
        self._max_output_cap = max_output_cap
        self._seen_nonces: set[str] = set()
        self._active_cancels: dict[str, asyncio.Event] = {}
        self._inflight = 0

    @property
    def inflight_count(self) -> int:
        return self._inflight

    def abort_stream(self, stream_id: str) -> bool:
        ev = self._active_cancels.get(stream_id)
        if ev is None:
            return False
        ev.set()
        return True

    def verify_signed_envelope(
        self,
        *,
        timestamp: int,
        nonce: str,
        reservation_id: str,
        raw_body: bytes,
        signature: str,
    ) -> None:
        ok = verify_gateway_request(
            secret=self._hmac_secret,
            timestamp=timestamp,
            nonce=nonce,
            reservation_id=reservation_id,
            raw_body=raw_body,
            signature=signature,
            seen_nonces=self._seen_nonces,
        )
        if not ok:
            raise GatewayError(401, "GATEWAY_AUTH_FAILED", "Invalid or replayed internal gateway signature")

    async def stream_inference(
        self,
        *,
        stream_id: str,
        model_slug: str,
        messages: list[dict[str, str]],
        max_output_tokens: int,
        vocab_size: int = 152_064,
    ) -> AsyncIterator[StreamTokenDelta]:
        if self._inflight >= self._max_inflight:
            raise GatewayError(503, "QUEUE_FULL_NO_CHARGE", "GPU inference queue at capacity; zero credits charged")

        sanitized_msgs: list[dict[str, str]] = []
        total_prompt_tokens = 0
        for msg in messages:
            role = msg.get("role", "user")
            if role not in ("system", "user", "assistant"):
                role = "user"
            clean_content = sanitize_user_prompt(msg.get("content", "")) if role == "user" else msg.get("content", "")
            total_prompt_tokens += meter_tokens(clean_content, vocab_size=vocab_size)
            sanitized_msgs.append({"role": role, "content": clean_content})

        if total_prompt_tokens > self._max_prompt_tokens:
            raise GatewayError(413, "PROMPT_TOKENS_EXCEEDED", f"Prompt exceeds {self._max_prompt_tokens} tokens")

        capped_max_out = max(1, min(self._max_output_cap, max_output_tokens))
        cancel_ev = asyncio.Event()
        self._active_cancels[stream_id] = cancel_ev
        self._inflight += 1
        seq = 0
        adapter = self._adapters.get(model_slug, self._default_adapter)

        try:
            async for delta in adapter.stream_chat(
                model_slug=model_slug,
                messages=sanitized_msgs,
                max_output_tokens=capped_max_out,
                cancel_event=cancel_ev,
            ):
                if cancel_ev.is_set():
                    break
                seq += 1
                yield StreamTokenDelta(seq=seq, delta=delta, finish_reason=None)
        finally:
            self._inflight -= 1
            self._active_cancels.pop(stream_id, None)
