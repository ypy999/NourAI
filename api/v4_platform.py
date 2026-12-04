"""JABRIX AI V4 Master Platform Subsystem (Phases 2-9: Auth Recovery, Profile, Code, Builder, Research, Voice, Billing, Admin)."""
from __future__ import annotations

import ast
import base64
from contextlib import closing
import difflib
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import smtplib
import sqlite3
import threading
import time
from email.message import EmailMessage
from typing import Any

from nourai.memory_and_rag import MAX_UPLOAD_BYTES
from nourai.document_worker import extract_text_in_worker
from nourai.orchestrator import contains_sensitive_secret, redact_secrets, sanitize_untrusted_text


ALLOWED_RESEARCH_EXTENSIONS: tuple[str, ...] = (".pdf", ".docx", ".txt", ".md", ".csv", ".json")
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

SUBSCRIPTION_PLANS: dict[str, dict[str, Any]] = {
    "free": {
        "plan_id": "free",
        "name": "Free",
        "price_usd_monthly": 0.0,
        "max_per_minute": 20,
        "max_per_hour": 60,
        "max_daily_quota": 200,
        "allow_paid_models": False,
        "features": ["Chat & Orchestrator", "Basic Code & Research", "Standard Quotas"],
    },
    "plus": {
        "plan_id": "plus",
        "name": "Plus",
        "price_usd_monthly": 9.0,
        "max_per_minute": 40,
        "max_per_hour": 150,
        "max_daily_quota": 600,
        "allow_paid_models": False,
        "features": ["Higher Daily Quotas", "JABRIX Builder & Code", "Priority Research"],
    },
    "pro": {
        "plan_id": "pro",
        "name": "Pro",
        "price_usd_monthly": 29.0,
        "max_per_minute": 80,
        "max_per_hour": 300,
        "max_daily_quota": 1500,
        "allow_paid_models": True,
        "features": ["Pro Quotas", "Full Workspace Suite", "Advanced Usage Analytics"],
    },
    "business": {
        "plan_id": "business",
        "name": "Business",
        "price_usd_monthly": 99.0,
        "max_per_minute": 150,
        "max_per_hour": 600,
        "max_daily_quota": 5000,
        "allow_paid_models": True,
        "features": ["Team Quotas", "Admin Governance", "Audit Logs & SLA"],
    },
}


