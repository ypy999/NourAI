"""PHASE 19 — Secure AI Gateway (Server-Side Multi-Provider Proxy, Quotas, Rate Limiting & Telemetry)."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import os
import re
import threading
import time
from typing import Any, Callable
import urllib.error
import urllib.request

from nourai.orchestrator import contains_sensitive_secret, sanitize_untrusted_text


_REDACT_RE = re.compile(
    r"(?:AIza[0-9A-Za-z\-_]{16,}|sk-(?:proj-|or-v1-)?[0-9A-Za-z\-_]{12,}|gsk_[0-9A-Za-z]{12,}|Bearer\s+[A-Za-z0-9\-._~+/]+=*)",
    re.I,
)


def redact_secrets(text: str) -> str:
    """Mask any API key, Bearer token, or secret value from logs and error messages."""
    if not text:
        return ""
    out = _REDACT_RE.sub("[REDACTED_SECRET]", str(text))
    if contains_sensitive_secret(out):
        out = re.sub(
            r"((?:password|passwd|secret|api[_\s-]?key|token|كلمة\s*المرور|كلمة\s*السر|الرقم\s*السري|مفتاح\s*api)\s*[:=هو\s]+)\S+",
            r"\1[REDACTED]",
            out,
            flags=re.I,
        )
    return out


@dataclass
class GatewayResponse:
    ok: bool
    provider: str
    model: str
    content: str
    status_code: int = 200
    latency_ms: float = 0.0
    retries: int = 0
    attempted_providers: list[str] = field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    cancelled: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "provider": self.provider,
            "model": self.model,
            "content": self.content,
            "status_code": self.status_code,
            "latency_ms": round(self.latency_ms, 2),
            "retries": self.retries,
            "attempted_providers": list(self.attempted_providers),
            "error_code": self.error_code,
            "error_message": redact_secrets(self.error_message or "") if self.error_message else None,
            "cancelled": self.cancelled,
        }


class PerUserQuotaManager:
    """Enforces per-user sliding-window rate limits and shared-key daily quotas."""

    def __init__(self, *, max_per_minute: int = 20, max_daily_quota: int = 200) -> None:
        self.max_per_minute = max(1, int(max_per_minute))
        self.max_daily_quota = max(1, int(max_daily_quota))
        self._lock = threading.Lock()
        self._minute_hits: dict[str, list[float]] = {}
        self._daily_hits: dict[str, list[float]] = {}

    def check_and_consume(self, user_id: str) -> tuple[bool, str | None, int]:
        now = time.time()
        uid = str(user_id or "anonymous")
        with self._lock:
            m_hits = [t for t in self._minute_hits.get(uid, []) if now - t < 60.0]
            if len(m_hits) >= self.max_per_minute:
                self._minute_hits[uid] = m_hits
                return False, "RATE_LIMIT_EXCEEDED", 0

            d_hits = [t for t in self._daily_hits.get(uid, []) if now - t < 86400.0]
            if len(d_hits) >= self.max_daily_quota:
                self._daily_hits[uid] = d_hits
                return False, "USER_QUOTA_EXCEEDED", 0

            m_hits.append(now)
            d_hits.append(now)
            self._minute_hits[uid] = m_hits
            self._daily_hits[uid] = d_hits
            remaining = min(self.max_per_minute - len(m_hits), self.max_daily_quota - len(d_hits))
            return True, None, remaining


HttpTransportFn = Callable[[str, str, dict[str, str], dict[str, Any], float], tuple[int, str]]


def default_http_transport(
    url: str,
    method: str,
    headers: dict[str, str],
    body: dict[str, Any],
    timeout_sec: float,
) -> tuple[int, str]:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            status = getattr(resp, "status", 200)
            raw = resp.read().decode("utf-8", errors="replace")
            return int(status), raw
    except urllib.error.HTTPError as exc:
        try:
            err_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            err_body = str(exc)
        return int(exc.code), err_body


class SecureAIGateway:
    """
    Central Secure AI Gateway:
    - Reads provider keys exclusively from server environment variables (or explicit server config).
    - Supports Gemini, Groq, OpenRouter, OpenAI, and optional Pollinations fallback.
    - Enforces per-user rate limits & daily quotas.
    - Handles timeouts, HTTP 400/401/402/403/429/500+, retries, and request cancellation.
    - Logs performance telemetry WITHOUT logging API keys or sensitive user content.
    """

    PROVIDER_SPECS: tuple[dict[str, str], ...] = (
        {
            "name": "gemini",
            "env_key": "GEMINI_API_KEY",
            "model": "gemini-2.0-flash",
            "url": "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent",
        },
        {
            "name": "groq",
            "env_key": "GROQ_API_KEY",
            "model": "llama-3.3-70b-versatile",
            "url": "https://api.groq.com/openai/v1/chat/completions",
        },
        {
            "name": "openrouter",
            "env_key": "OPENROUTER_API_KEY",
            "model": "meta-llama/llama-3.1-8b-instruct:free",
            "url": "https://openrouter.ai/api/v1/chat/completions",
        },
        {
            "name": "openai",
            "env_key": "OPENAI_API_KEY",
            "model": "gpt-4o-mini",
            "url": "https://api.openai.com/v1/chat/completions",
        },
        {
            "name": "pollinations",
            "env_key": "",
            "model": "openai-fast",
            "url": "https://text.pollinations.ai/openai",
        },
    )

    def __init__(
        self,
        *,
        env_overrides: dict[str, str] | None = None,
        http_transport: HttpTransportFn | None = None,
        timeout_seconds: float = 10.0,
        max_requests_per_minute: int = 20,
        max_daily_quota_per_user: int = 200,
        enable_free_pollinations: bool = True,
    ) -> None:
        self._env_overrides = dict(env_overrides or {})
        self._transport = http_transport or default_http_transport
        self.timeout_seconds = float(timeout_seconds)
        self.enable_free_pollinations = bool(enable_free_pollinations)
        self.quota = PerUserQuotaManager(
            max_per_minute=max_requests_per_minute,
            max_daily_quota=max_daily_quota_per_user,
        )
        self._telemetry_lock = threading.Lock()
        self._telemetry_log: list[dict[str, Any]] = []

    def _get_server_key(self, env_name: str) -> str:
        if not env_name:
            return ""
        if env_name in self._env_overrides:
            return (self._env_overrides.get(env_name) or "").strip()
        return (os.environ.get(env_name) or "").strip()

    def configured_providers(self) -> list[str]:
        out: list[str] = []
        for spec in self.PROVIDER_SPECS:
            if spec["name"] == "pollinations":
                if self.enable_free_pollinations:
                    out.append("pollinations")
            elif self._get_server_key(spec["env_key"]):
                out.append(spec["name"])
        return out

    def _record_telemetry(
        self,
        *,
        user_id: str,
        provider: str,
        status_code: int,
        latency_ms: float,
        ok: bool,
        error_code: str | None = None,
    ) -> None:
        anon_user = hashlib.sha256(str(user_id or "anon").encode("utf-8")).hexdigest()[:12]
        entry = {
            "ts": round(time.time(), 3),
            "user_hash": anon_user,
            "provider": provider,
            "status_code": int(status_code),
            "latency_ms": round(float(latency_ms), 2),
            "ok": bool(ok),
            "error_code": redact_secrets(error_code or "") if error_code else None,
        }
        with self._telemetry_lock:
            self._telemetry_log.append(entry)
            if len(self._telemetry_log) > 500:
                self._telemetry_log = self._telemetry_log[-500:]

    def get_telemetry_summary(self) -> dict[str, Any]:
        with self._telemetry_lock:
            logs = list(self._telemetry_log)
        total = len(logs)
        succ = sum(1 for x in logs if x["ok"])
        avg_ms = round(sum(x["latency_ms"] for x in logs) / total, 2) if total else 0.0
        return {
            "total_calls": total,
            "successful_calls": succ,
            "success_rate": round(succ / total, 4) if total else 1.0,
            "avg_latency_ms": avg_ms,
            "recent_events": logs[-20:],
        }

    def generate(
        self,
        prompt: str,
        *,
        user_id: str = "anonymous",
        system_prompt: str = "",
        history: list[dict[str, str]] | None = None,
        preferred_provider: str | None = None,
        temperature: float = 0.7,
        cancel_check: Callable[[], bool] | None = None,
    ) -> GatewayResponse:
        t0 = time.perf_counter()
        if cancel_check and cancel_check():
            return GatewayResponse(
                ok=False,
                provider="none",
                model="none",
                content="",
                status_code=499,
                latency_ms=0.0,
                error_code="REQUEST_CANCELLED",
                error_message="تم إلغاء الطلب.",
                cancelled=True,
            )

        clean_prompt = sanitize_untrusted_text((prompt or "").strip())
        if not clean_prompt:
            return GatewayResponse(
                ok=False,
                provider="none",
                model="none",
                content="",
                status_code=400,
                latency_ms=0.0,
                error_code="EMPTY_PROMPT",
                error_message="الرسالة فارغة.",
            )

        allowed, quota_err, _ = self.quota.check_and_consume(user_id)
        if not allowed:
            self._record_telemetry(
                user_id=user_id,
                provider="quota_gate",
                status_code=429,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                ok=False,
                error_code=quota_err,
            )
            return GatewayResponse(
                ok=False,
                provider="none",
                model="none",
                content="",
                status_code=429,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                error_code=quota_err,
                error_message="تم تجاوز الحد المسموح للطلبات. يرجى الانتظار قليلاً.",
            )

        specs = list(self.PROVIDER_SPECS)
        if preferred_provider:
            pref = preferred_provider.lower().strip()
            specs.sort(key=lambda s: 0 if s["name"] == pref else 1)

        attempted: list[str] = []
        last_status = 503
        last_err_code = "NO_PROVIDER_AVAILABLE"
        last_err_msg = "لا يوجد مزود ذكاء اصطناعي متاح حالياً."
        retries = 0

        for spec in specs:
            if cancel_check and cancel_check():
                return GatewayResponse(
                    ok=False,
                    provider="none",
                    model="none",
                    content="",
                    status_code=499,
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    retries=retries,
                    attempted_providers=attempted,
                    error_code="REQUEST_CANCELLED",
                    error_message="تم إلغاء الطلب أثناء التنفيذ.",
                    cancelled=True,
                )

            pname = spec["name"]
            if pname == "pollinations" and not self.enable_free_pollinations:
                continue
            key = self._get_server_key(spec["env_key"])
            if pname != "pollinations" and not key:
                continue

            if attempted:
                retries += 1
            attempted.append(pname)
            call_t0 = time.perf_counter()

            try:
                status, text = self._call_single_provider(
                    spec=spec,
                    api_key=key,
                    system_prompt=system_prompt,
                    history=history or [],
                    user_prompt=clean_prompt,
                    temperature=temperature,
                )
            except TimeoutError:
                call_ms = (time.perf_counter() - call_t0) * 1000.0
                last_status = 504
                last_err_code = "PROVIDER_TIMEOUT"
                last_err_msg = f"انتهت مهلة الاتصال بالمزود {pname}."
                self._record_telemetry(
                    user_id=user_id,
                    provider=pname,
                    status_code=504,
                    latency_ms=call_ms,
                    ok=False,
                    error_code="PROVIDER_TIMEOUT",
                )
                continue
            except Exception as exc:
                call_ms = (time.perf_counter() - call_t0) * 1000.0
                last_status = 502
                last_err_code = "NETWORK_ERROR"
                last_err_msg = redact_secrets(str(exc))
                self._record_telemetry(
                    user_id=user_id,
                    provider=pname,
                    status_code=502,
                    latency_ms=call_ms,
                    ok=False,
                    error_code="NETWORK_ERROR",
                )
                continue

            call_ms = (time.perf_counter() - call_t0) * 1000.0
            if status == 200 and text and len(text.strip()) >= 2:
                self._record_telemetry(
                    user_id=user_id,
                    provider=pname,
                    status_code=200,
                    latency_ms=call_ms,
                    ok=True,
                )
                return GatewayResponse(
                    ok=True,
                    provider=pname,
                    model=spec["model"],
                    content=text.strip(),
                    status_code=200,
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    retries=retries,
                    attempted_providers=attempted,
                )

            last_status = status
            if status == 400:
                last_err_code = "HTTP_400_BAD_REQUEST"
            elif status in (401, 403):
                last_err_code = f"HTTP_{status}_AUTH_ERROR"
            elif status == 402:
                last_err_code = "HTTP_402_PAYMENT_REQUIRED"
            elif status == 429:
                last_err_code = "HTTP_429_RATE_LIMITED"
            elif status >= 500:
                last_err_code = f"HTTP_{status}_UPSTREAM_ERROR"
            else:
                last_err_code = f"HTTP_{status}_INVALID_RESPONSE"
            last_err_msg = f"فشل المزود {pname} بكود {status}."
            self._record_telemetry(
                user_id=user_id,
                provider=pname,
                status_code=status,
                latency_ms=call_ms,
                ok=False,
                error_code=last_err_code,
            )

        return GatewayResponse(
            ok=False,
            provider="none",
            model="none",
            content="",
            status_code=last_status,
            latency_ms=(time.perf_counter() - t0) * 1000.0,
            retries=retries,
            attempted_providers=attempted,
            error_code=last_err_code,
            error_message=last_err_msg,
        )

    def _call_single_provider(
        self,
        *,
        spec: dict[str, str],
        api_key: str,
        system_prompt: str,
        history: list[dict[str, str]],
        user_prompt: str,
        temperature: float,
    ) -> tuple[int, str]:
        pname = spec["name"]
        url = spec["url"]

        if pname == "gemini":
            headers = {
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            }
            contents: list[dict[str, Any]] = []
            for turn in history[-8:]:
                role = "model" if turn.get("role") == "assistant" else "user"
                contents.append({"role": role, "parts": [{"text": str(turn.get("content", ""))[:800]}]})
            contents.append({"role": "user", "parts": [{"text": user_prompt}]})
            body: dict[str, Any] = {
                "contents": contents,
                "generationConfig": {"temperature": float(temperature)},
            }
            if system_prompt:
                body["system_instruction"] = {"parts": [{"text": system_prompt}]}
            status, raw = self._transport(url, "POST", headers, body, self.timeout_seconds)
            if status != 200:
                return status, ""
            try:
                data = json.loads(raw)
                parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                txt = "".join(str(p.get("text", "")) for p in parts).strip()
                return (200, txt) if txt else (502, "")
            except Exception:
                return 502, ""

        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        msgs: list[dict[str, str]] = []
        if system_prompt:
            msgs.append({"role": "system", "content": system_prompt})
        for turn in history[-8:]:
            r = "assistant" if turn.get("role") == "assistant" else "user"
            msgs.append({"role": r, "content": str(turn.get("content", ""))[:800]})
        msgs.append({"role": "user", "content": user_prompt})
        body = {
            "model": spec["model"],
            "messages": msgs,
            "temperature": float(temperature),
        }
        status, raw = self._transport(url, "POST", headers, body, self.timeout_seconds)
        if status != 200:
            return status, ""
        try:
            data = json.loads(raw)
            txt = str(data.get("choices", [{}])[0].get("message", {}).get("content", "")).strip()
            return (200, txt) if txt else (502, "")
        except Exception:
            return 502, ""
