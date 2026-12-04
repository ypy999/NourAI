"""Comprehensive test suite for JABRIX AI V4 Master Implementation (Phases 1-9 & Security)."""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import time

import pytest

from api.backend import NourAIBackend


def _make_backend(tmp_path: Path) -> NourAIBackend:
    db_file = tmp_path / "jabrix_v4_test.db"
    return NourAIBackend(db_path=str(db_file), use_capabilities=True)


def _register_and_token(backend: NourAIBackend, username: str, password: str = "StrongPass#2026") -> tuple[str, str]:
    status, _, reg_body = backend.handle_request(
        "POST",
        "/api/v1/users/register",
        body={"username": username, "password": password},
    )
    assert status == 201, f"register failed: {status} {reg_body}"
    st_tok, _, tok_body = backend.handle_request(
        "POST",
        "/api/v1/auth/token",
        body={"username": username, "password": password},
    )
    assert st_tok == 200, f"token failed: {st_tok} {tok_body}"
    return tok_body["access_token"], reg_body["user"]["user_id"]


def _admin_token(backend: NourAIBackend) -> tuple[str, str]:
    # Register an admin via internal UserManager so we can test strict server-side RBAC
    user = backend.users.register_user("v4admin_user", "AdminStrong#2026", role="admin")
    status, _, body = backend.handle_request(
        "POST",
        "/api/v1/auth/token",
        body={"username": "v4admin_user", "password": "AdminStrong#2026"},
    )
    assert status == 200
    return body["access_token"], user["user_id"]


# ---------------------------------------------------------------------------
# PHASE 1: DESIGN SYSTEM, GEOMETRIC LOGO & CSP COMPLIANCE
# ---------------------------------------------------------------------------

def test_phase1_ui_assets_and_zero_inline_styles() -> None:
    root = Path(__file__).resolve().parent.parent / "ui"
    tokens = (root / "jabrix-tokens.css").read_text(encoding="utf-8")
    assert "#080D19" in tokens or "#080d19" in tokens.lower()
    assert "#2563EB" in tokens or "#2563eb" in tokens.lower()
    assert "#38BDF8" in tokens or "#38bdf8" in tokens.lower()

    icon_svg = (root / "icon.svg").read_text(encoding="utf-8")
    logo_svg = (root / "logo.svg").read_text(encoding="utf-8")
    assert "<svg" in icon_svg and "<svg" in logo_svg

    index_html = (root / "index.html").read_text(encoding="utf-8")
    cc_html = (root / "control_center.html").read_text(encoding="utf-8")
    assert 'style="' not in index_html
    assert "cssText" not in index_html
    assert 'style="' not in cc_html
    assert "cssText" not in cc_html
    assert "agent-stage-bar" in index_html
    assert 'id="v4-workspace-modal"' in index_html
    assert 'sandbox="allow-scripts"' in index_html
    assert 'id="adminOverviewBox"' in cc_html


# ---------------------------------------------------------------------------
# PHASE 2: AUTHENTICATION, EMAIL VERIFICATION & PASSWORD RECOVERY
# ---------------------------------------------------------------------------

