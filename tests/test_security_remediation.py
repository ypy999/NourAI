from __future__ import annotations

from pathlib import Path
from contextlib import closing
import base64
import sqlite3
import smtplib
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from api.backend import AuthManager, NourAIBackend
from nourai.memory_and_rag import extract_text_from_binary_upload
from nourai.document_worker import extract_text_in_worker


def test_weak_or_missing_auth_secret_is_rejected() -> None:
    with pytest.raises(ValueError):
        AuthManager(secret_key="short")
    with pytest.raises(ValueError):
        AuthManager()
    with pytest.raises(ValueError, match="lifetimes"):
        AuthManager(secret_key="x" * 32, ttl_seconds=-1)


def test_production_backend_fails_fast_without_signing_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("NOURAI_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        NourAIBackend(engine=object())  # type: ignore[arg-type]
    monkeypatch.setenv("NOURAI_SECRET_KEY", "replace-with-at-least-32-random-bytes")
    with pytest.raises(RuntimeError, match="non-default"):
        NourAIBackend(engine=object())  # type: ignore[arg-type]


def test_registration_cannot_assign_admin_and_logout_revokes_token(tmp_path: Path) -> None:
    backend = NourAIBackend(db_path=tmp_path / "auth.db", use_capabilities=True, secret_key="k" * 64)
    status, _, _ = backend.handle_request(
        "POST", "/api/v1/users/register", body={"username": "regular_user", "password": "LongTestPass#1", "role": "admin"}
    )
    assert status == 403
    status, _, registered = backend.handle_request(
        "POST", "/api/v1/users/register", body={"username": "regular_user", "password": "LongTestPass#1"}
    )
    assert status == 201 and registered["user"]["role"] == "user"
    status, _, token_payload = backend.handle_request(
        "POST", "/api/v1/auth/token", body={"username": "regular_user", "password": "LongTestPass#1"}
    )
    assert status == 200
    headers = {"Authorization": "Bearer " + token_payload["access_token"]}
    assert backend.handle_request("POST", "/api/v1/auth/logout", headers=headers)[0] == 200
    assert backend.handle_request("GET", "/api/v1/sessions", headers=headers)[0] == 401


def test_cookie_authenticated_mutations_require_trusted_origin(tmp_path: Path) -> None:
    backend = NourAIBackend(db_path=tmp_path / "csrf.db", use_capabilities=True, secret_key="c" * 64)
    trusted_origin = "https://ypyai-95ca7.web.app"
    status, _, guest = backend.handle_request("POST", "/api/v1/auth/guest", headers={"Origin": trusted_origin})
    assert status == 200
    cookie = "nourai_token=" + guest["access_token"]
    assert backend.handle_request("POST", "/api/v1/sessions", headers={"Cookie": cookie}, body={})[0] == 403
    assert backend.handle_request(
        "POST", "/api/v1/sessions", headers={"Cookie": cookie, "Origin": trusted_origin}, body={}
    )[0] == 403
    assert backend.handle_request(
        "POST", "/api/v1/sessions",
        headers={"Cookie": cookie, "Origin": trusted_origin, "Referer": "https://attacker.example/action"}, body={}
    )[0] == 403
    status, _, created = backend.handle_request(
        "POST", "/api/v1/sessions",
        headers={"Cookie": cookie, "Origin": trusted_origin, "X-CSRF-Token": guest["csrf_token"]}, body={}
    )
    assert status == 201 and created["session"]["session_id"]


def test_cookie_only_login_omits_bearer_and_uses_production_cookie_flags(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENDER", "true")
    backend = NourAIBackend(db_path=tmp_path / "cookie-only.db", use_capabilities=True, secret_key="xQ8!rW4#nM2@vL6$kP9^sT3&bY5zA7cD9")
    backend.handle_request("POST", "/api/v1/users/register", body={"username": "cookie_user", "password": "LongTestPass#1"})
    status, headers, payload = backend.handle_request(
        "POST", "/api/v1/auth/token",
        headers={"Origin": "https://ypyai-95ca7.web.app", "X-NourAI-Auth-Mode": "cookie"},
        body={"username": "cookie_user", "password": "LongTestPass#1"},
    )
    assert status == 200 and "access_token" not in payload
    assert payload["csrf_token"] and payload["token_type"] == "Cookie"
    cookie = headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=None" in cookie
    assert "Max-Age=2592000" in cookie
    monkeypatch.delenv("RENDER")


def test_session_revocation_survives_restart_and_shared_instances(tmp_path: Path) -> None:
    db_file = tmp_path / "shared-auth.db"
    secret = "s" * 64
    backend1 = NourAIBackend(db_path=db_file, use_capabilities=True, secret_key=secret)
    _, _, registered = backend1.handle_request(
        "POST", "/api/v1/users/register", body={"username": "persisted_user", "password": "LongTestPass#1"}
    )
    _, _, login = backend1.handle_request(
        "POST", "/api/v1/auth/token", body={"username": "persisted_user", "password": "LongTestPass#1"}
    )
    token = login["access_token"]
    headers = {"Authorization": "Bearer " + token}

    backend2 = NourAIBackend(engine=backend1.engine, db_path=db_file, use_capabilities=True, secret_key=secret)
    assert backend2.handle_request("GET", "/api/v1/sessions", headers=headers)[0] == 200
    assert backend2.handle_request("POST", "/api/v1/auth/logout", headers=headers)[0] == 200
    assert backend1.handle_request("GET", "/api/v1/sessions", headers=headers)[0] == 401

    backend3 = NourAIBackend(engine=backend1.engine, db_path=db_file, use_capabilities=True, secret_key=secret)
    assert backend3.handle_request("GET", "/api/v1/sessions", headers=headers)[0] == 401
    with closing(sqlite3.connect(str(db_file))) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_expired_session_rows_are_pruned(tmp_path: Path) -> None:
    auth = AuthManager(secret_key="e" * 64, ttl_seconds=1, refresh_ttl_seconds=1, db_path=tmp_path / "expiry.db")
    token = auth.issue_token({"user_id": "u-expiry", "username": "expiry-user"})
    time.sleep(1.1)
    assert auth.verify_token(token) is None
    with closing(sqlite3.connect(str(auth.db_path))) as conn, conn:
        assert conn.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0] == 0


def test_expired_access_cookie_can_refresh_once_with_csrf(tmp_path: Path) -> None:
    db_file = tmp_path / "refresh.db"
    backend = NourAIBackend(db_path=db_file, use_capabilities=True, secret_key="r" * 64)
    backend.auth.ttl_seconds = 1
    backend.auth.refresh_ttl_seconds = 10
    backend.handle_request("POST", "/api/v1/users/register", body={"username": "refresh_user", "password": "LongTestPass#1"})
    status, login_headers, login = backend.handle_request(
        "POST", "/api/v1/auth/token",
        headers={"Origin": "https://ypyai-95ca7.web.app", "X-NourAI-Auth-Mode": "cookie"},
        body={"username": "refresh_user", "password": "LongTestPass#1"},
    )
    assert status == 200 and "access_token" not in login
    old_cookie = login_headers["Set-Cookie"].split(";", 1)[0]
    time.sleep(1.1)
    assert backend.handle_request("GET", "/api/v1/sessions", headers={"Cookie": old_cookie})[0] == 401
    csrf_status, _, csrf_data = backend.handle_request("GET", "/api/v1/auth/csrf", headers={"Cookie": old_cookie})
    assert csrf_status == 200 and csrf_data["csrf_token"] == login["csrf_token"]
    refresh_status, refresh_headers, refreshed = backend.handle_request(
        "POST", "/api/v1/auth/refresh",
        headers={
            "Cookie": old_cookie,
            "Origin": "https://ypyai-95ca7.web.app",
            "X-CSRF-Token": login["csrf_token"],
            "X-NourAI-Auth-Mode": "cookie",
        },
    )
    assert refresh_status == 200 and "access_token" not in refreshed
    new_cookie = refresh_headers["Set-Cookie"].split(";", 1)[0]
    assert backend.handle_request("GET", "/api/v1/sessions", headers={"Cookie": new_cookie})[0] == 200
    assert backend.handle_request(
        "POST", "/api/v1/auth/refresh",
        headers={"Cookie": old_cookie, "Origin": "https://ypyai-95ca7.web.app", "X-CSRF-Token": login["csrf_token"]},
    )[0] == 401


def test_password_change_revokes_all_persisted_sessions(tmp_path: Path) -> None:
    db_file = tmp_path / "password-change.db"
    backend = NourAIBackend(db_path=db_file, use_capabilities=True, secret_key="p" * 64)
    backend.handle_request("POST", "/api/v1/users/register", body={"username": "change_user", "password": "LongTestPass#1"})
    _, _, login = backend.handle_request("POST", "/api/v1/auth/token", body={"username": "change_user", "password": "LongTestPass#1"})
    old_headers = {"Authorization": "Bearer " + login["access_token"]}
    status, _, response = backend.handle_request(
        "POST", "/api/v1/auth/password/change", headers=old_headers,
        body={"current_password": "LongTestPass#1", "new_password": "AnotherPass#2"},
    )
    assert status == 200 and response["reauthentication_required"]
    restarted = NourAIBackend(engine=backend.engine, db_path=db_file, use_capabilities=True, secret_key="p" * 64)
    assert restarted.handle_request("GET", "/api/v1/sessions", headers=old_headers)[0] == 401
    assert restarted.handle_request(
        "POST", "/api/v1/auth/token", body={"username": "change_user", "password": "AnotherPass#2"}
    )[0] == 200


def test_smtp_failure_is_generic_and_reset_token_is_one_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in {
        "NOURAI_SMTP_HOST": "smtp.invalid",
        "NOURAI_SMTP_PORT": "587",
        "NOURAI_SMTP_USER": "nourai-test",
        "NOURAI_SMTP_PASSWORD": "never-a-real-secret",
        "NOURAI_EMAIL_FROM": "noreply@example.invalid",
        "NOURAI_EMAIL_DELIVERY_VERIFIED": "true",
    }.items():
        monkeypatch.setenv(key, value)
    backend = NourAIBackend(db_path=tmp_path / "smtp.db", use_capabilities=True, secret_key="m" * 64)
    backend.handle_request("POST", "/api/v1/users/register", body={"username": "smtp_user", "password": "LongTestPass#1"})
    status, _, login = backend.handle_request("POST", "/api/v1/auth/token", body={"username": "smtp_user", "password": "LongTestPass#1"})
    old_headers = {"Authorization": "Bearer " + login["access_token"]}
    user_id = login["user"]["user_id"]
    with closing(backend.v4._connect()) as conn, conn:
        backend.v4._ensure_profile_row(conn, user_id)
        conn.execute(
            "UPDATE v4_user_profiles SET email = ?, email_verified = 1 WHERE user_id = ?",
            ("verified@example.invalid", user_id),
        )

    test_deliveries: list[tuple[str, str, str]] = []
    backend.v4._smtp_send = lambda to, subject, body: test_deliveries.append((to, subject, body))
    delivery_status, _, delivery = backend.handle_request(
        "POST", "/api/v4/auth/email/test-delivery", headers=old_headers
    )
    assert delivery_status == 200 and delivery["status"] == "test_email_sent"
    assert test_deliveries[0][0] == "verified@example.invalid"

    def fail_send(*args: str) -> None:
        raise smtplib.SMTPServerDisconnected("secret SMTP password leaked")

    backend.v4._email_sender = fail_send
    verification_status, _, _ = backend.handle_request(
        "POST", "/api/v4/auth/email/request-verification",
        headers=old_headers, body={"email": "new-verified@example.invalid"},
    )
    assert verification_status == 503
    with closing(backend.v4._connect()) as conn:
        assert conn.execute(
            "SELECT email, email_verified FROM v4_user_profiles WHERE user_id = ?", (user_id,)
        ).fetchone() == ("verified@example.invalid", 1)
    status, _, generic = backend.handle_request(
        "POST", "/api/v4/auth/password/request-reset", body={"username": "smtp_user"}
    )
    assert status == 200 and generic["status"] == "if_account_exists_reset_issued"
    assert "secret SMTP password" not in str(generic)
    with closing(backend.v4._connect()) as conn:
        assert conn.execute("SELECT reset_token_hash FROM v4_user_profiles WHERE user_id = ?", (user_id,)).fetchone()[0] == ""

    sent: list[tuple[str, str, str]] = []
    backend.v4._email_sender = lambda to, subject, body: sent.append((to, subject, body))
    status, _, generic = backend.handle_request(
        "POST", "/api/v4/auth/password/request-reset", body={"username": "smtp_user"}
    )
    assert status == 200 and generic["status"] == "if_account_exists_reset_issued"
    reset_token = sent[-1][2].split("code is ", 1)[1].split(". It expires", 1)[0]
    with closing(backend.v4._connect()) as conn:
        stored_hash = conn.execute("SELECT reset_token_hash FROM v4_user_profiles WHERE user_id = ?", (user_id,)).fetchone()[0]
    assert stored_hash and reset_token not in stored_hash
    assert reset_token not in str(backend.v4.list_security_events())
    backend2 = NourAIBackend(engine=backend.engine, db_path=backend.db_path, use_capabilities=True, secret_key="m" * 64)
    def confirm_reset(instance: NourAIBackend):
        return instance.handle_request(
            "POST", "/api/v4/auth/password/confirm-reset",
            body={"username": "smtp_user", "reset_token": reset_token, "new_password": "ResetPass#3"},
        )[0]
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(confirm_reset, (backend, backend2)))
    assert sorted(statuses) == [200, 400]
    assert backend.handle_request("GET", "/api/v1/sessions", headers=old_headers)[0] == 401
    assert backend.handle_request(
        "POST", "/api/v4/auth/password/confirm-reset",
        body={"username": "smtp_user", "reset_token": reset_token, "new_password": "ResetPass#4"},
    )[0] == 400


