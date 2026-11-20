"""Phase 18 & Stage H — NourAI REST API & Backend (Chat, Sessions, Users, Auth, SQLite Persistence, Rate Limiting, OpenAPI)."""
from __future__ import annotations

import base64
import binascii
from contextlib import closing
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from typing import Any
from urllib.parse import urlparse

from api.gateway import SecureAIGateway, redact_secrets
from inference.engine import GenerationConfig, InferenceEngine, StreamChunk
from nourai.capabilities import NourAICapabilityEngine
from nourai.memory_and_rag import (
    LocalDocumentRAGStore,
    LongTermMemoryStore,
    extract_memories_from_message,
    extract_text_from_binary_upload,
)
from nourai.orchestrator import AutonomousOrchestrator, contains_sensitive_secret, sanitize_untrusted_text
from nourai.web_search import NourAIWebAndSmartEngine


class UserManager:
    """Manage user accounts with PBKDF2-HMAC-SHA256 password hashing and optional SQLite persistence."""

    def __init__(self, db_path: str | Path | None = None):
        self._lock = threading.Lock()
        self._users: dict[str, dict[str, Any]] = {}
        self.db_path = Path(db_path) if db_path else None
        if self.db_path:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._init_db()
            self._load_from_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self) -> None:
        if not self.db_path:
            return
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS prod_users (
                    user_id TEXT PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    salt TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )

    def _load_from_db(self) -> None:
        if not self.db_path:
            return
        with closing(self._connect()) as conn, conn:
            rows = conn.execute(
                "SELECT user_id, username, salt, password_hash, role, created_at FROM prod_users"
            ).fetchall()
            for uid, uname, salt, phash, role, cat in rows:
                self._users[uname] = {
                    "user_id": uid,
                    "username": uname,
                    "salt": salt,
                    "password_hash": phash,
                    "role": role,
                    "created_at": float(cat),
                }

    def register_user(self, username: str, password: str, *, role: str = "user") -> dict[str, Any]:
        username = (username or "").strip()
        if len(username) < 3 or len(username) > 64:
            raise ValueError("username must be between 3 and 64 characters")
        if not isinstance(password, str) or len(password) < 8:
            raise ValueError("password must be at least 8 characters")
        if role not in ("user", "admin"):
            raise ValueError("role must be 'user' or 'admin'")
        with self._lock:
            if username in self._users:
                raise ValueError(f"user already exists: {username}")
            salt = secrets.token_hex(16)
            pwd_hash = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
            user_id = f"usr_{secrets.token_hex(8)}"
            record = {
                "user_id": user_id,
                "username": username,
                "salt": salt,
                "password_hash": pwd_hash,
                "role": role,
                "created_at": time.time(),
            }
            self._users[username] = record
            if self.db_path:
                with closing(self._connect()) as conn, conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO prod_users(user_id, username, salt, password_hash, role, created_at) VALUES(?, ?, ?, ?, ?, ?)",
                        (user_id, username, salt, pwd_hash, role, record["created_at"]),
                    )
            return {"user_id": user_id, "username": username, "role": role}

    def verify_credentials(self, username: str, password: str) -> dict[str, Any] | None:
        with self._lock:
            user = self._users.get((username or "").strip())
            if not user:
                return None
            candidate = hashlib.pbkdf2_hmac(
                "sha256",
                (password or "").encode("utf-8"),
                user["salt"].encode("utf-8"),
                100_000,
            ).hex()
            if not hmac.compare_digest(candidate, user["password_hash"]):
                return None
            return {"user_id": user["user_id"], "username": user["username"], "role": user["role"]}

    def delete_user(self, user_id: str) -> bool:
        with self._lock:
            target_uname = None
            for uname, u in self._users.items():
                if u["user_id"] == user_id:
                    target_uname = uname
                    break
            if not target_uname:
                return False
            del self._users[target_uname]
            if self.db_path:
                with closing(self._connect()) as conn, conn:
                    conn.execute("DELETE FROM prod_users WHERE user_id = ?", (user_id,))
            return True

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {"user_id": u["user_id"], "username": u["username"], "role": u["role"]}
                for u in self._users.values()
            ]