def test_phase2_auth_providers_and_non_enumerating_reset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in {
        "NOURAI_SMTP_HOST": "smtp.test.invalid", "NOURAI_SMTP_PORT": "587",
        "NOURAI_SMTP_USER": "test-user", "NOURAI_SMTP_PASSWORD": "test-password",
        "NOURAI_EMAIL_FROM": "noreply@example.invalid", "NOURAI_EMAIL_DELIVERY_VERIFIED": "true",
    }.items():
        monkeypatch.setenv(key, value)
    backend = _make_backend(tmp_path)
    sent: list[tuple[str, str, str]] = []
    backend.v4._email_sender = lambda to, subject, body: sent.append((to, subject, body))
    st, _, prov = backend.handle_request("GET", "/api/v4/auth/providers")
    assert st == 200
    assert prov["local_password"] is True
    assert prov["password_recovery"] is True
    assert prov["email_verification"] is True

    token, uid = _register_and_token(backend, "alice_v4")

    # Non-enumerating password reset: identical response for existing vs non-existing users
    st1, _, r1 = backend.handle_request("POST", "/api/v4/auth/password/request-reset", body={"username": "alice_v4"})
    st2, _, r2 = backend.handle_request("POST", "/api/v4/auth/password/request-reset", body={"username": "nonexistent_ghost_999"})
    assert st1 == 200 and st2 == 200
    assert r1 == r2
    assert r1["status"] == "if_account_exists_reset_issued"

    # Email verification flow
    resp_v, code = backend.v4.request_email_verification(uid, "alice@jabrix.ai")
    assert resp_v["status"] == "verification_sent"
    st_ver_bad, _, _ = backend.handle_request(
        "POST",
        "/api/v4/auth/email/verify",
        headers={"Authorization": f"Bearer {token}"},
        body={"code": "000000"},
    )
    assert st_ver_bad == 400

    st_ver_ok, _, ver_body = backend.handle_request(
        "POST",
        "/api/v4/auth/email/verify",
        headers={"Authorization": f"Bearer {token}"},
        body={"code": code},
    )
    assert st_ver_ok == 200 and ver_body["email_verified"] is True

    # Reset API response never includes the one-time secret; it is delivered by email.
    st_req, _, req_body = backend.handle_request("POST", "/api/v4/auth/password/request-reset", body={"username": "alice_v4"})
    assert st_req == 200 and "reset_token" not in req_body
    assert sent and "password reset" in sent[-1][1].lower()
    reset_tok = sent[-1][2].split("code is ", 1)[1].split(".", 1)[0]

    st_bad, _, _ = backend.handle_request("POST", "/api/v4/auth/password/confirm-reset", body={"username": "alice_v4", "reset_token": "rst_wrong", "new_password": "NewStrongPass#99"})
    assert st_bad == 400
    st_ok, _, ok_body = backend.handle_request("POST", "/api/v4/auth/password/confirm-reset", body={"username": "alice_v4", "reset_token": reset_tok, "new_password": "NewStrongPass#99"})
    assert st_ok == 200 and ok_body["status"] == "password_updated"
    st_replay, _, _ = backend.handle_request("POST", "/api/v4/auth/password/confirm-reset", body={"username": "alice_v4", "reset_token": reset_tok, "new_password": "AnotherPass#99"})
    assert st_replay == 400
    st_old, _, _ = backend.handle_request("POST", "/api/v1/auth/token", body={"username": "alice_v4", "password": "StrongPass#2026"})
    st_new, _, _ = backend.handle_request("POST", "/api/v1/auth/token", body={"username": "alice_v4", "password": "NewStrongPass#99"})
    assert st_old == 401 and st_new == 200
    assert backend.handle_request("GET", "/api/v4/profile", headers={"Authorization": f"Bearer {token}"})[0] == 401

    # A stored reset hash expires even if the email was delivered successfully.
    backend.handle_request("POST", "/api/v4/auth/password/request-reset", body={"username": "alice_v4"})
    with closing(sqlite3.connect(str(backend.v4.db_path))) as conn, conn:
        conn.execute("UPDATE v4_user_profiles SET reset_expires_at = ? WHERE user_id = ?", (time.time() - 1, uid))
    expired_token = sent[-1][2].split("code is ", 1)[1].split(".", 1)[0]
    st_expired, _, _ = backend.handle_request(
        "POST", "/api/v4/auth/password/confirm-reset",
        body={"username": "alice_v4", "reset_token": expired_token, "new_password": "AnotherStrongPass#99"},
    )
    assert st_expired == 400


# ---------------------------------------------------------------------------
# PHASE 3 & 7: PROFILE, VOICE & PRIVACY PREFERENCES CONNECTED TO BACKEND
# ---------------------------------------------------------------------------