class V4PlatformService:
    """Unified SQLite-backed service for JABRIX AI V4 Phases 2 through 9."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._lock = threading.Lock()
        repo_root = Path(__file__).resolve().parents[1]
        self.db_path = Path(db_path) if db_path else (repo_root / "data" / "production" / "jabrix_v4.sqlite3")
        self._email_sender = self._smtp_send if self._smtp_configured() else None
        self._init_db()

    @staticmethod
    def _smtp_configured() -> bool:
        required = ("NOURAI_SMTP_HOST", "NOURAI_SMTP_PORT", "NOURAI_SMTP_USER", "NOURAI_SMTP_PASSWORD", "NOURAI_EMAIL_FROM")
        return all((os.environ.get(name) or "").strip() for name in required)

    @staticmethod
    def _email_delivery_verified() -> bool:
        return V4PlatformService._smtp_configured() and os.environ.get("NOURAI_EMAIL_DELIVERY_VERIFIED", "").strip().lower() == "true"

    @staticmethod
    def _smtp_send(to_email: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"] = os.environ["NOURAI_EMAIL_FROM"]
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.set_content(body)
        host = os.environ["NOURAI_SMTP_HOST"]
        port = int(os.environ["NOURAI_SMTP_PORT"])
        smtp_cls = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
        with smtp_cls(host, port, timeout=10) as smtp:
            if port != 465:
                smtp.ehlo()
                smtp.starttls()
                smtp.ehlo()
            smtp.login(os.environ["NOURAI_SMTP_USER"], os.environ["NOURAI_SMTP_PASSWORD"])
            smtp.send_message(msg)

    @staticmethod
    def check_smtp_connection() -> None:
        if not V4PlatformService._smtp_configured():
            raise ValueError("email delivery is not configured")
        host = os.environ["NOURAI_SMTP_HOST"].strip()
        port = int(os.environ["NOURAI_SMTP_PORT"])
        if not (1 <= port <= 65535):
            raise ValueError("SMTP port is invalid")
        smtp_cls = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
        with smtp_cls(host, port, timeout=10) as smtp:
            if port != 465:
                smtp.ehlo()
                smtp.starttls()
                smtp.ehlo()
            smtp.login(os.environ["NOURAI_SMTP_USER"], os.environ["NOURAI_SMTP_PASSWORD"])

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=20.0)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=15000")
        return conn

    def _init_db(self) -> None:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS v4_user_profiles (
                    user_id TEXT PRIMARY KEY,
                    email TEXT DEFAULT '',
                    display_name TEXT DEFAULT '',
                    email_verified INTEGER NOT NULL DEFAULT 0,
                    verification_code_hash TEXT DEFAULT '',
                    verification_expires_at REAL DEFAULT 0,
                    reset_token_hash TEXT DEFAULT '',
                    reset_expires_at REAL DEFAULT 0,
                    preferences_json TEXT NOT NULL DEFAULT '{}',
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS v4_subscriptions (
                    user_id TEXT PRIMARY KEY,
                    plan_id TEXT NOT NULL DEFAULT 'free',
                    status TEXT NOT NULL DEFAULT 'active',
                    started_at REAL NOT NULL,
                    renews_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS v4_billing_history (
                    invoice_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    plan_id TEXT NOT NULL,
                    amount_usd REAL NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'USD',
                    status TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    note TEXT DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_v4_billing_user ON v4_billing_history(user_id, created_at);

                CREATE TABLE IF NOT EXISTS v4_builder_projects (
                    project_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    files_json TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_v4_builder_user ON v4_builder_projects(user_id, updated_at);

                CREATE TABLE IF NOT EXISTS v4_security_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    user_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    severity TEXT NOT NULL DEFAULT 'info',
                    details TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_v4_sec_events_ts ON v4_security_events(ts);
                """
            )

    @staticmethod
    def _hash_secret_token(raw: str) -> str:
        return hashlib.sha256(str(raw).encode("utf-8")).hexdigest()

    def log_security_event(self, user_id: str, event_type: str, severity: str = "info", details: str = "") -> None:
        safe_details = redact_secrets(str(details or ""))[:400]
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO v4_security_events(ts, user_id, event_type, severity, details) VALUES(?, ?, ?, ?, ?)",
                (time.time(), str(user_id or "system"), str(event_type), str(severity), safe_details),
            )

    def list_security_events(self, limit: int = 50) -> list[dict[str, Any]]:
        lim = min(max(1, int(limit)), 200)
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT id, ts, user_id, event_type, severity, details FROM v4_security_events ORDER BY id DESC LIMIT ?",
                (lim,),
            ).fetchall()
        return [
            {
                "id": r[0],
                "ts": r[1],
                "user_id": r[2],
                "event_type": r[3],
                "severity": r[4],
                "details": redact_secrets(r[5]),
            }
            for r in rows
        ]

    # ------------------------------------------------------------------
    # PHASE 2: AUTHENTICATION, EMAIL VERIFICATION & PASSWORD RECOVERY
    # ------------------------------------------------------------------

    @staticmethod
    def get_auth_providers() -> dict[str, Any]:
        return {
            "local_password": True,
            "firebase_anonymous": True,
            "google_oauth": bool((os.environ.get("GOOGLE_OAUTH_CLIENT_ID") or "").strip()),
            "password_recovery": V4PlatformService._email_delivery_verified(),
            "email_verification": V4PlatformService._email_delivery_verified(),
        }

    def _ensure_profile_row(self, conn: sqlite3.Connection, user_id: str) -> None:
        conn.execute(
            """
            INSERT OR IGNORE INTO v4_user_profiles(user_id, email, display_name, email_verified, preferences_json, updated_at)
            VALUES(?, '', '', 0, '{}', ?)
            """,
            (user_id, time.time()),
        )

    def request_email_verification(self, user_id: str, email: str) -> tuple[dict[str, Any], str]:
        if not self._email_sender:
            raise ValueError("email delivery is not configured")
        clean_email = (email or "").strip().lower()
        if not _EMAIL_RE.match(clean_email):
            raise ValueError("invalid email format")
        code = f"{secrets.randbelow(900000) + 100000}"
        code_hash = self._hash_secret_token(code)
        exp = time.time() + 900.0
        self._email_sender(clean_email, "JABRIX AI email verification", f"Your verification code is {code}. It expires in 15 minutes.")
        with self._lock, closing(self._connect()) as conn, conn:
            self._ensure_profile_row(conn, user_id)
            conn.execute(
                """
                UPDATE v4_user_profiles
                SET email = ?, email_verified = 0, verification_code_hash = ?, verification_expires_at = ?, updated_at = ?
                WHERE user_id = ?
                """,
                (clean_email, code_hash, exp, time.time(), user_id),
            )
        self.log_security_event(user_id, "email_verification_requested", "info", f"email domain={clean_email.split('@')[-1]}")
        return {
            "status": "verification_sent",
            "email": clean_email,
            "expires_in_seconds": 900,
        }, code

    def verify_email(self, user_id: str, code: str) -> dict[str, Any]:
        raw_code = (code or "").strip()
        if not raw_code:
            raise ValueError("verification code is required")
        cand_hash = self._hash_secret_token(raw_code)
        invalid_code = False
        with self._lock, closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT email, verification_code_hash, verification_expires_at FROM v4_user_profiles WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if not row or not row[1]:
                raise ValueError("no pending email verification")
            if float(row[2] or 0) < time.time():
                raise ValueError("verification code expired")
            if not hmac.compare_digest(cand_hash, str(row[1])):
                invalid_code = True
            else:
                conn.execute(
                    """
                    UPDATE v4_user_profiles
                    SET email_verified = 1, verification_code_hash = '', verification_expires_at = 0, updated_at = ?
                    WHERE user_id = ?
                    """,
                    (time.time(), user_id),
                )
        if invalid_code:
            self.log_security_event(user_id, "email_verification_failed", "warn", "invalid verification code")
            raise ValueError("invalid verification code")
        self.log_security_event(user_id, "email_verified", "info", "email verified successfully")
        return {"status": "verified", "email": row[0], "email_verified": True}

    def request_password_reset(self, users_mgr: Any, username: str) -> tuple[dict[str, Any], None]:
        uname = (username or "").strip()
        # Uniform response to prevent user enumeration
        uniform_resp = {
            "status": "if_account_exists_reset_issued",
            "expires_in_seconds": 900,
        }
        target_uid = None
        with users_mgr._lock:
            u = users_mgr._users.get(uname)
            if u:
                target_uid = u["user_id"]
        if not target_uid or not self._email_sender or not self._email_delivery_verified():
            return uniform_resp, None

        with closing(self._connect()) as conn:
            profile = conn.execute(
                "SELECT email FROM v4_user_profiles WHERE user_id = ? AND email_verified = 1",
                (target_uid,),
            ).fetchone()
        if not profile or not profile[0]:
            return uniform_resp, None

        reset_tok = f"rst_{secrets.token_urlsafe(24)}"
        tok_hash = self._hash_secret_token(reset_tok)
        exp = time.time() + 900.0
        self._email_sender(profile[0], "JABRIX AI password reset", f"Your password reset code is {reset_tok}. It expires in 15 minutes. If you did not request this, ignore this email.")
        with self._lock, closing(self._connect()) as conn, conn:
            self._ensure_profile_row(conn, target_uid)
            conn.execute(
                "UPDATE v4_user_profiles SET reset_token_hash = ?, reset_expires_at = ?, updated_at = ? WHERE user_id = ?",
                (tok_hash, exp, time.time(), target_uid),
            )
        self.log_security_event(target_uid, "password_reset_requested", "warn", "password reset token issued")
        return uniform_resp, None

    def send_email_delivery_test(self, user_id: str) -> dict[str, Any]:
        if not self._smtp_configured():
            raise ValueError("email delivery is not configured")
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT email FROM v4_user_profiles WHERE user_id = ? AND email_verified = 1",
                (user_id,),
            ).fetchone()
        if not row or not row[0]:
            raise ValueError("a verified email address is required for the delivery test")
        # This explicit authenticated endpoint sends only to the caller's verified address.
        self._smtp_send(row[0], "JABRIX AI email delivery test", "Email delivery verification succeeded.")
        self.log_security_event(user_id, "email_delivery_test_sent", "info", "test message sent to verified address")
        return {"status": "test_email_sent", "email": row[0]}

    def confirm_password_reset(self, users_mgr: Any, username: str, reset_token: str, new_password: str) -> dict[str, Any]:
        uname = (username or "").strip()
        if not isinstance(new_password, str) or len(new_password) < 8:
            raise ValueError("new password must be at least 8 characters")
        if not reset_token or not isinstance(reset_token, str):
            raise ValueError("reset token is required")

        with users_mgr._lock:
            u = users_mgr._users.get(uname)
            if not u:
                raise ValueError("invalid or expired reset token")
            target_uid = u["user_id"]

        cand_hash = self._hash_secret_token(reset_token.strip())
        invalid_token = False
        with self._lock, closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT reset_token_hash, reset_expires_at FROM v4_user_profiles WHERE user_id = ?",
                (target_uid,),
            ).fetchone()
            now = time.time()
            if not row or not row[0] or float(row[1] or 0) <= now:
                raise ValueError("invalid or expired reset token")
            if not hmac.compare_digest(cand_hash, str(row[0])):
                invalid_token = True
            else:
                # Conditional consume is atomic across processes sharing this SQLite database.
                consumed = conn.execute(
                    "UPDATE v4_user_profiles SET reset_token_hash = '', reset_expires_at = 0, updated_at = ? "
                    "WHERE user_id = ? AND reset_token_hash = ? AND reset_expires_at > ?",
                    (now, target_uid, cand_hash, now),
                )
                if consumed.rowcount != 1:
                    invalid_token = True
        if invalid_token:
            self.log_security_event(target_uid, "password_reset_failed", "warn", "invalid reset token")
            raise ValueError("invalid or expired reset token")

        # Update PBKDF2 password hash in UserManager (memory + SQLite)
        new_salt = secrets.token_hex(16)
        new_hash = users_mgr._hash_password(new_password, new_salt)
        with users_mgr._lock:
            u = users_mgr._users[uname]
            u["salt"] = new_salt
            u["password_hash"] = new_hash
            u["password_changed_at"] = time.time()
            if users_mgr.db_path:
                with closing(users_mgr._connect()) as uconn, uconn:
                    uconn.execute(
                        "UPDATE prod_users SET salt = ?, password_hash = ?, password_changed_at = ? WHERE user_id = ?",
                        (new_salt, new_hash, u["password_changed_at"], target_uid),
                    )
                    auth_table = uconn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'auth_sessions'"
                    ).fetchone()
                    if auth_table:
                        uconn.execute(
                            "UPDATE auth_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                            (int(time.time()), target_uid),
                        )
        self.log_security_event(target_uid, "password_reset_completed", "info", "password updated via verified reset token")
        return {"status": "password_updated"}

    # ------------------------------------------------------------------
    # PHASE 3 & 7: PROFILE, PREFERENCES & VOICE SETTINGS
    # ------------------------------------------------------------------

    @staticmethod
    def _default_preferences() -> dict[str, Any]:
        return {
            "language": "arabic",
            "theme": "dark",
            "voice": {
                "lang": "ar-SA",
                "rate": 1.0,
                "pitch": 1.0,
                "auto_speak": False,
                "conversational_mode": False,
            },
            "privacy": {
                "allow_cloud_context": False,
                "save_memory": True,
            },
        }

    def get_profile(self, user_id: str, *, quota_mgr: Any = None, sessions_mgr: Any = None) -> dict[str, Any]:
        with self._lock, closing(self._connect()) as conn, conn:
            self._ensure_profile_row(conn, user_id)
            row = conn.execute(
                "SELECT email, display_name, email_verified, preferences_json, updated_at FROM v4_user_profiles WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        prefs = self._default_preferences()
        try:
            stored = json.loads(row[3] or "{}")
            if isinstance(stored, dict):
                prefs.update({k: v for k, v in stored.items() if k in ("language", "theme")})
                if isinstance(stored.get("voice"), dict):
                    prefs["voice"].update(stored["voice"])
                if isinstance(stored.get("privacy"), dict):
                    prefs["privacy"].update(stored["privacy"])
        except Exception:
            pass

        sub = self.get_subscription(user_id, quota_mgr=quota_mgr)
        session_count = len(sessions_mgr.list_user_sessions(user_id)) if sessions_mgr else 0
        return {
            "user_id": user_id,
            "email": row[0] or "",
            "display_name": row[1] or "",
            "email_verified": bool(row[2]),
            "preferences": prefs,
            "subscription": sub,
            "active_sessions_count": session_count,
            "updated_at": row[4],
        }

    def update_profile(self, user_id: str, updates: dict[str, Any], *, quota_mgr: Any = None, sessions_mgr: Any = None) -> dict[str, Any]:
        current = self.get_profile(user_id, quota_mgr=quota_mgr, sessions_mgr=sessions_mgr)
        prefs = current["preferences"]
        display_name = current["display_name"]
        email = current["email"]
        email_verified = current["email_verified"]

        if "display_name" in updates:
            raw_dn = sanitize_untrusted_text(str(updates.get("display_name") or "").strip())[:80]
            if contains_sensitive_secret(raw_dn):
                raise ValueError("display_name cannot contain secrets")
            display_name = raw_dn

        if "email" in updates:
            new_email = str(updates.get("email") or "").strip().lower()
            if new_email and not _EMAIL_RE.match(new_email):
                raise ValueError("invalid email format")
            if new_email != email:
                email = new_email
                email_verified = False

        if "language" in updates:
            lang = str(updates["language"]).lower().strip()
            if lang not in ("arabic", "english", "french"):
                raise ValueError("language must be arabic, english, or french")
            prefs["language"] = lang

        if "theme" in updates:
            theme = str(updates["theme"]).lower().strip()
            if theme not in ("dark", "light"):
                raise ValueError("theme must be dark or light")
            prefs["theme"] = theme

        if isinstance(updates.get("voice"), dict):
            v = updates["voice"]
            if "lang" in v:
                prefs["voice"]["lang"] = str(v["lang"])[:16]
            if "rate" in v:
                rate = float(v["rate"])
                if not (0.5 <= rate <= 2.0):
                    raise ValueError("voice.rate must be between 0.5 and 2.0")
                prefs["voice"]["rate"] = round(rate, 2)
            if "pitch" in v:
                pitch = float(v["pitch"])
                if not (0.5 <= pitch <= 2.0):
                    raise ValueError("voice.pitch must be between 0.5 and 2.0")
                prefs["voice"]["pitch"] = round(pitch, 2)
            if "auto_speak" in v:
                prefs["voice"]["auto_speak"] = bool(v["auto_speak"])
            if "conversational_mode" in v:
                prefs["voice"]["conversational_mode"] = bool(v["conversational_mode"])

        if isinstance(updates.get("privacy"), dict):
            p = updates["privacy"]
            if "allow_cloud_context" in p:
                prefs["privacy"]["allow_cloud_context"] = bool(p["allow_cloud_context"])
            if "save_memory" in p:
                prefs["privacy"]["save_memory"] = bool(p["save_memory"])

        with self._lock, closing(self._connect()) as conn, conn:
            self._ensure_profile_row(conn, user_id)
            conn.execute(
                """
                UPDATE v4_user_profiles
                SET email = ?, display_name = ?, email_verified = ?, preferences_json = ?, updated_at = ?
                WHERE user_id = ?
                """,
                (email, display_name, 1 if email_verified else 0, json.dumps(prefs, ensure_ascii=False), time.time(), user_id),
            )
        return self.get_profile(user_id, quota_mgr=quota_mgr, sessions_mgr=sessions_mgr)

    # ------------------------------------------------------------------
    # PHASE 4: JABRIX CODE (STATIC AST ANALYSIS & PROPOSED DIFF — ZERO EXEC)
    # ------------------------------------------------------------------

    @staticmethod
    def analyze_code(code: str, *, language: str = "python", filename: str = "main.py") -> dict[str, Any]:
        raw = str(code or "")
        if not raw.strip():
            raise ValueError("code cannot be empty")
        if len(raw) > 50_000:
            raise ValueError("code exceeds maximum size (50,000 chars)")

        lang = (language or "python").lower().strip()
        findings: list[dict[str, Any]] = []
        suggestions: list[str] = []
        syntax_valid = True
        syntax_error: str | None = None
        symbols: dict[str, list[str]] = {"functions": [], "classes": []}

        if contains_sensitive_secret(raw):
            findings.append({"severity": "high", "rule": "HARDCODED_SECRET", "message": "تم رصد مفتاح API أو كلمة مرور محتملة داخل الكود؛ انقلها إلى متغيرات البيئة."})

        if lang in ("py", "python"):
            try:
                tree = ast.parse(raw)
                for node in ast.walk(tree):
                    if isinstance(node, ast.FunctionDef):
                        symbols["functions"].append(node.name)
                    elif isinstance(node, ast.ClassDef):
                        symbols["classes"].append(node.name)
                    elif isinstance(node, ast.Call):
                        fn_name = getattr(node.func, "id", "") or getattr(node.func, "attr", "")
                        if fn_name in ("eval", "exec", "system", "popen"):
                            findings.append({
                                "severity": "high",
                                "rule": "UNSAFE_EXECUTION",
                                "line": getattr(node, "lineno", 0),
                                "message": f"استدعاء غير آمن ({fn_name})؛ يُنصح بتجنب التنفيذ المباشر للنصوص.",
                            })
            except SyntaxError as exc:
                syntax_valid = False
                syntax_error = f"Line {exc.lineno}: {exc.msg}"
                findings.append({"severity": "error", "rule": "SYNTAX_ERROR", "line": exc.lineno or 0, "message": syntax_error})
        elif lang in ("js", "javascript", "html"):
            if "innerHTML" in raw:
                findings.append({"severity": "medium", "rule": "XSS_INNERHTML", "message": "تجنب استخدام innerHTML مباشرة مع بيانات غير موثقة؛ استخدم textContent."})
            if "eval(" in raw:
                findings.append({"severity": "high", "rule": "UNSAFE_EVAL", "message": "استخدام eval() يشكل خطراً أمنياً."})

        # Build proposed safe refactored preview (trailing whitespace cleanup + secret redaction)
        proposed_lines = [redact_secrets(line.rstrip()) for line in raw.splitlines()]
        proposed_code = "\n".join(proposed_lines) + ("\n" if raw.endswith("\n") else "")
        diff_lines = list(
            difflib.unified_diff(
                raw.splitlines(),
                proposed_code.splitlines(),
                fromfile=f"a/{Path(filename).name}",
                tofile=f"b/{Path(filename).name}",
                lineterm="",
            )
        )
        if not findings:
            suggestions.append("الكود سليم بنيوياً ولا يحتوي على أنماط خطرة واضحة.")
        else:
            suggestions.append("راجع التحذيرات الأمنية وطبق التعديلات المقترحة بعد المعاينة.")

        return {
            "filename": Path(filename).name,
            "language": lang,
            "executed_on_server": False,
            "syntax_valid": syntax_valid,
            "syntax_error": syntax_error,
            "symbols": symbols,
            "findings": findings,
            "security_findings": findings,
            "suggestions": suggestions,
            "proposed_diff": "\n".join(diff_lines),
            "requires_user_approval": True,
            "approval_required": True,
        }

    # ------------------------------------------------------------------
    # PHASE 5: JABRIX BUILDER (SANDBOXED PROJECT GENERATION & EXPORT)
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_project_files(files: dict[str, str]) -> dict[str, str]:
        if not isinstance(files, dict) or not files:
            raise ValueError("project files must be a non-empty object")
        if len(files) > 25:
            raise ValueError("project cannot exceed 25 files")
        clean: dict[str, str] = {}
        total_bytes = 0
        for fname, content in files.items():
            if not isinstance(fname, str) or not _SAFE_FILENAME_RE.match(fname) or ".." in fname:
                raise ValueError(f"invalid or unsafe project filename: {fname}")
            txt = redact_secrets(str(content or ""))
            total_bytes += len(txt.encode("utf-8"))
            if total_bytes > 512_000:
                raise ValueError("total project size exceeds 512 KB sandbox limit")
            clean[fname] = txt
        return clean

    @staticmethod
    def _generate_starter_project_files(name: str, description: str) -> dict[str, str]:
        safe_name = sanitize_untrusted_text(name)[:60]
        safe_desc = sanitize_untrusted_text(description)[:400]
        index_html = (
            "<!DOCTYPE html>\n"
            "<html lang=\"ar\" dir=\"rtl\">\n"
            "<head>\n"
            "  <meta charset=\"UTF-8\" />\n"
            "  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\" />\n"
            "  <meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'self' 'unsafe-inline'; connect-src 'none'; object-src 'none';\" />\n"
            f"  <title>{safe_name}</title>\n"
            "  <link rel=\"stylesheet\" href=\"styles.css\" />\n"
            "</head>\n"
            "<body>\n"
            "  <main class=\"card\">\n"
            f"    <h1>{safe_name}</h1>\n"
            f"    <p>{safe_desc}</p>\n"
            "    <button id=\"action-btn\" type=\"button\">ابدأ الآن</button>\n"
            "    <div id=\"status-out\" class=\"status\"></div>\n"
            "  </main>\n"
            "  <script src=\"app.js\"></script>\n"
            "</body>\n"
            "</html>\n"
        )
        styles_css = (
            "body { margin:0; font-family:system-ui,sans-serif; background:#080D19; color:#F8FAFC; "
            "display:grid; place-items:center; min-height:100vh; padding:20px; }\n"
            ".card { max-width:560px; width:100%; background:#111827; border:1px solid rgba(56,189,248,0.28); "
            "border-radius:14px; padding:28px; box-shadow:0 12px 32px rgba(0,0,0,0.45); }\n"
            "h1 { margin:0 0 10px; color:#38BDF8; }\n"
            "p { color:#94A3B8; line-height:1.7; }\n"
            "button { margin-top:14px; padding:10px 20px; border:none; border-radius:10px; background:#2563EB; "
            "color:#F8FAFC; font-weight:600; cursor:pointer; }\n"
            ".status { margin-top:12px; color:#10B981; font-size:0.9rem; }\n"
        )
        app_js = (
            "document.getElementById('action-btn')?.addEventListener('click', () => {\n"
            "  const out = document.getElementById('status-out');\n"
            "  if (out) out.textContent = 'تم التفاعل بنجاح داخل بيئة المعاينة المعزولة.';\n"
            "});\n"
        )
        readme = f"# {safe_name}\n\n{safe_desc}\n\nGenerated by JABRIX Builder (Sandboxed Preview).\n"
        return {
            "index.html": index_html,
            "styles.css": styles_css,
            "app.js": app_js,
            "README.md": readme,
        }

    def create_builder_project(self, user_id: str, name: str, description: str, files: dict[str, str] | None = None) -> dict[str, Any]:
        clean_name = sanitize_untrusted_text((name or "").strip())[:80]
        clean_desc = redact_secrets(sanitize_untrusted_text((description or "").strip()))[:1000]
        if len(clean_name) < 2:
            raise ValueError("project name must be at least 2 characters")
        if not clean_desc:
            raise ValueError("project description is required")

        proj_files = self._validate_project_files(files) if files else self._generate_starter_project_files(clean_name, clean_desc)
        project_id = f"prj_{secrets.token_hex(6)}"
        now = time.time()
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO v4_builder_projects(project_id, user_id, name, description, files_json, version, created_at, updated_at)
                VALUES(?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (project_id, user_id, clean_name, clean_desc, json.dumps(proj_files, ensure_ascii=False), now, now),
            )
        return {
            "project_id": project_id,
            "user_id": user_id,
            "name": clean_name,
            "description": clean_desc,
            "version": 1,
            "files": proj_files,
            "sandbox_policy": {
                "iframe_sandbox": "allow-scripts",
                "server_execution": False,
                "network_access": "blocked",
                "filesystem_access": "virtual_only",
            },
            "created_at": now,
            "updated_at": now,
        }

    def list_builder_projects(self, user_id: str) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT project_id, name, description, version, created_at, updated_at FROM v4_builder_projects WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()
        return [
            {
                "project_id": r[0],
                "name": r[1],
                "description": r[2],
                "version": r[3],
                "created_at": r[4],
                "updated_at": r[5],
            }
            for r in rows
        ]

    def get_builder_project(self, user_id: str, project_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT project_id, user_id, name, description, files_json, version, created_at, updated_at FROM v4_builder_projects WHERE project_id = ? AND user_id = ?",
                (project_id, user_id),
            ).fetchone()
        if not row:
            return None
        return {
            "project_id": row[0],
            "user_id": row[1],
            "name": row[2],
            "description": row[3],
            "files": json.loads(row[4]),
            "version": row[5],
            "created_at": row[6],
            "updated_at": row[7],
            "sandbox_policy": {
                "iframe_sandbox": "allow-scripts",
                "server_execution": False,
                "network_access": "blocked",
                "filesystem_access": "virtual_only",
            },
        }

    def update_builder_project(self, user_id: str, project_id: str, *, files_patch: dict[str, str], instruction: str = "") -> dict[str, Any]:
        proj = self.get_builder_project(user_id, project_id)
        if not proj:
            raise KeyError("project not found")
        merged = dict(proj["files"])
        validated_patch = self._validate_project_files(files_patch)
        merged.update(validated_patch)
        merged = self._validate_project_files(merged)
        new_ver = int(proj["version"]) + 1
        now = time.time()
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                "UPDATE v4_builder_projects SET files_json = ?, version = ?, updated_at = ? WHERE project_id = ? AND user_id = ?",
                (json.dumps(merged, ensure_ascii=False), new_ver, now, project_id, user_id),
            )
        return {**proj, "files": merged, "version": new_ver, "updated_at": now, "last_instruction": sanitize_untrusted_text(instruction)}

    def export_builder_project(self, user_id: str, project_id: str) -> dict[str, Any]:
        proj = self.get_builder_project(user_id, project_id)
        if not proj:
            raise KeyError("project not found")
        checksums = {
            fname: hashlib.sha256(content.encode("utf-8")).hexdigest()
            for fname, content in proj["files"].items()
        }
        return {
            "project_id": proj["project_id"],
            "name": proj["name"],
            "version": proj["version"],
            "file_count": len(proj["files"]),
            "checksums_sha256": checksums,
            "files": proj["files"],
        }

    def create_deploy_plan(self, user_id: str, project_id: str, *, confirmed: bool = False) -> dict[str, Any]:
        if not confirmed:
            raise ValueError("explicit user confirmation (confirmed=true) is required before preparing deployment")
        proj = self.get_builder_project(user_id, project_id)
        if not proj:
            raise KeyError("project not found")
        self.log_security_event(user_id, "builder_deploy_plan_generated", "info", f"project_id={project_id} version={proj['version']}")
        return {
            "project_id": project_id,
            "version": proj["version"],
            "status": "DRY_RUN_PLAN_READY",
            "external_deployment_executed": False,
            "executed_external_deploy": False,
            "files_to_publish": sorted(proj["files"].keys()),
            "note": "Deployment plan prepared; external publishing requires explicit authorization.",
        }

    # ------------------------------------------------------------------
    # PHASE 6: JABRIX RESEARCH (DOCUMENT ANALYSIS, TABLES & SOURCE SEPARATION)
    # ------------------------------------------------------------------

    @staticmethod
    def analyze_research_document(
        *,
        query: str,
        filename: str = "",
        content_text: str = "",
        raw_bytes_b64: str = "",
        external_snippets: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        clean_query = sanitize_untrusted_text((query or "").strip())
        if not clean_query:
            raise ValueError("research query is required")

        extracted_text = ""
        clean_filename = Path(filename or "document.txt").name
        if raw_bytes_b64:
            ext = Path(clean_filename).suffix.lower()
            if ext not in ALLOWED_RESEARCH_EXTENSIONS:
                raise ValueError(f"unsupported file format '{ext}'; allowed: {', '.join(ALLOWED_RESEARCH_EXTENSIONS)}")
            try:
                raw_bytes = base64.b64decode(raw_bytes_b64, validate=True)
            except Exception as exc:
                raise ValueError("invalid base64 file payload") from exc
            if len(raw_bytes) > MAX_UPLOAD_BYTES:
                raise ValueError(f"file exceeds maximum size ({MAX_UPLOAD_BYTES} bytes)")
            extracted_text = extract_text_in_worker(clean_filename, raw_bytes)
        elif content_text:
            ext = Path(clean_filename).suffix.lower()
            if ext and ext not in ALLOWED_RESEARCH_EXTENSIONS:
                raise ValueError(f"unsupported file format '{ext}'; allowed: {', '.join(ALLOWED_RESEARCH_EXTENSIONS)}")
            if len(content_text.encode("utf-8")) > MAX_UPLOAD_BYTES:
                raise ValueError(f"file exceeds maximum size ({MAX_UPLOAD_BYTES} bytes)")
            extracted_text = content_text

        safe_doc = redact_secrets(sanitize_untrusted_text(extracted_text))
        lines = [ln.strip() for ln in safe_doc.splitlines() if ln.strip()]

        # Extract markdown/CSV structured tables
        extracted_tables: list[dict[str, Any]] = []
        pipe_rows = [
            [c.strip() for c in ln.strip("|").split("|")]
            for ln in lines
            if "|" in ln and not re.fullmatch(r"[\s|:\-]+", ln)
        ]
        if len(pipe_rows) >= 2:
            extracted_tables.append({"format": "markdown", "headers": pipe_rows[0], "rows": pipe_rows[1:]})
        elif clean_filename.lower().endswith(".csv") and len(lines) >= 2:
            csv_rows = [[c.strip() for c in ln.split(",")] for ln in lines[:50]]
            extracted_tables.append({"format": "csv", "headers": csv_rows[0], "rows": csv_rows[1:]})

        # Document-derived facts vs External facts (strictly separated)
        document_facts = [
            {
                "source_type": "document",
                "source": f"{clean_filename}#L{idx + 1}",
                "text": ln[:300],
            }
            for idx, ln in enumerate(lines[:5])
        ]
        external_facts = [
            {
                "source_type": "external",
                "source": str(item.get("source") or item.get("url") or "external"),
                "text": redact_secrets(sanitize_untrusted_text(str(item.get("text") or "")))[:300],
            }
            for item in (external_snippets or [])[:5]
            if item.get("text")
        ]

        summary_parts = [f["text"] for f in document_facts[:3]]
        summary = " — ".join(summary_parts) if summary_parts else "لم يتم إرفاق نص مستند للتحليل."
        return {
            "query": clean_query,
            "filename": clean_filename if safe_doc else None,
            "summary": summary,
            "extracted_tables": extracted_tables,
            "document_facts": document_facts,
            "external_facts": external_facts,
            "source_separation_verified": True,
        }

    # ------------------------------------------------------------------
    # PHASE 8: SUBSCRIPTIONS & BILLING CONNECTED TO PersistentQuotaManager
    # ------------------------------------------------------------------

    @staticmethod
    def list_plans() -> list[dict[str, Any]]:
        return [dict(v) for v in SUBSCRIPTION_PLANS.values()]

    def get_effective_quota_limits(self, user_id: str) -> dict[str, Any]:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT plan_id FROM v4_subscriptions WHERE user_id = ?", (user_id,)).fetchone()
        plan_id = row[0] if (row and row[0] in SUBSCRIPTION_PLANS) else "free"
        return dict(SUBSCRIPTION_PLANS[plan_id])

    def get_subscription(self, user_id: str, *, quota_mgr: Any = None) -> dict[str, Any]:
        now = time.time()
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO v4_subscriptions(user_id, plan_id, status, started_at, renews_at, updated_at)
                VALUES(?, 'free', 'active', ?, ?, ?)
                """,
                (user_id, now, now + 30 * 86400.0, now),
            )
            row = conn.execute(
                "SELECT plan_id, status, started_at, renews_at, updated_at FROM v4_subscriptions WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        plan = SUBSCRIPTION_PLANS.get(row[0], SUBSCRIPTION_PLANS["free"])
        usage = quota_mgr.get_user_usage(user_id) if quota_mgr else {"count": 0, "tokens": 0}
        return {
            "user_id": user_id,
            "plan": plan,
            "status": row[1],
            "started_at": row[2],
            "renews_at": row[3],
            "usage_today": usage,
            "payment_provider_status": "NOT_CONFIGURED_PENDING_AUTHORIZATION",
        }

    def change_subscription(
        self,
        user_id: str,
        plan_id: str,
        *,
        confirmed: bool = False,
        quota_mgr: Any = None,
    ) -> dict[str, Any]:
        pid = (plan_id or "").lower().strip()
        if pid not in SUBSCRIPTION_PLANS:
            raise ValueError(f"invalid plan_id '{pid}'; choose from free, plus, pro, business")
        target = SUBSCRIPTION_PLANS[pid]
        if target["price_usd_monthly"] > 0 and not confirmed:
            raise ValueError("explicit confirmation (confirmed=true) is required to switch to a paid plan")

        now = time.time()
        inv_id = f"inv_{secrets.token_hex(6)}"
        inv_status = "free_tier" if target["price_usd_monthly"] == 0 else "pending_payment_authorization"
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO v4_subscriptions(user_id, plan_id, status, started_at, renews_at, updated_at)
                VALUES(?, ?, 'active', ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    plan_id = excluded.plan_id,
                    status = 'active',
                    renews_at = excluded.renews_at,
                    updated_at = excluded.updated_at
                """,
                (user_id, pid, now, now + 30 * 86400.0, now),
            )
            conn.execute(
                """
                INSERT INTO v4_billing_history(invoice_id, user_id, plan_id, amount_usd, currency, status, created_at, note)
                VALUES(?, ?, ?, ?, 'USD', ?, ?, ?)
                """,
                (inv_id, user_id, pid, float(target["price_usd_monthly"]), inv_status, now, f"Plan switch to {target['name']}"),
            )
        self.log_security_event(user_id, "subscription_changed", "info", f"plan={pid} status={inv_status}")
        return self.get_subscription(user_id, quota_mgr=quota_mgr)

    def list_billing_history(self, user_id: str) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT invoice_id, plan_id, amount_usd, currency, status, created_at, note FROM v4_billing_history WHERE user_id = ? ORDER BY created_at DESC LIMIT 50",
                (user_id,),
            ).fetchall()
        return [
            {
                "invoice_id": r[0],
                "plan_id": r[1],
                "amount_usd": r[2],
                "currency": r[3],
                "status": r[4],
                "created_at": r[5],
                "note": r[6],
            }
            for r in rows
        ]

    # ------------------------------------------------------------------
    # PHASE 9: ADMIN DASHBOARD ANALYTICS & RBAC OPERATIONS
    # ------------------------------------------------------------------

    def get_admin_overview(self, *, users_mgr: Any, sessions_mgr: Any, gateway: Any) -> dict[str, Any]:
        users = users_mgr.list_users()
        with closing(self._connect()) as conn:
            sub_rows = conn.execute(
                "SELECT plan_id, COUNT(*) FROM v4_subscriptions GROUP BY plan_id"
            ).fetchall()
            proj_count = conn.execute("SELECT COUNT(*) FROM v4_builder_projects").fetchone()[0]
        subs_by_plan = {r[0]: int(r[1]) for r in sub_rows}
        telemetry = gateway.get_telemetry_summary() if gateway else {}
        return {
            "total_users": len(users),
            "users": users,
            "active_sessions": len(getattr(sessions_mgr, "_sessions", {})),
            "builder_projects_total": int(proj_count),
            "subscriptions_by_plan": subs_by_plan,
            "gateway_telemetry": telemetry,
            "security_events": self.list_security_events(limit=30),
        }

    def admin_update_user_role(self, users_mgr: Any, admin_uid: str, target_user_id: str, new_role: str) -> dict[str, Any]:
        role = (new_role or "").lower().strip()
        if role not in ("user", "admin"):
            raise ValueError("role must be 'user' or 'admin'")
        updated_user = None
        with users_mgr._lock:
            for uname, u in users_mgr._users.items():
                if u["user_id"] == target_user_id:
                    u["role"] = role
                    updated_user = {"user_id": u["user_id"], "username": u["username"], "role": role}
                    if users_mgr.db_path:
                        with closing(users_mgr._connect()) as uconn, uconn:
                            uconn.execute("UPDATE prod_users SET role = ? WHERE user_id = ?", (role, target_user_id))
                    break
        if not updated_user:
            raise KeyError("target user not found")
        self.log_security_event(admin_uid, "admin_role_changed", "warn", f"target={target_user_id} new_role={role}")
        return updated_user