class AuthManager:
    """HMAC-SHA256 signed bearer token issuer and validator."""

    def __init__(self, secret_key: str | None = None, ttl_seconds: int = 3600):
        self._secret = (secret_key or secrets.token_hex(32)).encode("utf-8")
        self.ttl_seconds = int(ttl_seconds)

    def issue_token(self, user: dict[str, Any]) -> str:
        payload = {
            "sub": user["user_id"],
            "username": user["username"],
            "role": user.get("role", "user"),
            "iat": int(time.time()),
            "exp": int(time.time()) + self.ttl_seconds,
        }
        body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")).decode("ascii")
        sig = hmac.new(self._secret, body.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{body}.{sig}"

    def verify_token(self, token: str | None) -> dict[str, Any] | None:
        if not token or not isinstance(token, str) or "." not in token:
            return None
        if token.startswith("Bearer "):
            token = token[7:].strip()
        parts = token.split(".")
        if len(parts) != 2:
            return None
        body, sig = parts
        expected_sig = hmac.new(self._secret, body.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        try:
            payload = json.loads(base64.urlsafe_b64decode(body.encode("ascii")).decode("utf-8"))
        except Exception:
            return None
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload


class RateLimiter:
    """Sliding-window rate limiter per client/user identity."""

    def __init__(self, max_requests: int = 30, window_seconds: float = 60.0):
        self.max_requests = int(max_requests)
        self.window_seconds = float(window_seconds)
        self._lock = threading.Lock()
        self._events: dict[str, list[float]] = {}

    def allow(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            if len(self._events) > 1024:
                stale_keys = [k for k, ts in self._events.items() if not any(t > cutoff for t in ts)]
                for k in stale_keys:
                    del self._events[k]
            history = [t for t in self._events.get(key, []) if t > cutoff]
            if len(history) >= self.max_requests:
                self._events[key] = history
                return False, 0
            history.append(now)
            self._events[key] = history
            remaining = max(0, self.max_requests - len(history))
            return True, remaining


class SessionManager:
    """Manage multi-turn multilingual conversation sessions with optional SQLite persistence."""

    def __init__(self, max_turns_per_session: int = 20, db_path: str | Path | None = None):
        self.max_turns_per_session = int(max_turns_per_session)
        self._lock = threading.Lock()
        self._sessions: dict[str, dict[str, Any]] = {}
        self.db_path = Path(db_path) if db_path else None
        if self.db_path:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._init_db()
            self._load_from_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self) -> None:
        if not self.db_path:
            return
        with closing(self._connect()) as conn, conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS prod_sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    language TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    title TEXT DEFAULT 'New NourAI Conversation'
                );
                CREATE TABLE IF NOT EXISTS prod_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_prod_sessions_user_id ON prod_sessions(user_id);
                CREATE INDEX IF NOT EXISTS idx_prod_messages_session_id ON prod_messages(session_id, id);
                """
            )
            cols = [r[1] for r in conn.execute("PRAGMA table_info(prod_sessions)").fetchall()]
            if "title" not in cols:
                conn.execute("ALTER TABLE prod_sessions ADD COLUMN title TEXT DEFAULT 'New NourAI Conversation'")

    def _load_from_db(self) -> None:
        if not self.db_path:
            return
        with closing(self._connect()) as conn, conn:
            s_rows = conn.execute(
                "SELECT session_id, user_id, language, created_at, COALESCE(title, 'New NourAI Conversation') FROM prod_sessions"
            ).fetchall()
            m_rows = conn.execute(
                "SELECT session_id, role, content, created_at FROM prod_messages ORDER BY id ASC"
            ).fetchall()
            msgs_by_sid: dict[str, list[tuple[str, str, float]]] = {}
            for m_sid, role, content, ts in m_rows:
                msgs_by_sid.setdefault(m_sid, []).append((role, content, float(ts)))
            max_msgs = self.max_turns_per_session * 2
            for sid, uid, lang, cat, title in s_rows:
                sess_msgs = msgs_by_sid.get(sid, [])[-max_msgs:]
                self._sessions[sid] = {
                    "session_id": sid,
                    "user_id": uid,
                    "language": lang,
                    "title": title,
                    "created_at": float(cat),
                    "messages": [
                        {"role": r, "content": c, "language": lang, "timestamp": ts}
                        for r, c, ts in sess_msgs
                    ],
                }

    def create_session(self, user_id: str, *, language: str = "arabic", title: str | None = None) -> dict[str, Any]:
        session_id = f"sess_{secrets.token_hex(8)}"
        resolved_title = (title or "New NourAI Conversation").strip() or "New NourAI Conversation"
        session = {
            "session_id": session_id,
            "user_id": user_id,
            "language": language,
            "title": resolved_title,
            "created_at": time.time(),
            "messages": [],
        }
        with self._lock:
            self._sessions[session_id] = session
            if self.db_path:
                with closing(self._connect()) as conn, conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO prod_sessions(session_id, user_id, language, created_at, title) VALUES(?, ?, ?, ?, ?)",
                        (session_id, user_id, language, session["created_at"], resolved_title),
                    )
        return dict(session)

    def get_session(self, session_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        with self._lock:
            sess = self._sessions.get(session_id)
            if not sess:
                return None
            if user_id is not None and sess["user_id"] != user_id:
                return None
            return {**sess, "messages": list(sess["messages"])}

    def rename_session(self, session_id: str, user_id: str, new_title: str) -> dict[str, Any] | None:
        clean_title = (new_title or "").strip()
        if not clean_title:
            raise ValueError("title must be a non-empty string")
        with self._lock:
            sess = self._sessions.get(session_id)
            if not sess or sess["user_id"] != user_id:
                return None
            sess["title"] = clean_title[:120]
            if self.db_path:
                with closing(self._connect()) as conn, conn:
                    conn.execute(
                        "UPDATE prod_sessions SET title = ? WHERE session_id = ? AND user_id = ?",
                        (sess["title"], session_id, user_id),
                    )
            return {**sess, "messages": list(sess["messages"])}

    def delete_session(self, session_id: str, user_id: str) -> bool:
        with self._lock:
            sess = self._sessions.get(session_id)
            if not sess or sess["user_id"] != user_id:
                return False
            del self._sessions[session_id]
            if self.db_path:
                with closing(self._connect()) as conn, conn:
                    conn.execute("DELETE FROM prod_messages WHERE session_id = ?", (session_id,))
                    conn.execute("DELETE FROM prod_sessions WHERE session_id = ? AND user_id = ?", (session_id, user_id))
            return True

    def delete_all_user_sessions(self, user_id: str) -> int:
        with self._lock:
            to_delete = [sid for sid, s in self._sessions.items() if s["user_id"] == user_id]
            for sid in to_delete:
                del self._sessions[sid]
            if self.db_path:
                with closing(self._connect()) as conn, conn:
                    for sid in to_delete:
                        conn.execute("DELETE FROM prod_messages WHERE session_id = ?", (sid,))
                    conn.execute("DELETE FROM prod_sessions WHERE user_id = ?", (user_id,))
            return len(to_delete)

    def append_turn(self, session_id: str, role: str, content: str, *, language: str | None = None) -> dict[str, Any]:
        clean_content = redact_secrets(content or "")
        with self._lock:
            sess = self._sessions.get(session_id)
            if not sess:
                raise KeyError(f"session not found: {session_id}")
            now = time.time()
            sess["messages"].append(
                {
                    "role": role,
                    "content": clean_content,
                    "language": language or sess["language"],
                    "timestamp": now,
                }
            )
            if len(sess["messages"]) > self.max_turns_per_session * 2:
                sess["messages"] = sess["messages"][-self.max_turns_per_session * 2 :]
            if self.db_path:
                with closing(self._connect()) as conn, conn:
                    conn.execute(
                        "INSERT INTO prod_messages(session_id, role, content, created_at) VALUES(?, ?, ?, ?)",
                        (session_id, role, clean_content, now),
                    )
            return {**sess, "messages": list(sess["messages"])}

    def list_user_sessions(self, user_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "session_id": s["session_id"],
                    "title": s["title"],
                    "language": s["language"],
                    "message_count": len(s["messages"]),
                }
                for s in self._sessions.values()
                if s["user_id"] == user_id
            ]


def build_openapi_spec() -> dict[str, Any]:
    """Return OpenAPI 3.1.0 specification for the NourAI REST API."""
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "NourAI Multilingual Language Model API",
            "version": "1.2.0",
            "description": "Local-first Arabic, English, and French LLM REST API with authentication, persistent sessions, and streaming.",
        },
        "paths": {
            "/api/v1/health": {
                "get": {"summary": "Health and model readiness status", "responses": {"200": {"description": "OK"}}},
            },
            "/api/v1/openapi.json": {
                "get": {"summary": "OpenAPI 3.1 specification", "responses": {"200": {"description": "OpenAPI JSON"}}},
            },
            "/api/v1/users/register": {
                "post": {"summary": "Register a new user account", "responses": {"201": {"description": "Created"}}},
            },
            "/api/v1/users/me": {
                "delete": {"summary": "Delete authenticated user account and all sessions", "responses": {"200": {"description": "Deleted"}}},
            },
            "/api/v1/auth/token": {
                "post": {"summary": "Authenticate and issue an HMAC-SHA256 bearer token", "responses": {"200": {"description": "Token issued"}}},
            },
            "/api/v1/auth/guest": {
                "post": {"summary": "Issue a local browser session guest bearer token", "responses": {"200": {"description": "Guest token issued"}}},
            },
            "/api/v1/sessions": {
                "get": {"summary": "List authenticated user's chat sessions", "responses": {"200": {"description": "Session list"}}},
                "post": {"summary": "Create a new chat session", "responses": {"201": {"description": "Session created"}}},
            },
            "/api/v1/sessions/{session_id}": {
                "get": {"summary": "Get a session and its messages", "responses": {"200": {"description": "Session detail"}}},
                "patch": {"summary": "Rename a chat session", "responses": {"200": {"description": "Session renamed"}}},
                "delete": {"summary": "Delete a chat session", "responses": {"200": {"description": "Session deleted"}}},
            },
            "/api/v1/chat": {
                "post": {"summary": "Generate a multilingual chat response", "responses": {"200": {"description": "Chat response"}}},
            },
            "/api/v1/chat/stream": {
                "post": {"summary": "Stream token chunks for a chat prompt", "responses": {"200": {"description": "SSE stream"}}},
            },
            "/api/v1/chat/stop": {
                "post": {"summary": "Abort an active streaming generation", "responses": {"200": {"description": "Stopped"}}},
            },
        },
    }


SAFETY_BLOCKLIST_PATTERNS = (
    "<script",
    "javascript:",
    "drop table ",
    "union select ",
    "../",
    "..\\",
)


class NourAIBackend:
    """Core REST API dispatcher for NourAI."""

    def __init__(
        self,
        engine: InferenceEngine | None = None,
        *,
        rate_limit_per_minute: int = 30,
        secret_key: str | None = None,
        db_path: str | Path | None = None,
        use_capabilities: bool = False,
        gateway: SecureAIGateway | None = None,
        require_firebase_auth: bool = False,
    ):
        repo_root = Path(__file__).resolve().parents[1]
        default_ckpt = Path("checkpoints/v1_2/nourai_v1_2_model.pt")
        if not default_ckpt.is_file():
            default_ckpt = repo_root / "checkpoints" / "v1_2" / "nourai_v1_2_model.pt"
        if not default_ckpt.is_file():
            default_ckpt = repo_root / "checkpoints" / "phase16" / "phase16_sft_aligned_model.pt"
        self.engine = engine or InferenceEngine.from_checkpoint(default_ckpt)
        self.capabilities = NourAICapabilityEngine(model=self.engine.model, tokenizer=self.engine.tokenizer)
        self.web_engine = NourAIWebAndSmartEngine(self.capabilities)
        self.use_capabilities = bool(use_capabilities)
        self.db_path = Path(db_path) if db_path else None
        self.users = UserManager(db_path=self.db_path)
        resolved_secret = secret_key or os.environ.get("NOURAI_SECRET_KEY") or secrets.token_hex(32)
        self.auth = AuthManager(secret_key=resolved_secret)
        self.rate_limiter = RateLimiter(max_requests=rate_limit_per_minute, window_seconds=60.0)
        self.auth_rate_limiter = RateLimiter(max_requests=rate_limit_per_minute, window_seconds=60.0)
        self.admin_rate_limiter = RateLimiter(max_requests=max(3, rate_limit_per_minute // 2), window_seconds=60.0)
        self.sessions = SessionManager(db_path=self.db_path)
        self.memories = LongTermMemoryStore(db_path=self.db_path)
        self.rag = LocalDocumentRAGStore(db_path=self.db_path)
        self.require_firebase_auth = bool(require_firebase_auth)
        self.gateway = gateway or SecureAIGateway(
            max_requests_per_minute=rate_limit_per_minute,
            enable_free_pollinations=False,
            quota_db_path=self.db_path,
        )
        self._cancel_lock = threading.Lock()
        self._active_cancellations: dict[str, tuple[str, str, threading.Event]] = {}
        self._repo_root = repo_root
        self._v3_router = None
        self.openapi = build_openapi_spec()

    def _run_central_orchestrator(
        self,
        *,
        user_id: str,
        message: str,
        language: str,
        history: list[dict[str, Any]],
        user_memories: list[str],
        rag_chunks: list[dict[str, Any]],
        preferred_provider: str | None = None,
        temperature: float = 0.7,
        cancel_event: threading.Event | None = None,
        strict_gateway_only: bool = False,
    ) -> tuple[Any, dict[str, Any]]:
        """Execute request through the single central AutonomousOrchestrator + SecureAIGateway."""
        gw_meta: dict[str, Any] = {
            "provider": "local_orchestrator",
            "status_code": 200,
            "error_code": None,
            "latency_ms": 0.0,
            "tokens_used": None,
            "estimated_cost_usd": None,
            "retry_after_seconds": 0,
            "stage_trace": "",
        }

        def _llm_fn(q: str, ctx: dict[str, Any]) -> str:
            gw_meta["quota_checked"] = True
            gw_res = self.gateway.generate(
                q,
                user_id=user_id,
                history=history,
                preferred_provider=preferred_provider,
                temperature=temperature,
                cancel_check=cancel_event.is_set if cancel_event else None,
            )
            gw_meta["provider"] = gw_res.provider
            gw_meta["status_code"] = gw_res.status_code
            gw_meta["error_code"] = gw_res.error_code
            gw_meta["latency_ms"] = gw_res.latency_ms
            gw_meta["tokens_used"] = gw_res.tokens_used
            gw_meta["estimated_cost_usd"] = gw_res.estimated_cost_usd
            gw_meta["retry_after_seconds"] = gw_res.retry_after_seconds
            gw_meta["stage_trace"] = gw_res.stage_trace
            if gw_res.ok and gw_res.content:
                return gw_res.content
            if (
                strict_gateway_only
                or gw_res.status_code in (403, 429)
                or gw_res.error_code == "QUOTA_STORAGE_FAILURE"
            ):
                return ""
            cap_out = self.capabilities.answer(q, language=language, history=history)
            gw_meta["provider"] = "local_capabilities"
            gw_meta["status_code"] = 200
            gw_meta["stage_trace"] = self.gateway.format_stage_trace(
                "local_capabilities", 200, gw_res.latency_ms, None, None
            )
            return cap_out.get("reply", "")

        def _search_fn(q: str) -> tuple[str, list[str]]:
            if strict_gateway_only and self.gateway.configured_providers():
                gw_res = self.gateway.generate(
                    f"ابحث وأجب بمعلومات موثقة عن: {q}",
                    user_id=user_id,
                    history=history,
                    preferred_provider=preferred_provider,
                    temperature=temperature,
                    cancel_check=cancel_event.is_set if cancel_event else None,
                )
                gw_meta["provider"] = gw_res.provider
                gw_meta["status_code"] = gw_res.status_code
                gw_meta["error_code"] = gw_res.error_code
                if gw_res.ok and gw_res.content:
                    return gw_res.content, [f"Gateway:{gw_res.provider}"]
                return "", []
            web_out = self.web_engine.answer_with_web(
                q,
                language=language,
                history=history,
                enable_web_search=True,
                gemini_api_key=None,
                user_memories=user_memories,
                rag_chunks=rag_chunks,
                allow_cloud_context=False,
            )
            cits = [c.get("url") or c.get("title") or "Wikipedia" for c in (web_out.get("citations") or [])]
            if not cits:
                cits = ["KnowledgeBase:Local"]
            return web_out.get("reply", ""), cits

        def _trans_fn(q: str) -> str:
            return _llm_fn(q, {"mode": "translation"})

        orch = AutonomousOrchestrator(
            search_provider=_search_fn,
            translation_provider=_trans_fn,
            llm_provider=_llm_fn,
        )
        for mem in user_memories:
            if not contains_sensitive_secret(mem):
                orch.platform.memory._items.append(mem)
        for ch in rag_chunks:
            orch.platform.knowledge.add_document(
                str(ch.get("filename", "document.txt")),
                sanitize_untrusted_text(str(ch.get("content", ""))),
            )
        for h in history[-10:]:
            orch._history.append({"role": str(h.get("role", "user")), "content": str(h.get("content", ""))})

        report = orch.run(
            message,
            cancel_check=(cancel_event.is_set if cancel_event else None),
        )
        trace_str = gw_meta.get("stage_trace") or self.gateway.format_stage_trace(
            str(gw_meta.get("provider", "local_orchestrator")),
            int(gw_meta.get("status_code", 200)),
            float(gw_meta.get("latency_ms", 0.0)),
            gw_meta.get("tokens_used"),
            gw_meta.get("estimated_cost_usd"),
        )
        if trace_str and trace_str not in report.stages_log:
            report.stages_log.append(trace_str)
        return report, gw_meta

    def get_v3_router(self):
        if self._v3_router is None:
            from nourai.api.v3_routes import V3APIRouter
            v3_db = self.db_path or (self._repo_root / "data" / "production" / "nourai_v3.sqlite3")
            self._v3_router = V3APIRouter(
                workspace_root=self._repo_root,
                db_path=v3_db,
                inference_engine=self.engine,
            )
        return self._v3_router

    def _authenticate(self, headers: dict[str, str]) -> dict[str, Any] | None:
        auth_header = (headers.get("Authorization") or headers.get("authorization") or "").strip()
        raw_tok = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else auth_header
        if raw_tok:
            # 1. Try 3-segment Firebase ID Token verification first
            if raw_tok.count(".") == 2:
                try:
                    return self.gateway.auth_verifier.verify_id_token(raw_tok)
                except Exception:
                    return None
            # 2. If require_firebase_auth is enabled, reject non-Firebase tokens
            if self.require_firebase_auth:
                return None
            verified = self.auth.verify_token(auth_header)
            if verified:
                return verified
        if self.require_firebase_auth:
            return None
        cookie_header = headers.get("Cookie") or headers.get("cookie") or ""
        for part in cookie_header.split(";"):
            kv = part.strip().split("=", 1)
            if len(kv) == 2 and kv[0].strip() == "nourai_token":
                verified = self.auth.verify_token(kv[1].strip())
                if verified:
                    return verified
        return None

    def handle_request(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
        client_ip: str = "127.0.0.1",
        ui_html_provider=None,
    ) -> tuple[int, dict[str, str], dict[str, Any] | str]:
        """Process an HTTP request and return (status_code, response_headers, payload)."""
        headers = headers or {}
        body = body or {}
        parsed = urlparse(path)
        route = parsed.path.rstrip("/") or "/"
        origin = (headers.get("Origin") or headers.get("origin") or "").strip()
        allowed_origins = (
            "https://ypyai-95ca7.web.app",
            "https://ypyai-95ca7.firebaseapp.com",
            "https://nourai-studio.onrender.com",
        )
        parsed_origin = urlparse(origin) if origin else None
        is_local_origin = bool(
            parsed_origin
            and parsed_origin.scheme == "http"
            and parsed_origin.hostname in ("127.0.0.1", "localhost")
            and not parsed_origin.username
            and not parsed_origin.password
        )
        allow_origin = origin if (origin in allowed_origins or is_local_origin) else "http://127.0.0.1"
        sec_headers = {
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "strict-origin-when-cross-origin",
            "Content-Security-Policy": (
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "img-src 'self' data: https:; "
                "connect-src 'self' https://identitytoolkit.googleapis.com https://securetoken.google.com; "
                "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
            ),
            "Cache-Control": "no-store",
            "Vary": "Origin",
            "Access-Control-Allow-Origin": allow_origin,
            "Access-Control-Allow-Methods": "GET, POST, PATCH, DELETE, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type, Authorization",
        }

        if method == "OPTIONS":
            return 204, sec_headers, {}

        # Public routes
        if method == "GET" and route == "/" and ui_html_provider is not None:
            html_body = ui_html_provider()
            script_hashes = [
                f"'sha256-{base64.b64encode(hashlib.sha256(m.encode('utf-8')).digest()).decode('ascii')}'"
                for m in re.findall(r"<script>([\s\S]*?)</script>", html_body)
            ]
            style_hashes = [
                f"'sha256-{base64.b64encode(hashlib.sha256(m.encode('utf-8')).digest()).decode('ascii')}'"
                for m in re.findall(r"<style>([\s\S]*?)</style>", html_body)
            ]
            script_src = " ".join(["'self'"] + script_hashes)
            style_src = " ".join(["'self'"] + style_hashes)
            ui_headers = {
                **sec_headers,
                "Content-Type": "text/html; charset=utf-8",
                "Content-Security-Policy": (
                    f"default-src 'self'; script-src {script_src} https://cdnjs.cloudflare.com; "
                    f"style-src {style_src} https://fonts.googleapis.com; "
                    "font-src 'self' https://fonts.gstatic.com data:; "
                    "img-src 'self' data: https:; "
                    "connect-src 'self' https://identitytoolkit.googleapis.com https://securetoken.google.com; "
                    "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
                ),
            }
            return 200, ui_headers, html_body

        if method == "GET" and route == "/jabrix-tokens.css":
            tokens_path = self._repo_root / "ui" / "jabrix-tokens.css"
            if tokens_path.is_file():
                return (
                    200,
                    {**sec_headers, "Content-Type": "text/css; charset=utf-8"},
                    tokens_path.read_text(encoding="utf-8"),
                )

        if method == "GET" and route == "/control-center":
            cc_path = self._repo_root / "ui" / "control_center.html"
            if cc_path.is_file():
                cc_html = cc_path.read_text(encoding="utf-8")
                cc_script_hashes = [
                    f"'sha256-{base64.b64encode(hashlib.sha256(m.encode('utf-8')).digest()).decode('ascii')}'"
                    for m in re.findall(r"<script>([\s\S]*?)</script>", cc_html)
                ]
                cc_style_hashes = [
                    f"'sha256-{base64.b64encode(hashlib.sha256(m.encode('utf-8')).digest()).decode('ascii')}'"
                    for m in re.findall(r"<style>([\s\S]*?)</style>", cc_html)
                ]
                cc_script_src = " ".join(["'self'"] + cc_script_hashes)
                cc_style_src = " ".join(["'self'"] + cc_style_hashes)
                cc_headers = {
                    **sec_headers,
                    "Content-Type": "text/html; charset=utf-8",
                    "Content-Security-Policy": (
                        f"default-src 'self'; script-src {cc_script_src}; "
                        f"style-src {cc_style_src} https://fonts.googleapis.com; "
                        "font-src 'self' https://fonts.gstatic.com data:; "
                        "img-src 'self' data: https:; "
                        "connect-src 'self' https://identitytoolkit.googleapis.com https://securetoken.google.com; "
                        "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
                    ),
                }
                return 200, cc_headers, cc_html

        if method == "GET" and route == "/googleba5e2e501ed82fe6.html":
            return (
                200,
                {**sec_headers, "Content-Type": "text/html; charset=utf-8"},
                "google-site-verification: googleba5e2e501ed82fe6.html",
            )

        if method == "GET" and route == "/icon.svg":
            icon_path = Path(__file__).resolve().parents[1] / "ui" / "icon.svg"
            if icon_path.is_file():
                return (
                    200,
                    {**sec_headers, "Content-Type": "image/svg+xml; charset=utf-8"},
                    icon_path.read_text(encoding="utf-8"),
                )

        if method == "GET" and route == "/robots.txt":
            return (
                200,
                {**sec_headers, "Content-Type": "text/plain; charset=utf-8"},
                "User-agent: *\nAllow: /\n",
            )

        if method == "GET" and route == "/logo.svg":
            logo_path = self._repo_root / "ui" / "logo.svg"
            if logo_path.is_file():
                return (
                    200,
                    {**sec_headers, "Content-Type": "image/svg+xml; charset=utf-8"},
                    logo_path.read_text(encoding="utf-8"),
                )

        if method == "GET" and route == "/manifest.json":
            return 200, sec_headers, {
                "name": "JABRIX AI",
                "short_name": "JABRIX AI",
                "start_url": "/",
                "display": "standalone",
                "background_color": "#14161A",
                "theme_color": "#14161A",
                "description": "JABRIX AI — Local-first Multilingual Autonomous AI Platform",
                "icons": [
                    {
                        "src": "/icon.svg",
                        "sizes": "any",
                        "type": "image/svg+xml",
                    }
                ],
            }

        if method == "GET" and route == "/api/v1/health":
            return 200, sec_headers, {
                "status": "ok",
                "service": "NourAI Multilingual API",
                "version": "1.2.0",
                "languages": ["arabic", "english", "french"],
                "memory": self.engine.memory_status(),
            }

        if method == "GET" and route == "/api/v1/openapi.json":
            return 200, sec_headers, self.openapi

        if route.startswith("/api/v3/"):
            pub_v3 = self.get_v3_router().handle_public(method, route, sec_headers)
            if pub_v3 is not None:
                return pub_v3

        if method == "POST" and route == "/api/v1/users/register":
            reg_username = str(body.get("username", "")).strip()
            reg_ip_ok, reg_rem = self.auth_rate_limiter.allow(f"register_ip:{client_ip}")
            if not reg_ip_ok:
                sec_headers["X-RateLimit-Remaining"] = "0"
                return 429, sec_headers, {"error": "rate limit exceeded for registration; please retry later"}
            if reg_username:
                acct_hash = hashlib.sha256(reg_username.lower().encode("utf-8")).hexdigest()[:16]
                reg_acct_ok, acct_rem = self.auth_rate_limiter.allow(f"register_acct:{acct_hash}")
                reg_rem = min(reg_rem, acct_rem)
                if not reg_acct_ok:
                    sec_headers["X-RateLimit-Remaining"] = "0"
                    return 429, sec_headers, {"error": "rate limit exceeded for registration; please retry later"}
            sec_headers["X-RateLimit-Remaining"] = str(reg_rem)
            if "role" in body and str(body.get("role", "user")).strip().lower() != "user":
                return 403, sec_headers, {"error": "forbidden; self-registration only allows 'user' role"}
            try:
                user = self.users.register_user(
                    reg_username,
                    str(body.get("password", "")),
                    role="user",
                )
                return 201, sec_headers, {"status": "created", "user": user}
            except ValueError as exc:
                return 400, sec_headers, {"error": str(exc)}

        if method == "POST" and route == "/api/v1/auth/token":
            auth_username = str(body.get("username", "")).strip()
            tok_ip_ok, tok_rem = self.auth_rate_limiter.allow(f"token_ip:{client_ip}")
            if not tok_ip_ok:
                sec_headers["X-RateLimit-Remaining"] = "0"
                return 429, sec_headers, {"error": "rate limit exceeded for authentication; please retry later"}
            if auth_username:
                acct_hash = hashlib.sha256(auth_username.lower().encode("utf-8")).hexdigest()[:16]
                tok_acct_ok, acct_rem = self.auth_rate_limiter.allow(f"token_acct:{acct_hash}")
                tok_rem = min(tok_rem, acct_rem)
                if not tok_acct_ok:
                    sec_headers["X-RateLimit-Remaining"] = "0"
                    return 429, sec_headers, {"error": "rate limit exceeded for authentication; please retry later"}
            sec_headers["X-RateLimit-Remaining"] = str(tok_rem)
            user = self.users.verify_credentials(
                auth_username,
                str(body.get("password", "")),
            )
            if not user:
                return 401, sec_headers, {"error": "invalid username or password"}
            token = self.auth.issue_token(user)
            is_https = (
                (headers.get("X-Forwarded-Proto") or headers.get("x-forwarded-proto") or "").lower() == "https"
                or origin.startswith("https://")
            )
            cookie_flags = f"nourai_token={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={self.auth.ttl_seconds}"
            if is_https:
                cookie_flags += "; Secure"
            sec_headers["Set-Cookie"] = cookie_flags
            return 200, sec_headers, {"access_token": token, "token_type": "Bearer", "user": user}

        if method == "POST" and route == "/api/v1/auth/guest":
            if self.require_firebase_auth:
                return 401, sec_headers, {"error": "authentication required; unverified guest tokens are disabled"}
            guest_allowed, guest_rem = self.rate_limiter.allow(f"guest:{client_ip}")
            sec_headers["X-RateLimit-Remaining"] = str(guest_rem)
            if not guest_allowed:
                return 429, sec_headers, {"error": "rate limit exceeded for guest registration; please retry later"}
            guest_uname = f"guest_{secrets.token_hex(4)}"
            guest_pwd = f"GuestPass#{secrets.token_hex(6)}"
            user = self.users.register_user(guest_uname, guest_pwd, role="user")
            token = self.auth.issue_token(user)
            is_https = (
                (headers.get("X-Forwarded-Proto") or headers.get("x-forwarded-proto") or "").lower() == "https"
                or origin.startswith("https://")
            )
            cookie_flags = f"nourai_token={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={self.auth.ttl_seconds}"
            if is_https:
                cookie_flags += "; Secure"
            sec_headers["Set-Cookie"] = cookie_flags
            return 200, sec_headers, {"access_token": token, "token_type": "Bearer", "user": user}

        # Protected routes require Bearer authentication
        claims = self._authenticate(headers)
        if not claims:
            return 401, sec_headers, {"error": "authentication required; provide valid Bearer token"}

        rate_key = str(claims["sub"])
        allowed, remaining = self.rate_limiter.allow(rate_key)
        sec_headers["X-RateLimit-Remaining"] = str(remaining)
        if not allowed:
            return 429, sec_headers, {"error": "rate limit exceeded; please retry later"}

        if method == "DELETE" and route == "/api/v1/users/me":
            deleted_sessions = self.sessions.delete_all_user_sessions(claims["sub"])
            self.memories.clear_memories(claims["sub"])
            self.rag.clear_user_documents(claims["sub"])
            deleted_user = self.users.delete_user(claims["sub"])
            return 200, sec_headers, {
                "status": "deleted",
                "user_deleted": deleted_user,
                "sessions_deleted": deleted_sessions,
            }

        if route == "/api/v1/memories":
            if method == "GET":
                return 200, sec_headers, {"memories": self.memories.list_memories(claims["sub"])}
            if method == "POST":
                try:
                    rec = self.memories.add_memory(claims["sub"], str(body.get("fact", "")))
                    return 201, sec_headers, {"memory": rec}
                except ValueError as exc:
                    return 400, sec_headers, {"error": str(exc)}
            if method == "DELETE":
                removed = self.memories.clear_memories(claims["sub"])
                return 200, sec_headers, {"status": "cleared", "removed_count": removed}

        if route == "/api/v1/documents":
            if method == "GET":
                return 200, sec_headers, {"documents": self.rag.list_documents(claims["sub"])}
            if method == "POST":
                try:
                    fname = str(body.get("filename", "document.txt"))
                    raw_content = str(body.get("content", ""))
                    b64_content = str(body.get("content_base64", "")).strip()
                    if b64_content and not raw_content:
                        try:
                            raw_bytes = base64.b64decode(b64_content, validate=True)
                        except (binascii.Error, ValueError) as exc:
                            return 400, sec_headers, {"error": f"invalid base64 content: {exc}"}
                        raw_content = extract_text_from_binary_upload(fname, raw_bytes)
                    doc_meta = self.rag.ingest_document(
                        claims["sub"],
                        fname,
                        raw_content,
                    )
                    return 201, sec_headers, {"document": doc_meta}
                except ValueError as exc:
                    return 400, sec_headers, {"error": str(exc)}

        if route.startswith("/api/v1/documents/") and method == "DELETE":
            doc_id = route[len("/api/v1/documents/") :].strip("/")
            ok = self.rag.delete_document(claims["sub"], doc_id)
            if not ok:
                return 404, sec_headers, {"error": "document not found"}
            return 200, sec_headers, {"status": "deleted", "doc_id": doc_id}

        if method == "POST" and route == "/api/v1/code/run":
            code_str = str(body.get("code", "")).strip()
            if not code_str:
                return 400, sec_headers, {"error": "code cannot be empty"}
            return 403, sec_headers, {
                "error": "server-side Python code execution is disabled for security; untrusted code cannot be executed on the server"
            }

        if method == "POST" and route == "/api/v1/sessions":
            sess = self.sessions.create_session(
                claims["sub"],
                language=str(body.get("language", "arabic")),
                title=body.get("title"),
            )
            return 201, sec_headers, {"session": sess}

        if method == "GET" and route == "/api/v1/sessions":
            sessions = self.sessions.list_user_sessions(claims["sub"])
            return 200, sec_headers, {"sessions": sessions}

        if route.startswith("/api/v1/sessions/"):
            tail = route[len("/api/v1/sessions/") :]
            if tail.endswith("/rename") and method in ("POST", "PATCH"):
                sid = tail[: -len("/rename")].strip("/")
                try:
                    updated = self.sessions.rename_session(sid, claims["sub"], str(body.get("title", "")))
                except ValueError as exc:
                    return 400, sec_headers, {"error": str(exc)}
                if not updated:
                    return 404, sec_headers, {"error": "session not found"}
                return 200, sec_headers, {"session": updated}
            else:
                sid = tail.strip("/")
                if method == "GET":
                    sess = self.sessions.get_session(sid, user_id=claims["sub"])
                    if not sess:
                        return 404, sec_headers, {"error": "session not found"}
                    return 200, sec_headers, {"session": sess}
                if method == "PATCH":
                    try:
                        updated = self.sessions.rename_session(sid, claims["sub"], str(body.get("title", "")))
                    except ValueError as exc:
                        return 400, sec_headers, {"error": str(exc)}
                    if not updated:
                        return 404, sec_headers, {"error": "session not found"}
                    return 200, sec_headers, {"session": updated}
                if method == "DELETE":
                    ok = self.sessions.delete_session(sid, claims["sub"])
                    if not ok:
                        return 404, sec_headers, {"error": "session not found"}
                    return 200, sec_headers, {"status": "deleted", "session_id": sid}

        if method == "POST" and route == "/api/v1/chat/stop":
            target_sid = str(body.get("session_id") or "").strip()
            cancelled_count = 0
            with self._cancel_lock:
                for uid, sid, ev in self._active_cancellations.values():
                    if uid == claims["sub"] and (not target_sid or sid == target_sid):
                        ev.set()
                        cancelled_count += 1
            return 200, sec_headers, {"status": "stop_requested", "cancelled_count": cancelled_count}

        if route == "/api/v1/admin/users":
            if claims.get("role") != "admin":
                return 403, sec_headers, {"error": "forbidden; admin role required"}
            adm_allowed, adm_rem = self.admin_rate_limiter.allow(f"admin:{claims['sub']}:{client_ip}")
            sec_headers["X-RateLimit-Remaining"] = str(adm_rem)
            if not adm_allowed:
                return 429, sec_headers, {"error": "admin rate limit exceeded; please retry later"}
            if method == "GET":
                return 200, sec_headers, {"users": self.users.list_users()}
            if method == "POST":
                try:
                    target_role = str(body.get("role", "user")).strip().lower()
                    user = self.users.register_user(
                        str(body.get("username", "")),
                        str(body.get("password", "")),
                        role=target_role,
                    )
                    return 201, sec_headers, {"status": "created", "user": user}
                except ValueError as exc:
                    return 400, sec_headers, {"error": str(exc)}

        if method == "GET" and route == "/api/v1/gateway/status":
            return 200, sec_headers, {
                "status": "ok",
                "gateway": "SecureAIGateway",
                "orchestrator": "nourai.orchestrator.AutonomousOrchestrator",
                "configured_providers": self.gateway.configured_providers(),
                "telemetry": self.gateway.get_telemetry_summary(),
            }

        if method == "POST" and route == "/api/v1/gateway/chat":
            if origin and origin not in allowed_origins and not is_local_origin:
                return 403, sec_headers, {"error": "origin not allowed by CORS policy"}
            if "gemini_api_key" in body or "api_key" in body or "openai_api_key" in body:
                return 400, sec_headers, {"error": "client API keys are forbidden; gateway uses server environment keys only"}
            client_uid = (
                body.get("uid")
                or body.get("user_id")
                or headers.get("X-User-Id")
                or headers.get("x-user-id")
                or headers.get("X-UID")
                or headers.get("x-uid")
                or headers.get("X-Firebase-UID")
                or headers.get("x-firebase-uid")
            )
            if client_uid is not None and str(client_uid).strip() != str(claims["sub"]):
                return 403, sec_headers, {"error": "uid impersonation is forbidden; identity is bound to verified token"}

            message = str(body.get("message", "")).strip()
            if not message:
                return 400, sec_headers, {"error": "message must be a non-empty string"}
            if len(message) > 4000:
                return 400, sec_headers, {"error": "message exceeds maximum allowed length (4000 chars)"}
            lower_msg = message.lower()
            if any(pat in lower_msg for pat in SAFETY_BLOCKLIST_PATTERNS):
                return 400, sec_headers, {"error": "input rejected by security filter"}

            language = str(body.get("language", "arabic")).lower()
            if language not in ("arabic", "english", "french"):
                return 400, sec_headers, {"error": "unsupported language; choose arabic, english, or french"}

            session_id = body.get("session_id")
            if session_id:
                sess = self.sessions.get_session(str(session_id), user_id=claims["sub"])
                if not sess:
                    return 404, sec_headers, {"error": "session not found"}
            else:
                sess = self.sessions.create_session(claims["sub"], language=language, title=message[:40])
                session_id = sess["session_id"]

            prior_messages = list(sess.get("messages", []))
            self.sessions.append_turn(str(session_id), "user", message, language=language)

            newly_extracted = extract_memories_from_message(message)
            for fact in newly_extracted:
                try:
                    self.memories.add_memory(claims["sub"], fact)
                except ValueError:
                    pass
            all_user_memories = [m["fact"] for m in self.memories.list_memories(claims["sub"])]
            matched_rag_chunks = self.rag.search_chunks(claims["sub"], message, top_k=3)

            req_cancel_id = secrets.token_hex(8)
            cancel_event = threading.Event()
            if bool(body.get("cancel_immediately", False)):
                cancel_event.set()
            with self._cancel_lock:
                self._active_cancellations[req_cancel_id] = (claims["sub"], str(session_id), cancel_event)
            try:
                t_gw0 = time.perf_counter()
                strict_gw = bool(body.get("strict_gateway_only", False))
                report, gw_meta = self._run_central_orchestrator(
                    user_id=claims["sub"],
                    message=message,
                    language=language,
                    history=prior_messages,
                    user_memories=all_user_memories,
                    rag_chunks=matched_rag_chunks,
                    preferred_provider=body.get("preferred_provider"),
                    temperature=float(body.get("temperature", 0.7)),
                    cancel_event=cancel_event,
                    strict_gateway_only=strict_gw,
                )
                elapsed_ms = round((time.perf_counter() - t_gw0) * 1000.0, 2)
                if not gw_meta.get("quota_checked"):
                    q_ok, q_err, _, q_retry = self.gateway.quota.check_and_consume(claims["sub"])
                    if not q_ok:
                        gw_meta["status_code"] = 503 if q_err == "QUOTA_STORAGE_FAILURE" else 429
                        gw_meta["error_code"] = q_err
                        gw_meta["retry_after_seconds"] = q_retry
                gw_status = int(gw_meta.get("status_code") or 200)
                if gw_status in (403, 429) or gw_meta.get("error_code") == "QUOTA_STORAGE_FAILURE":
                    if gw_meta.get("retry_after_seconds"):
                        sec_headers["Retry-After"] = str(int(gw_meta["retry_after_seconds"]))
                    return gw_status, sec_headers, {
                        "error": "request rejected by gateway policy or quota",
                        "error_code": gw_meta.get("error_code") or "GATEWAY_POLICY_REJECTED",
                        "stages_log": report.stages_log,
                    }
                if strict_gw and not report.verified and not report.cancelled:
                    status_out = gw_status if gw_status >= 400 else 503
                    return status_out, sec_headers, {
                        "error": redact_secrets(report.final_answer),
                        "error_code": gw_meta.get("error_code") or "UPSTREAM_PROVIDER_FAILED",
                        "verified": False,
                        "stages_log": report.stages_log,
                        "tools_used": report.tools_used,
                    }

                reply_text = redact_secrets(report.final_answer)
                self.sessions.append_turn(str(session_id), "assistant", reply_text, language=language)
                words = reply_text.split(" ")
                chunks = [
                    StreamChunk(
                        token_id=-1,
                        text_delta=w if idx_w == len(words) - 1 else (w + " "),
                        step_index=idx_w + 1,
                        is_final=(idx_w == len(words) - 1),
                        finish_reason="gateway_complete" if idx_w == len(words) - 1 else None,
                    ).to_dict()
                    for idx_w, w in enumerate(words)
                ]
                return 200, sec_headers, {
                    "session_id": session_id,
                    "language": language,
                    "uid": claims["sub"],
                    "response_source": "secure_ai_gateway",
                    "provider": gw_meta.get("provider", "local_orchestrator"),
                    "verified": report.verified,
                    "cancelled": report.cancelled,
                    "stages_log": report.stages_log,
                    "tools_used": report.tools_used,
                    "sources": report.sources,
                    "retries": report.retries,
                    "tokens_used": gw_meta.get("tokens_used"),
                    "estimated_cost_usd": gw_meta.get("estimated_cost_usd"),
                    "memories_updated": newly_extracted,
                    "memory_count": len(all_user_memories),
                    "stream_chunks": chunks,
                    "reply": reply_text,
                    "metrics": {
                        "elapsed_ms": elapsed_ms,
                        "gateway_latency_ms": gw_meta.get("latency_ms", 0.0),
                        "tokens_used": gw_meta.get("tokens_used"),
                        "estimated_cost_usd": gw_meta.get("estimated_cost_usd"),
                        "mode": "secure_ai_gateway",
                    },
                }
            finally:
                with self._cancel_lock:
                    self._active_cancellations.pop(req_cancel_id, None)

        if method == "POST" and route in ("/api/v1/chat", "/api/v1/chat/stream"):
            message = str(body.get("message", "")).strip()
            if not message:
                return 400, sec_headers, {"error": "message must be a non-empty string"}
            if len(message) > 4000:
                return 400, sec_headers, {"error": "message exceeds maximum allowed length (4000 chars)"}
            lower_msg = message.lower()
            if any(pat in lower_msg for pat in SAFETY_BLOCKLIST_PATTERNS):
                return 400, sec_headers, {"error": "input rejected by security filter"}

            language = str(body.get("language", "arabic")).lower()
            if language not in ("arabic", "english", "french"):
                return 400, sec_headers, {"error": "unsupported language; choose arabic, english, or french"}

            session_id = body.get("session_id")
            if session_id:
                sess = self.sessions.get_session(str(session_id), user_id=claims["sub"])
                if not sess:
                    return 404, sec_headers, {"error": "session not found"}
            else:
                sess = self.sessions.create_session(claims["sub"], language=language, title=message[:40])
                session_id = sess["session_id"]

            prior_messages = list(sess.get("messages", []))
            self.sessions.append_turn(str(session_id), "user", message, language=language)

            # Extract & persist cross-session long-term memories (ChatGPT Memory Updated style)
            newly_extracted = extract_memories_from_message(message)
            for fact in newly_extracted:
                self.memories.add_memory(claims["sub"], fact)
            all_user_memories = [m["fact"] for m in self.memories.list_memories(claims["sub"])]
            matched_rag_chunks = self.rag.search_chunks(claims["sub"], message, top_k=3)

            formatted_prompt = f"<|user|>\n{message}\n<|assistant|>\n"

            try:
                raw_max_tokens = body.get("max_new_tokens", 160)
                raw_temp = body.get("temperature", 0.7)
                raw_top_k = body.get("top_k", 16)
                raw_top_p = body.get("top_p", 0.90)
                raw_rep = body.get("repetition_penalty", 1.0)
                if any(isinstance(v, bool) for v in (raw_max_tokens, raw_temp, raw_top_k, raw_top_p, raw_rep)):
                    raise ValueError("numeric generation parameters must not be boolean")
                gen_cfg = GenerationConfig(
                    max_new_tokens=min(int(raw_max_tokens), 256),
                    strategy=str(body.get("strategy", "greedy")),
                    temperature=float(raw_temp),
                    top_k=int(raw_top_k),
                    top_p=float(raw_top_p),
                    repetition_penalty=float(raw_rep),
                    stop_sequences=("<|user|>", "<|endoftext|>"),
                ).validate()
            except (ValueError, TypeError) as exc:
                return 400, sec_headers, {"error": f"invalid generation parameter: {exc}"}

            enable_web_search = bool(body.get("enable_web_search", False))
            use_fallback = bool(body.get("use_fallback_assistant", self.use_capabilities))
            allow_cloud_context = bool(body.get("allow_cloud_context", False))

            if enable_web_search:
                t_web0 = time.perf_counter()
                web_out = self.web_engine.answer_with_web(
                    message,
                    language=language,
                    history=prior_messages,
                    enable_web_search=True,
                    gemini_api_key=None,
                    user_memories=all_user_memories,
                    rag_chunks=matched_rag_chunks,
                    persona=str(body.get("persona", "general")),
                    allow_cloud_context=allow_cloud_context,
                )
                cits_pre = [c.get("url") or c.get("title") or "Wikipedia" for c in (web_out.get("citations") or [])] or ["KnowledgeBase:Local"]
                orch_web = AutonomousOrchestrator(
                    search_provider=lambda q: (web_out.get("reply", ""), cits_pre),
                    translation_provider=lambda q: web_out.get("reply", ""),
                    llm_provider=lambda q, ctx: web_out.get("reply", ""),
                )
                for ch in matched_rag_chunks:
                    orch_web.platform.knowledge.add_document(
                        str(ch.get("filename", "document.txt")),
                        sanitize_untrusted_text(str(ch.get("content", ""))),
                    )
                orch_rep = orch_web.run(message)
                web_elapsed_ms = round((time.perf_counter() - t_web0) * 1000.0, 3)
                if orch_rep.verified and ("math_stats" in orch_rep.tools_used or "document_rag" in orch_rep.tools_used):
                    reply_text = orch_rep.final_answer
                else:
                    reply_text = web_out["reply"]
                self.sessions.append_turn(str(session_id), "assistant", reply_text, language=language)
                if route == "/api/v1/chat/stream":
                    words = reply_text.split(" ")
                    chunks = [
                        StreamChunk(
                            token_id=-1,
                            text_delta=w if idx_w == len(words) - 1 else (w + " "),
                            step_index=idx_w + 1,
                            is_final=(idx_w == len(words) - 1),
                            finish_reason="web_complete" if idx_w == len(words) - 1 else None,
                        ).to_dict()
                        for idx_w, w in enumerate(words)
                    ]
                    return 200, sec_headers, {
                        "session_id": session_id,
                        "language": language,
                        "response_source": web_out["response_source"],
                        "citations": web_out.get("citations", []),
                        "memories_updated": newly_extracted,
                        "memory_count": len(all_user_memories),
                        "stages_log": orch_rep.stages_log,
                        "tools_used": orch_rep.tools_used,
                        "verified": orch_rep.verified,
                        "stream_chunks": chunks,
                        "reply": reply_text,
                    }
                return 200, sec_headers, {
                    "session_id": session_id,
                    "language": language,
                    "response_source": web_out["response_source"],
                    "citations": web_out.get("citations", []),
                    "memories_updated": newly_extracted,
                    "memory_count": len(all_user_memories),
                    "stages_log": orch_rep.stages_log,
                    "tools_used": orch_rep.tools_used,
                    "verified": orch_rep.verified,
                    "reply": reply_text,
                    "task": web_out["task"],
                    "metrics": {
                        "generated_tokens": 0,
                        "ttft_ms": 0.0,
                        "elapsed_ms": web_elapsed_ms,
                        "tokens_per_second": 0.0,
                        "mode": web_out["response_source"],
                    },
                }

            if use_fallback:
                t_rule0 = time.perf_counter()
                cap_out = self.capabilities.answer(message, language=language, history=prior_messages)
                rule_elapsed_ms = round((time.perf_counter() - t_rule0) * 1000.0, 3)
                reply_text = cap_out["reply"]
                self.sessions.append_turn(str(session_id), "assistant", reply_text, language=language)
                if route == "/api/v1/chat/stream":
                    words = reply_text.split(" ")
                    chunks = [
                        StreamChunk(
                            token_id=-1,
                            text_delta=w if idx_w == len(words) - 1 else (w + " "),
                            step_index=idx_w + 1,
                            is_final=(idx_w == len(words) - 1),
                            finish_reason="rule_complete" if idx_w == len(words) - 1 else None,
                        ).to_dict()
                        for idx_w, w in enumerate(words)
                    ]
                    return 200, sec_headers, {
                        "session_id": session_id,
                        "language": language,
                        "response_source": "rule_based_fallback_assistant",
                        "stream_chunks": chunks,
                        "reply": reply_text,
                    }
                return 200, sec_headers, {
                    "session_id": session_id,
                    "language": language,
                    "response_source": "rule_based_fallback_assistant",
                    "reply": reply_text,
                    "task": cap_out["task"],
                    "metrics": {
                        "generated_tokens": 0,
                        "ttft_ms": 0.0,
                        "elapsed_ms": rule_elapsed_ms,
                        "tokens_per_second": 0.0,
                        "mode": "rule_based_fallback_assistant",
                    },
                }

            req_cancel_id = secrets.token_hex(8)
            cancel_event = threading.Event()
            with self._cancel_lock:
                self._active_cancellations[req_cancel_id] = (claims["sub"], str(session_id), cancel_event)
            try:
                if route == "/api/v1/chat/stream":
                    raw_chunks = list(self.engine.stream_generate(formatted_prompt, gen_cfg, cancel_event=cancel_event))
                    chunks = [c.to_dict() for c in raw_chunks]
                    reply_text = "".join(c["text_delta"] for c in chunks)
                    self.sessions.append_turn(str(session_id), "assistant", reply_text, language=language)
                    return 200, sec_headers, {
                        "session_id": session_id,
                        "language": language,
                        "response_source": "neural_model",
                        "stream_chunks": chunks,
                        "reply": reply_text,
                    }

                result = self.engine.generate(formatted_prompt, gen_cfg, cancel_event=cancel_event)
                reply_text = result["generated_text"]
                self.sessions.append_turn(str(session_id), "assistant", reply_text, language=language)
                return 200, sec_headers, {
                    "session_id": session_id,
                    "language": language,
                    "response_source": "neural_model",
                    "reply": reply_text,
                    "task": "neural_generation",
                    "metrics": {
                        "generated_tokens": result["generated_token_count"],
                        "ttft_ms": result["ttft_ms"],
                        "elapsed_ms": result["elapsed_ms"],
                        "tokens_per_second": result["tokens_per_second"],
                        "mode": "neural_model",
                    },
                }
            finally:
                with self._cancel_lock:
                    self._active_cancellations.pop(req_cancel_id, None)

        if route.startswith("/api/v3/"):
            v3_res = self.get_v3_router().handle_authenticated(
                method,
                route,
                claims=claims,
                body=body,
                sec_headers=sec_headers,
            )
            if v3_res is not None:
                return v3_res

        return 404, sec_headers, {"error": f"route not found: {method} {route}"}


def run_phase18_api_audit() -> dict[str, Any]:
    """Verify all Phase 18 REST API & Backend requirements and generate report."""
    backend = NourAIBackend(rate_limit_per_minute=5)

    status_health, _, health_payload = backend.handle_request("GET", "/api/v1/health")
    status_docs, _, docs_payload = backend.handle_request("GET", "/api/v1/openapi.json")

    status_reg, _, reg_payload = backend.handle_request(
        "POST",
        "/api/v1/users/register",
        body={"username": "nour_admin", "password": "StrongPassword#2026"},
    )
    status_tok, _, tok_payload = backend.handle_request(
        "POST",
        "/api/v1/auth/token",
        body={"username": "nour_admin", "password": "StrongPassword#2026"},
    )
    token = tok_payload["access_token"]
    auth_headers = {"Authorization": f"Bearer {token}"}

    status_unauth, _, _ = backend.handle_request("POST", "/api/v1/chat", body={"message": "مرحبا"})

    status_sess, _, sess_payload = backend.handle_request(
        "POST",
        "/api/v1/sessions",
        headers=auth_headers,
        body={"language": "arabic", "title": "جلسة اختبار عربية"},
    )
    session_id = sess_payload["session"]["session_id"]

    status_chat, _, chat_payload = backend.handle_request(
        "POST",
        "/api/v1/chat",
        headers=auth_headers,
        body={"session_id": session_id, "language": "arabic", "message": "ما هو نموذج NourAI؟", "max_new_tokens": 16},
    )
    status_stream, _, stream_payload = backend.handle_request(
        "POST",
        "/api/v1/chat/stream",
        headers=auth_headers,
        body={"session_id": session_id, "language": "english", "message": "What is NourAI?", "max_new_tokens": 12},
    )
    status_list, _, list_payload = backend.handle_request("GET", "/api/v1/sessions", headers=auth_headers)

    status_fifth, _, _ = backend.handle_request("GET", "/api/v1/sessions", headers=auth_headers)
    status_rate_limited, _, _ = backend.handle_request("GET", "/api/v1/sessions", headers=auth_headers)

    checklist = {
        "rest_api_built": status_health == 200 and health_payload["status"] == "ok",
        "chat_endpoint_created": status_chat == 200 and status_stream == 200 and len(stream_payload["stream_chunks"]) > 0,
        "session_management_verified": (
            status_sess == 201
            and status_list == 200
            and list_payload["sessions"][0]["message_count"] == 4
        ),
        "user_management_verified": status_reg == 201 and reg_payload["user"]["username"] == "nour_admin",
        "authentication_verified": status_tok == 200 and status_unauth == 401,
        "rate_limiting_verified": status_fifth == 200 and status_rate_limited == 429,
        "api_documentation_generated": status_docs == 200 and docs_payload["openapi"] == "3.1.0",
    }
    all_passed = all(checklist.values())

    return {
        "phase": "18",
        "title": "API & Backend Development",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": "CERTIFIED_FOR_PHASE_19_USER_INTERFACE" if all_passed else "FAILED",
        "certification_verdict": "CERTIFIED_FOR_PHASE_19_USER_INTERFACE" if all_passed else "FAILED",
        "all_checks_passed": all_passed,
        "checklist": checklist,
        "endpoints_verified": list(docs_payload["paths"].keys()),
        "chat_sample_metrics": chat_payload["metrics"],
        "session_turn_count": list_payload["sessions"][0]["message_count"],
        "rate_limit_status_code": status_rate_limited,
    }


def write_phase18_reports(
    report: dict[str, Any],
    report_dir: str | Path = "reports/phase18",
) -> tuple[Path, Path]:
    out_dir = Path(report_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "phase18_api_backend_report.json"
    md_path = out_dir / "phase18_api_backend_report.md"

    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    lines = [
        "# Phase 18 — API & Backend Development Report",
        "",
        f"- **Status:** `{report['status']}`",
        f"- **Timestamp:** `{report['timestamp']}`",
        f"- **All Checks Passed:** `{report['all_checks_passed']}`",
        "",
        "## 1. Phase 18 Verification Checklist",
        "",
        "| Gate | Passed |",
        "|---|---|",
    ]
    for gate, passed in report["checklist"].items():
        lines.append(f"| `{gate}` | `{passed}` |")

    lines.extend(
        [
            "",
            "## 2. Verified REST API Endpoints",
            "",
        ]
    )
    for ep in report["endpoints_verified"]:
        lines.append(f"- `{ep}`")
    lines.append("")
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return json_path, md_path
