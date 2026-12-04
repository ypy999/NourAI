"""مشغّل محلي لمحرك llama.cpp (llama-server.exe) على المعالج المركزي (CPU).

يدير تشغيل خادم llama-server محلياً على منفذ معزول (127.0.0.1)، ويقيس:
- سرعة توليد التوكنات الفعلية (token/s) من عدادات llama.cpp الداخلية.
- استهلاك الذاكرة العشوائية الفعلي وذروته (Peak Working Set / RSS بالميجابايت).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import socket
import subprocess
import time
from typing import Any

import httpx
import psutil

# تعبير نمطي لإزالة وسم التفكير الداخلي <think>...</think> إن ظهر في النص الخام
_THINK_BLOCK_RE = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class GenerationMetrics:
    """نتيجة استدلال مفردة مع قياسات السرعة والذاكرة."""

    content: str
    reasoning_content: str
    prompt_tokens: int
    completion_tokens: int
    tokens_per_second: float
    prompt_tokens_per_second: float
    wall_time_seconds: float
    rss_mb: float
    peak_ram_mb: float


def _find_free_port() -> int:
    """إيجاد منفذ محلي شاغر على 127.0.0.1."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def clean_visible_answer(raw_content: str) -> str:
    """تنظيف الإجابة النهائية المعروضة للمستخدم من أي وسوم تفكير داخلية."""
    cleaned = _THINK_BLOCK_RE.sub("", raw_content or "").strip()
    if "<think>" in cleaned:
        # في حال انقطع التوليد قبل إغلاق </think>
        cleaned = cleaned.split("<think>", 1)[0].strip()
    return cleaned


class LlamaCppRunner:
    """مدير دورة حياة خادم llama-server لنموذج GGUF محدد على المعالج."""

    def __init__(
        self,
        *,
        server_exe: Path,
        model_path: Path,
        ctx_size: int = 2048,
        threads: int = 3,
        extra_args: list[str] | None = None,
    ) -> None:
        self.server_exe = Path(server_exe)
        self.model_path = Path(model_path)
        self.ctx_size = ctx_size
        self.threads = threads
        self.extra_args = extra_args or []
        self.port = _find_free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._proc: subprocess.Popen[bytes] | None = None
        self._ps_proc: psutil.Process | None = None
        self.load_rss_mb: float = 0.0
        self.peak_ram_mb: float = 0.0

    def __enter__(self) -> "LlamaCppRunner":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()

    def start(self, startup_timeout: float = 90.0) -> None:
        """تشغيل خادم llama-server والانتظار حتى اكتمال تحميل النموذج في الذاكرة."""
        if not self.server_exe.is_file():
            raise FileNotFoundError(f"لم يتم العثور على ملف التشغيل: {self.server_exe}")
        if not self.model_path.is_file():
            raise FileNotFoundError(f"لم يتم العثور على ملف النموذج: {self.model_path}")

        cmd = [
            str(self.server_exe),
            "-m",
            str(self.model_path),
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
            "-c",
            str(self.ctx_size),
            "-t",
            str(self.threads),
            "--jinja",
            *self.extra_args,
        ]
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            cwd=str(self.server_exe.parent),
        )
        self._ps_proc = psutil.Process(self._proc.pid)

        deadline = time.monotonic() + startup_timeout
        with httpx.Client(timeout=2.5) as client:
            while time.monotonic() < deadline:
                if self._proc.poll() is not None:
                    err_bytes = self._proc.stderr.read() if self._proc.stderr else b""
                    err_txt = err_bytes.decode("utf-8", errors="replace")[-1500:]
                    raise RuntimeError(
                        f"توقف llama-server بشكل غير متوقع للنموذج {self.model_path.name}:\n{err_txt}"
                    )
                try:
                    resp = client.get(f"{self.base_url}/health")
                    if resp.status_code == 200:
                        self._refresh_memory_stats()
                        self.load_rss_mb = round(self._current_rss_mb(), 2)
                        return
                except httpx.HTTPError:
                    pass
                time.sleep(0.4)

        self.stop()
        raise TimeoutError(f"انتهت مهلة تحميل النموذج {self.model_path.name} بعد {startup_timeout} ثانية.")

    def stop(self) -> None:
        """إيقاف خادم llama-server وتحرير الذاكرة بالكامل."""
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=8)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            finally:
                self._proc = None
                self._ps_proc = None

    def _current_rss_mb(self) -> float:
        if self._ps_proc is None or not self._ps_proc.is_running():
            return 0.0
        mem = self._ps_proc.memory_info()
        return mem.rss / (1024**2)

    def _refresh_memory_stats(self) -> tuple[float, float]:
        if self._ps_proc is None or not self._ps_proc.is_running():
            return 0.0, self.peak_ram_mb
        mem = self._ps_proc.memory_info()
        rss_mb = mem.rss / (1024**2)
        peak_wset_mb = getattr(mem, "peak_wset", mem.rss) / (1024**2)
        self.peak_ram_mb = max(self.peak_ram_mb, rss_mb, peak_wset_mb)
        return round(rss_mb, 2), round(self.peak_ram_mb, 2)

    def chat_Sync(
        self,
        *,
        user_prompt: str,
        system_prompt: str | None = None,
        max_tokens: int = 256,
        temperature: float = 0.2,
        top_p: float = 0.9,
        repeat_penalty: float = 1.1,
        stop: list[str] | None = None,
        disable_thinking: bool = False,
    ) -> GenerationMetrics:
        """إرسال سؤال إلى النموذج واسترجاع الإجابة ومقاييس السرعة والرام بدقة."""
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_prompt})

        payload: dict[str, Any] = {
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "top_p": top_p,
            "repeat_penalty": repeat_penalty,
            "stream": False,
        }
        if stop:
            payload["stop"] = stop
        if disable_thinking:
            payload["chat_template_kwargs"] = {"enable_thinking": False}

        t0 = time.perf_counter()
        with httpx.Client(timeout=180.0) as client:
            resp = client.post(f"{self.base_url}/v1/chat/completions", json=payload)
            resp.raise_for_status()
            data = resp.json()
        wall_sec = max(0.001, time.perf_counter() - t0)

        rss_mb, peak_mb = self._refresh_memory_stats()
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        raw_content = str(msg.get("content") or "")
        reasoning_txt = str(msg.get("reasoning_content") or "")
        clean_txt = clean_visible_answer(raw_content)

        usage = data.get("usage") or {}
        timings = data.get("timings") or {}

        prompt_n = int(timings.get("prompt_n") or usage.get("prompt_tokens") or 0)
        pred_n = int(timings.get("predicted_n") or usage.get("completion_tokens") or 0)
        pred_tps = float(timings.get("predicted_per_second") or (pred_n / wall_sec if pred_n else 0.0))
        prompt_tps = float(timings.get("prompt_per_second") or 0.0)

        return GenerationMetrics(
            content=clean_txt,
            reasoning_content=reasoning_txt,
            prompt_tokens=prompt_n,
            completion_tokens=pred_n,
            tokens_per_second=round(pred_tps, 2),
            prompt_tokens_per_second=round(prompt_tps, 2),
            wall_time_seconds=round(wall_sec, 2),
            rss_mb=rss_mb,
            peak_ram_mb=peak_mb,
        )
