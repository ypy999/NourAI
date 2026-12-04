"""Process-isolated document extraction for untrusted upload bytes."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

from nourai.document_parser import MAX_UPLOAD_BYTES

_WORKER_SLOTS = threading.BoundedSemaphore(2)


class DocumentWorkerError(RuntimeError):
    """A worker could not safely complete document extraction."""


_CHILD_SCRIPT = r'''
import json, sys
metadata = json.loads(sys.stdin.buffer.readline().decode("utf-8"))
try:
    import resource
    limit = int(metadata["memory_mb"]) * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    cpu_limit = max(1, int(metadata["timeout"]) + 1)
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_limit, cpu_limit))
except (ImportError, OSError, ValueError):
    pass
sys.dont_write_bytecode = True
sys.path.insert(0, metadata["repo_root"])
from nourai.document_parser import MAX_UPLOAD_BYTES, extract_text_from_binary_upload
raw = sys.stdin.buffer.read(MAX_UPLOAD_BYTES + 1)
try:
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValueError("uploaded file exceeds maximum allowed size")
    text = extract_text_from_binary_upload(metadata["filename"], raw)
    if len(text.encode("utf-8", errors="replace")) > MAX_UPLOAD_BYTES * 2:
        raise ValueError("extracted document exceeds safety limit")
    output = {"ok": True, "text": text}
except ValueError as exc:
    output = {"ok": False, "error": str(exc)[:240]}
except BaseException:
    output = {"ok": False, "error": "document processing failed"}
sys.stdout.buffer.write(json.dumps(output, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
'''


def _windows_limit_process(process_id: int, memory_limit_mb: int) -> int | None:
    """Attach the worker to a Windows Job Object with a per-process memory cap."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class BasicLimitInformation(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
        )]

    class ExtendedLimitInformation(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimitInformation),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise OSError(ctypes.get_last_error(), "cannot create document worker job")
    info = ExtendedLimitInformation()
    info.BasicLimitInformation.LimitFlags = 0x00000100 | 0x00002000  # process memory + kill on job close
    info.ProcessMemoryLimit = memory_limit_mb * 1024 * 1024
    if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        kernel32.CloseHandle(job)
        raise OSError(ctypes.get_last_error(), "cannot apply document worker memory limit")
    process = kernel32.OpenProcess(0x0001 | 0x0100 | 0x0400, False, process_id)
    if not process:
        kernel32.CloseHandle(job)
        raise OSError(ctypes.get_last_error(), "cannot open document worker process")
    try:
        if not kernel32.AssignProcessToJobObject(job, process):
            kernel32.CloseHandle(job)
            raise OSError(ctypes.get_last_error(), "cannot isolate document worker process")
    finally:
        kernel32.CloseHandle(process)
    return int(ctypes.cast(job, ctypes.c_void_p).value or 0)


def extract_text_in_worker(
    filename: str,
    raw_bytes: bytes,
    *,
    timeout_seconds: int | None = None,
    memory_limit_mb: int | None = None,
) -> str:
    """Extract in a standalone, short-lived Python process with time and memory limits."""
    safe_name = Path(str(filename or "document.txt")).name
    if not isinstance(raw_bytes, bytes):
        raise ValueError("uploaded file must be binary data")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError(f"uploaded file exceeds maximum allowed size ({MAX_UPLOAD_BYTES} bytes)")
    timeout = int(timeout_seconds or os.environ.get("NOURAI_DOCUMENT_TIMEOUT_SECONDS", "10"))
    memory_mb = int(memory_limit_mb or os.environ.get("NOURAI_DOCUMENT_MEMORY_MB", "512"))
    if not (1 <= timeout <= 60):
        raise ValueError("document worker timeout must be between 1 and 60 seconds")
    if not (128 <= memory_mb <= 2048):
        raise ValueError("document worker memory limit must be between 128 and 2048 MB")
    if not _WORKER_SLOTS.acquire(timeout=1.0):
        raise DocumentWorkerError("document processing capacity is temporarily full")

    metadata = json.dumps({
        "filename": safe_name,
        "repo_root": str(Path(__file__).resolve().parents[1]),
        "memory_mb": memory_mb,
        "timeout": timeout,
    }, separators=(",", ":")).encode("utf-8") + b"\n"
    worker_env = {"PATH": os.environ.get("PATH", ""), "PYTHONUTF8": "1"}
    for key in ("SystemRoot", "WINDIR"):
        if os.environ.get(key):
            worker_env[key] = os.environ[key]

    job_handle = None
    process: subprocess.Popen[bytes] | None = None
    started = time.monotonic()
    try:
        process = subprocess.Popen(
            [sys.executable, "-I", "-S", "-c", _CHILD_SCRIPT],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=tempfile.gettempdir(),
            env=worker_env,
            close_fds=True,
        )
        if os.name == "nt":
            try:
                job_handle = _windows_limit_process(process.pid, memory_mb)
            except OSError:
                process.kill()
                process.wait(timeout=2)
                raise DocumentWorkerError("document worker could not be placed under the required memory limit") from None
        try:
            remaining = max(0.0, timeout - (time.monotonic() - started))
            stdout, _ = process.communicate(metadata + raw_bytes, timeout=remaining)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise DocumentWorkerError("document processing exceeded its time limit") from None
        if process.returncode != 0:
            raise DocumentWorkerError("document processing failed")
        try:
            response = json.loads(stdout.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise DocumentWorkerError("document processing failed") from None
        if not response.get("ok"):
            raise ValueError(str(response.get("error") or "document processing failed"))
        return str(response.get("text", ""))
    except OSError as exc:
        raise DocumentWorkerError("document worker could not be started") from exc
    finally:
        if process and process.poll() is None:
            process.kill()
            process.wait(timeout=2)
        if job_handle is not None:
            import ctypes

            ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(job_handle)
        _WORKER_SLOTS.release()