def test_phase3_and_phase7_profile_voice_preferences_and_secret_rejection(tmp_path: Path) -> None:
    backend = _make_backend(tmp_path)
    token, _ = _register_and_token(backend, "bob_v4")
    auth_h = {"Authorization": f"Bearer {token}"}

    st, _, prof = backend.handle_request("GET", "/api/v4/profile", headers=auth_h)
    assert st == 200
    assert prof["preferences"]["language"] == "arabic"
    assert prof["subscription"]["plan"]["plan_id"] == "free"

    st_up, _, updated = backend.handle_request(
        "PATCH",
        "/api/v4/profile",
        headers=auth_h,
        body={
            "display_name": "Bob Engineer",
            "email": "bob@jabrix.ai",
            "language": "english",
            "theme": "light",
            "voice": {"lang": "en-US", "rate": 1.2, "auto_speak": True, "conversational_mode": True},
            "privacy": {"allow_cloud_context": False, "save_memory": True},
        },
    )
    assert st_up == 200
    assert updated["display_name"] == "Bob Engineer"
    assert updated["preferences"]["language"] == "english"
    assert updated["preferences"]["voice"]["lang"] == "en-US"
    assert updated["preferences"]["voice"]["conversational_mode"] is True

    # Reject API secret stored in display_name
    st_sec, _, _ = backend.handle_request(
        "PATCH",
        "/api/v4/profile",
        headers=auth_h,
        body={"display_name": "sk-proj-1234567890abcdef1234567890"},
    )
    assert st_sec == 400


# ---------------------------------------------------------------------------
# PHASE 4: JABRIX CODE — STATIC AST ANALYSIS, PROPOSED DIFF, ZERO SERVER EXEC
# ---------------------------------------------------------------------------

def test_phase4_jabrix_code_static_analysis_zero_server_exec(tmp_path: Path) -> None:
    backend = _make_backend(tmp_path)
    token, _ = _register_and_token(backend, "coder_v4")
    auth_h = {"Authorization": f"Bearer {token}"}

    # Malicious payload attempting file creation if executed — MUST NOT EXECUTE
    canary = tmp_path / "pwned_canary.txt"
    dangerous_code = (
        f"import os\n"
        f"open({str(canary)!r}, 'w').write('hacked')\n"
        f"eval('1+1')\n"
        f"x = 42\n"
    )
    st, _, res = backend.handle_request(
        "POST",
        "/api/v4/code/analyze",
        headers=auth_h,
        body={"language": "python", "filename": "danger.py", "code": dangerous_code},
    )
    assert st == 200
    assert not canary.exists(), "CRITICAL: user code must NEVER be executed on server!"
    assert res["executed_on_server"] is False
    assert res["syntax_valid"] is True
    assert res["approval_required"] is True
    assert any(f["severity"] in ("high", "critical") for f in res["security_findings"])

    # Syntax error detection
    st_syn, _, syn_res = backend.handle_request(
        "POST",
        "/api/v4/code/analyze",
        headers=auth_h,
        body={"language": "python", "filename": "broken.py", "code": "def foo(:\n    pass"},
    )
    assert st_syn == 200
    assert syn_res["syntax_valid"] is False
    assert syn_res["executed_on_server"] is False


# ---------------------------------------------------------------------------
# PHASE 5: JABRIX BUILDER — PROJECT GENERATION, SANDBOX, EXPORT & DEPLOY PLAN
# ---------------------------------------------------------------------------