def test_smtp_connection_check_uses_starttls_without_logging_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    from api.v4_platform import V4PlatformService

    for key, value in {
        "NOURAI_SMTP_HOST": "smtp.example.invalid",
        "NOURAI_SMTP_PORT": "587",
        "NOURAI_SMTP_USER": "smtp-user",
        "NOURAI_SMTP_PASSWORD": "smtp-password-value",
        "NOURAI_EMAIL_FROM": "noreply@example.invalid",
    }.items():
        monkeypatch.setenv(key, value)
    events: list[str] = []

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: int):
            assert host == "smtp.example.invalid" and port == 587 and timeout == 10
            events.append("connected")

        def __enter__(self): return self
        def __exit__(self, *args): return None
        def ehlo(self): events.append("ehlo")
        def starttls(self): events.append("starttls")
        def login(self, username: str, password: str):
            assert username == "smtp-user" and password == "smtp-password-value"
            events.append("authenticated")

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    V4PlatformService.check_smtp_connection()
    assert events == ["connected", "ehlo", "starttls", "ehlo", "authenticated"]


def test_invalid_document_worker_does_not_block_api(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not a PDF"):
        extract_text_in_worker("broken.pdf", b"not pdf", memory_limit_mb=512)
    with pytest.raises(ValueError, match="failed to parse"):
        extract_text_in_worker("broken.docx", b"not a zip", memory_limit_mb=512)
    backend = NourAIBackend(db_path=tmp_path / "worker-api.db", use_capabilities=True, secret_key="w" * 64)
    backend.handle_request("POST", "/api/v1/users/register", body={"username": "worker_user", "password": "LongTestPass#1"})
    _, _, login = backend.handle_request("POST", "/api/v1/auth/token", body={"username": "worker_user", "password": "LongTestPass#1"})
    status, _, _ = backend.handle_request(
        "POST", "/api/v1/documents", headers={"Authorization": "Bearer " + login["access_token"]},
        body={"filename": "broken.pdf", "content_base64": base64.b64encode(b"not pdf").decode("ascii")},
    )
    assert status == 400
    assert backend.handle_request("GET", "/api/v1/health")[0] == 200


def test_upload_rejects_fake_pdf_and_unknown_type() -> None:
    with pytest.raises(ValueError, match="not a PDF"):
        extract_text_from_binary_upload("report.pdf", b"this is not a pdf")
    with pytest.raises(ValueError, match="unsupported"):
        extract_text_from_binary_upload("payload.exe", b"MZ\x00\x01")


def test_markdown_renderer_escapes_untrusted_cells_and_csp_is_report_only_first() -> None:
    root = Path(__file__).resolve().parents[1]
    index = (root / "ui" / "index.html").read_text(encoding="utf-8")
    firebase = (root / "firebase.json").read_text(encoding="utf-8")
    table = index[index.index("function renderMarkdownTable"):index.index("function formatInlineMarkdown")]
    assert "escapeHtml" in table
    assert 'data-ui-action="preview"' in index
    assert "data-ui-action=\"runpy\"" in index
    assert 'localStorage.setItem("nourai_token"' not in index
    assert "Content-Security-Policy-Report-Only" in firebase
    assert "object-src 'none'" in firebase and "base-uri 'self'" in firebase


def test_csp_report_collector_discards_sensitive_paths_and_values(tmp_path: Path) -> None:
    backend = NourAIBackend(db_path=tmp_path / "csp.db", use_capabilities=True, secret_key="c" * 64)
    status, _, _ = backend.handle_request(
        "POST", "/api/security/csp-report", client_ip="192.0.2.44",
        body={"csp-report": {
            "effective-directive": "script-src-elem",
            "blocked-uri": "https://cdn.example.test/bundle.js?token=secret-token",
            "document-uri": "https://ypyai-95ca7.web.app/private?email=user@example.test",
            "script-sample": "secret inline code",
        }},
    )
    assert status == 204
    events = str(backend.v4.list_security_events())
    assert "https://cdn.example.test" in events and "https://ypyai-95ca7.web.app" in events
    assert all(value not in events for value in ("secret-token", "user@example.test", "private", "secret inline code"))
