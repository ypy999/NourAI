"""سكربت المرحلة الأولى: تنزيل محرك llama.cpp (نسخة CPU لنظام Windows) ونماذج GGUF المكممة بصيغة Q4_K_M.

يتحقق السكربت من المساحة الحرة، وينزّل الملفات بشكل متدفق مع دعم الاستئناف وحساب بصمة SHA-256،
دون المساس بأي ملف خارج مجلد D:\\NourAI\\assistant_v2\\.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import urllib.request
import zipfile

# المسار الجذري المعزول للمشروع الجديد
ROOT_DIR = Path(r"D:\NourAI\assistant_v2")
BIN_DIR = ROOT_DIR / "bin" / "llama_cpp"
MODELS_DIR = ROOT_DIR / "models"
MANIFEST_PATH = MODELS_DIR / "stage1_manifest.json"

# رابط النسخة الرسمية المترجمة لمعالج Windows x64 من مستودع ggml-org/llama.cpp (ترخيص MIT)
LLAMA_CPP_ZIP_URL = (
    "https://github.com/ggml-org/llama.cpp/releases/download/b12926/llama-b12926-bin-win-cpu-x64.zip"
)

# قائمة النماذج الثلاثة المطلوبة بصيغة Q4_K_M (جميعها بترخيص Apache-2.0 مؤكد)
MODELS_TO_DOWNLOAD = [
    {
        "key": "rightnow_0.5b",
        "name": "RightNow-Arabic-0.5B-Turbo (Q4_K_M)",
        "repo": "RightNowAI/RightNow-Arabic-0.5B-Turbo",
        "license": "Apache-2.0",
        "filename": "RightNow-Arabic-0.5B-Turbo-q4_k_m.gguf",
        "url": "https://huggingface.co/RightNowAI/RightNow-Arabic-0.5B-Turbo/resolve/main/gguf/RightNow-Arabic-0.5B-Turbo-q4_k_m.gguf",
    },
    {
        "key": "jais3_0.9b",
        "name": "Jais-3-0.9B (Q4_K_M)",
        "repo": "IFM/Jais-3-0.9B-GGUF",
        "license": "Apache-2.0",
        "filename": "Jais-3-0.9B-Q4_K_M.gguf",
        "url": "https://huggingface.co/IFM/Jais-3-0.9B-GGUF/resolve/main/Jais-3-0.9B-Q4_K_M.gguf",
    },
    {
        "key": "qwen25_1.5b",
        "name": "Qwen2.5-1.5B-Instruct (Q4_K_M)",
        "repo": "Qwen/Qwen2.5-1.5B-Instruct-GGUF",
        "license": "Apache-2.0",
        "filename": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "url": "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf",
    },
]


def compute_sha256(file_path: Path) -> str:
    """حساب البصمة الرقمية SHA-256 للملف على دفعات لتجنب استهلاك الذاكرة العشوائية."""
    hasher = hashlib.sha256()
    with file_path.open("rb") as f:
        while chunk := f.read(4 * 1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()


def download_with_resume(url: str, dest: Path, max_retries: int = 5) -> None:
    """تنزيل ملف عبر HTTP مع دعم الاستئناف وإعادة المحاولة التلقائية عند انقطاع الشبكة."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 1024 * 1024:
        print(f"[موجود مسبقاً] {dest.name} ({dest.stat().st_size / 1024**2:.1f} MB)")
        return

    part_path = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, max_retries + 1):
        existing_bytes = part_path.stat().st_size if part_path.is_file() else 0
        headers = {"User-Agent": "Mozilla/5.0 (AssistantV2-Stage1-Setup)"}
        if existing_bytes > 0:
            headers["Range"] = f"bytes={existing_bytes}-"

        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=45) as resp:
                status = getattr(resp, "status", 200)
                mode = "ab" if (existing_bytes > 0 and status == 206) else "wb"
                if mode == "wb":
                    existing_bytes = 0
                total_hdr = resp.headers.get("Content-Length")
                total_bytes = (int(total_hdr) + existing_bytes) if total_hdr else 0

                print(
                    f"[محاولة {attempt}] تنزيل {dest.name} من {existing_bytes / 1024**2:.1f} / {total_bytes / 1024**2:.1f} MB..."
                )
                downloaded = existing_bytes
                next_log_mb = (int(downloaded / (1024**2)) // 100 + 1) * 100
                with part_path.open(mode) as out_f:
                    while True:
                        buf = resp.read(1024 * 1024)
                        if not buf:
                            break
                        out_f.write(buf)
                        downloaded += len(buf)
                        if downloaded / (1024**2) >= next_log_mb:
                            print(f"  -> {dest.name}: تم تنزيل {downloaded / 1024**2:.1f} MB")
                            next_log_mb += 100

            part_path.replace(dest)
            print(f"[اكتمل التنزيل] {dest.name} ({dest.stat().st_size / 1024**2:.1f} MB)")
            return
        except (TimeoutError, OSError) as exc:
            print(f"[تنبيه شبكة - محاولة {attempt}/{max_retries}] {exc} — سيتم الاستئناف تلقائياً...")
            if attempt == max_retries:
                raise


def ensure_llama_cpp() -> Path:
    """تنزيل وفك ضغط أدوات llama.cpp الرسمية لمعالج Windows x64."""
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    server_exe = next(BIN_DIR.rglob("llama-server.exe"), None)
    if server_exe is not None:
        print(f"[جاهز] محرك llama-server موجود في: {server_exe}")
        return server_exe

    zip_path = BIN_DIR / "llama-b12926-bin-win-cpu-x64.zip"
    download_with_resume(LLAMA_CPP_ZIP_URL, zip_path)
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(BIN_DIR)

    server_exe = next(BIN_DIR.rglob("llama-server.exe"), None)
    if server_exe is None:
        raise FileNotFoundError("تعذر العثور على llama-server.exe بعد فك الضغط!")
    print(f"[تم التجهيز] محرك llama-server جاهز في: {server_exe}")
    return server_exe


def main() -> None:
    free_gb = shutil.disk_usage("D:/").free / (1024**3)
    print(f"المساحة الحرة على القرص D: {free_gb:.2f} GB")
    if free_gb < 4.0:
        raise RuntimeError("المساحة الحرة على القرص D غير كافية لتنزيل النماذج الثلاثة بأمان.")

    server_exe = ensure_llama_cpp()
    cli_exe = next(BIN_DIR.rglob("llama-cli.exe"), None)

    manifest: dict[str, object] = {
        "llama_cpp_release": "b12926",
        "llama_server_exe": str(server_exe),
        "llama_cli_exe": str(cli_exe) if cli_exe else None,
        "models": [],
    }

    for item in MODELS_TO_DOWNLOAD:
        target = MODELS_DIR / item["filename"]
        download_with_resume(item["url"], target)
        sha = compute_sha256(target)
        size_mb = round(target.stat().st_size / (1024**2), 2)
        manifest["models"].append(  # type: ignore[union-attr]
            {
                **item,
                "local_path": str(target),
                "size_mb": size_mb,
                "sha256": sha,
            }
        )

    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"تم حفظ بيان الملفات والبصمات في: {MANIFEST_PATH}")


if __name__ == "__main__":
    main()