def test_phase5_jabrix_builder_lifecycle_and_path_traversal_block(tmp_path: Path) -> None:
    backend = _make_backend(tmp_path)
    token, _ = _register_and_token(backend, "builder_v4")
    auth_h = {"Authorization": f"Bearer {token}"}

    st, _, created = backend.handle_request(
        "POST",
        "/api/v4/builder/projects",
        headers=auth_h,
        body={"name": "JABRIX Portfolio", "description": "Minimal futuristic AI portfolio page"},
    )
    assert st == 201
    proj = created["project"]
    pid = proj["project_id"]
    assert "index.html" in proj["files"]
    assert "styles.css" in proj["files"]
    assert "app.js" in proj["files"]

    # Path traversal in file patch MUST be rejected
    st_trav, _, _ = backend.handle_request(
        "PATCH",
        f"/api/v4/builder/projects/{pid}",
        headers=auth_h,
        body={"files": {"../../evil.sh": "rm -rf /"}},
    )
    assert st_trav == 400

    # Valid iterative modification
    st_mod, _, mod = backend.handle_request(
        "PATCH",
        f"/api/v4/builder/projects/{pid}",
        headers=auth_h,
        body={"files": {"styles.css": "body { background: #080D19; color: #F8FAFC; }"}, "instruction": "Dark theme"},
    )
    assert st_mod == 200
    assert mod["project"]["version"] >= 2

    # Export with SHA-256 checksums
    st_exp, _, exp = backend.handle_request("GET", f"/api/v4/builder/projects/{pid}/export", headers=auth_h)
    assert st_exp == 200
    assert "checksums_sha256" in exp
    assert len(exp["checksums_sha256"]["index.html"]) == 64

    # Controlled deploy plan requires confirmed=True and never executes external deploy
    st_dep_no, _, _ = backend.handle_request(
        "POST",
        f"/api/v4/builder/projects/{pid}/deploy-plan",
        headers=auth_h,
        body={"confirmed": False},
    )
    assert st_dep_no == 400

    st_dep_ok, _, dep = backend.handle_request(
        "POST",
        f"/api/v4/builder/projects/{pid}/deploy-plan",
        headers=auth_h,
        body={"confirmed": True},
    )
    assert st_dep_ok == 200
    assert dep["executed_external_deploy"] is False


# ---------------------------------------------------------------------------
# PHASE 6: JABRIX RESEARCH — FILE VALIDATION, TABLES & SOURCE SEPARATION
# ---------------------------------------------------------------------------

def test_phase6_jabrix_research_validation_tables_and_source_separation(tmp_path: Path) -> None:
    backend = _make_backend(tmp_path)
    token, _ = _register_and_token(backend, "researcher_v4")
    auth_h = {"Authorization": f"Bearer {token}"}

    # Unsupported extension rejected
    st_bad, _, _ = backend.handle_request(
        "POST",
        "/api/v4/research/analyze",
        headers=auth_h,
        body={"query": "analyze", "filename": "malware.exe", "content": "MZ..."},
    )
    assert st_bad == 400

    # Valid markdown table + external snippet -> strict source separation
    md_doc = (
        "# Q4 Revenue Report\n"
        "| Region | Revenue |\n"
        "| --- | --- |\n"
        "| MENA | 4.2M |\n"
        "| EU | 3.1M |\n"
    )
    st_ok, _, out = backend.handle_request(
        "POST",
        "/api/v4/research/analyze",
        headers=auth_h,
        body={
            "query": "Compare regional revenue",
            "filename": "q4.md",
            "content": md_doc,
            "external_snippets": [{"source": "https://example.org/benchmark", "text": "Industry average grew 12%."}],
        },
    )
    assert st_ok == 200
    assert out["source_separation_verified"] is True
    assert len(out["extracted_tables"]) == 1
    assert out["extracted_tables"][0]["headers"] == ["Region", "Revenue"]
    assert all(f["source_type"] == "document" for f in out["document_facts"])
    assert all(f["source_type"] == "external" for f in out["external_facts"])

    # Base64 binary upload size guard (> 5MB rejected)
    oversized_b64 = base64.b64encode(b"A" * (5 * 1024 * 1024 + 10)).decode("ascii")
    st_big, _, _ = backend.handle_request(
        "POST",
        "/api/v4/research/analyze",
        headers=auth_h,
        body={"query": "test", "filename": "huge.txt", "file_base64": oversized_b64},
    )
    assert st_big == 400


# ---------------------------------------------------------------------------
# PHASE 8: SUBSCRIPTIONS & BILLING
# ---------------------------------------------------------------------------

def test_phase8_subscriptions_and_billing_governance(tmp_path: Path) -> None:
    backend = _make_backend(tmp_path)
    token, _ = _register_and_token(backend, "billing_v4")
    auth_h = {"Authorization": f"Bearer {token}"}

    st_p, _, plans = backend.handle_request("GET", "/api/v4/billing/plans")
    assert st_p == 200
    plan_ids = {p["plan_id"] for p in plans["plans"]}
    assert plan_ids == {"free", "plus", "pro", "business"}

    # Switching to paid plan without confirmed=True is blocked
    st_no, _, _ = backend.handle_request(
        "POST",
        "/api/v4/billing/subscription",
        headers=auth_h,
        body={"plan_id": "pro", "confirmed": False},
    )
    assert st_no == 400

    # Switching with confirmed=True records billing history & keeps payment provider NOT_CONFIGURED
    st_ok, _, sub = backend.handle_request(
        "POST",
        "/api/v4/billing/subscription",
        headers=auth_h,
        body={"plan_id": "pro", "confirmed": True},
    )
    assert st_ok == 200
    assert sub["plan"]["plan_id"] == "pro"
    assert sub["payment_provider_status"] == "NOT_CONFIGURED_PENDING_AUTHORIZATION"

    st_hist, _, hist = backend.handle_request("GET", "/api/v4/billing/history", headers=auth_h)
    assert st_hist == 200
    assert len(hist["invoices"]) >= 1
    assert hist["invoices"][0]["plan_id"] == "pro"


# ---------------------------------------------------------------------------
# PHASE 9: ADMIN DASHBOARD RBAC & CONCURRENCY
# ---------------------------------------------------------------------------

def test_phase9_admin_rbac_enforcement_and_concurrency(tmp_path: Path) -> None:
    backend = _make_backend(tmp_path)
    user_tok, user_id = _register_and_token(backend, "regular_v4")
    admin_tok, _ = _admin_token(backend)

    # Regular user MUST receive 403 on all /api/v4/admin/* routes
    for method, route, payload in [
        ("GET", "/api/v4/admin/overview", None),
        ("GET", "/api/v4/admin/security-events", None),
        ("PATCH", f"/api/v4/admin/users/{user_id}/role", {"role": "admin"}),
    ]:
        st, _, _ = backend.handle_request(method, route, headers={"Authorization": f"Bearer {user_tok}"}, body=payload)
        assert st == 403, f"Expected 403 for non-admin on {route}, got {st}"

    # Admin user succeeds and sees logged unauthorized_admin_access_attempt events
    st_ov, _, ov = backend.handle_request("GET", "/api/v4/admin/overview", headers={"Authorization": f"Bearer {admin_tok}"})
    assert st_ov == 200
    assert ov["total_users"] >= 2
    assert any(ev["event_type"] == "unauthorized_admin_access_attempt" for ev in ov["security_events"])

    # Admin updates role
    st_role, _, role_res = backend.handle_request(
        "PATCH",
        f"/api/v4/admin/users/{user_id}/role",
        headers={"Authorization": f"Bearer {admin_tok}"},
        body={"role": "admin"},
    )
    assert st_role == 200 and role_res["user"]["role"] == "admin"

    # Concurrent V4 requests safety check (no SQLite lock errors)
    def _worker(idx: int) -> int:
        st_c, _, _ = backend.handle_request(
            "POST",
            "/api/v4/code/analyze",
            headers={"Authorization": f"Bearer {user_tok}"},
            body={"language": "python", "filename": f"w{idx}.py", "code": f"x = {idx}\n"},
        )
        return st_c

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_worker, range(12)))
    assert all(code == 200 for code in results)
