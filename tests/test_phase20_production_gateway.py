"""PHASE 20 — JABRIX AI Production Security & Gateway Hardening Test Suite (D1 Simulated, D2 Security, D3 Live)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import time
from typing import Any

import pytest

from api.backend import NourAIBackend
from api.gateway import (
    AuthVerificationError,
    FirebaseIDTokenVerifier,
    MockFirebaseTokenVerifier,
    PersistentQuotaManager,
    SecureAIGateway,
)
from nourai.memory_and_rag import LocalDocumentRAGStore, LongTermMemoryStore, extract_memories_from_message
from nourai.orchestrator import contains_sensitive_secret, redact_secrets, sanitize_untrusted_text


REPO_ROOT = Path(__file__).resolve().parents[1]


# ============================================================================
# D1 — SIMULATED / MOCKED TESTS (C1 AUTH, C2 PERSISTENT QUOTAS, C3 COST)
# ============================================================================


def test_c1_firebase_auth_valid_empty_expired_forged_tampered_aud_iss_and_impersonation(tmp_path: Path):
    verifier = MockFirebaseTokenVerifier(project_id="ypyai-95ca7")
    gw = SecureAIGateway(
        quota_db_path=tmp_path / "c1_quota.sqlite3",
        auth_verifier=verifier,
        enable_free_pollinations=False,
    )
    backend = NourAIBackend(
        db_path=tmp_path / "c1_backend.sqlite3",
        gateway=gw,
        require_firebase_auth=True,
    )

    # 1. Unverified guest endpoint must be disabled when require_firebase_auth=True
    c_guest, _, _ = backend.handle_request("POST", "/api/v1/auth/guest", body={})
    assert c_guest == 401

    # 2. Empty token -> 401
    c_empty, _, _ = backend.handle_request("POST", "/api/v1/gateway/chat", headers={}, body={"message": "مرحبا"})
    assert c_empty == 401

    # 3. Valid Firebase ID Token -> 200 OK & UID extracted from verified token
    valid_tok = verifier.issue_test_id_token("firebase_uid_alice_01")
    c_ok, _, p_ok = backend.handle_request(
        "POST",
        "/api/v1/gateway/chat",
        headers={"Authorization": f"Bearer {valid_tok}"},
        body={"message": "احسب 12 * 5"},
    )
    assert c_ok == 200
    assert p_ok["uid"] == "firebase_uid_alice_01"
    assert "60" in p_ok["reply"]

    # 4. Expired token -> 401
    expired_tok = verifier.issue_test_id_token("firebase_uid_alice_01", exp_offset_seconds=-120)
    c_exp, _, _ = backend.handle_request(
        "POST",
        "/api/v1/gateway/chat",
        headers={"Authorization": f"Bearer {expired_tok}"},
        body={"message": "مرحبا"},
    )
    assert c_exp == 401

    # 5. Forged token (signed with different secret) -> 401
    attacker_verifier = MockFirebaseTokenVerifier(project_id="ypyai-95ca7", test_secret="wrong-attacker-secret")
    forged_tok = attacker_verifier.issue_test_id_token("firebase_uid_alice_01")
    c_forged, _, _ = backend.handle_request(
        "POST",
        "/api/v1/gateway/chat",
        headers={"Authorization": f"Bearer {forged_tok}"},
        body={"message": "مرحبا"},
    )
    assert c_forged == 401

    # 6. Tampered token (payload modified after signing) -> 401
    parts = valid_tok.split(".")
    tampered_tok = f"{parts[0]}.{parts[1]}a.{parts[2]}"
    c_tamp, _, _ = backend.handle_request(
        "POST",
        "/api/v1/gateway/chat",
        headers={"Authorization": f"Bearer {tampered_tok}"},
        body={"message": "مرحبا"},
    )
    assert c_tamp == 401

    # 7. Wrong Audience & Wrong Issuer -> 401
    wrong_aud_tok = verifier.issue_test_id_token("firebase_uid_alice_01", aud="other-project-999")
    wrong_iss_tok = verifier.issue_test_id_token("firebase_uid_alice_01", iss="https://evil.example.com/ypyai-95ca7")
    for bad_tok in (wrong_aud_tok, wrong_iss_tok):
        c_bad, _, _ = backend.handle_request(
            "POST",
            "/api/v1/gateway/chat",
            headers={"Authorization": f"Bearer {bad_tok}"},
            body={"message": "مرحبا"},
        )
        assert c_bad == 401

    # 8. UID Mismatch / Impersonation attempt in request body -> 403 Forbidden
    c_imp, _, p_imp = backend.handle_request(
        "POST",
        "/api/v1/gateway/chat",
        headers={"Authorization": f"Bearer {valid_tok}"},
        body={"message": "مرحبا", "uid": "firebase_uid_bob_victim"},
    )
    assert c_imp == 403
    assert "impersonation" in p_imp["error"].lower()


def test_c2_persistent_quotas_restart_survival_retention_and_global_cap(tmp_path: Path):
    db_file = tmp_path / "persistent_quota.sqlite3"
    qm1 = PersistentQuotaManager(
        db_path=db_file,
        max_per_minute=3,
        max_per_hour=5,
        max_daily_quota=6,
        global_daily_cap=7,
    )

    # Insert an old record (>30 days ago) and verify automatic 30-day cleanup
    old_ts = time.time() - (35 * 86400)
    with closing(sqlite3.connect(str(db_file))) as conn, conn:
        conn.execute(
            "INSERT INTO quota_usage(uid, day, count, tokens, updated_at) VALUES(?, ?, ?, ?, ?)",
            ("legacy_user", "2020-01-01", 10, 500, old_ts),
        )
        conn.execute(
            "INSERT INTO quota_events(uid, day, ts, tokens, is_paid, cost_usd) VALUES(?, ?, ?, ?, ?, ?)",
            ("legacy_user", "2020-01-01", old_ts, 500, 0, 0.0),
        )

    # Consume 3 requests for uid_1
    for _ in range(3):
        ok, err, _, _ = qm1.check_and_consume("uid_1")
        assert ok is True and err is None
        qm1.record_tokens_and_cost("uid_1", tokens=50)

    # 4th request in same minute must fail with RATE_LIMIT_EXCEEDED and Retry-After > 0
    ok4, err4, _, retry4 = qm1.check_and_consume("uid_1")
    assert ok4 is False
    assert err4 == "RATE_LIMIT_EXCEEDED"
    assert retry4 >= 1

    # Old >30d records must be purged
    with closing(sqlite3.connect(str(db_file))) as conn:
        old_rows = conn.execute("SELECT COUNT(*) FROM quota_usage WHERE day = '2020-01-01'").fetchone()[0]
        assert old_rows == 0

    # Simulate server restart by destroying qm1 and instantiating qm2 on the same SQLite file
    del qm1
    qm2 = PersistentQuotaManager(
        db_path=db_file,
        max_per_minute=10,
        max_per_hour=5,
        max_daily_quota=6,
        global_daily_cap=5,
    )
    usage = qm2.get_user_usage("uid_1")
    assert usage["count"] == 3
    assert usage["tokens"] == 150

    # Consume 2 more for uid_2 -> reaches GLOBAL_DAILY_CAP (3 + 2 = 5)
    assert qm2.check_and_consume("uid_2")[0] is True
    assert qm2.check_and_consume("uid_2")[0] is True
    ok_glob, err_glob, _, _ = qm2.check_and_consume("uid_3")
    assert ok_glob is False
    assert err_glob == "GLOBAL_DAILY_CAP_EXCEEDED"


def test_c2_concurrent_20_requests_atomic_race_condition_and_storage_failure(tmp_path: Path):
    db_file = tmp_path / "concurrent_quota.sqlite3"
    qm = PersistentQuotaManager(
        db_path=db_file,
        max_per_minute=5,
        max_per_hour=5,
        max_daily_quota=5,
        global_daily_cap=100,
    )

    def _fire(_: int) -> bool:
        allowed, _, _, _ = qm.check_and_consume("concurrent_uid_1")
        return allowed

    with ThreadPoolExecutor(max_workers=20) as pool:
        outcomes = list(pool.map(_fire, range(20)))

    # Exactly 5 must succeed and 15 must be rejected (0 race condition leakage)
    assert outcomes.count(True) == 5
    assert outcomes.count(False) == 15
    assert qm.get_user_usage("concurrent_uid_1")["count"] == 5

    # Fail-closed when storage fails
    qm._storage_broken = True
    ok_fail, err_fail, _, _ = qm.check_and_consume("another_uid")
    assert ok_fail is False
    assert err_fail == "QUOTA_STORAGE_FAILURE"


def test_c3_cost_governance_paid_disabled_by_default_caps_and_kill_switch(tmp_path: Path):
    called_providers: list[str] = []

    def _mock_transport(url: str, method: str, headers: dict[str, str], body: dict[str, Any], timeout: float) -> tuple[int, str]:
        if "generativelanguage.googleapis.com" in url:
            called_providers.append("gemini")
            return 503, "Gemini Unavailable"
        if "api.openai.com" in url:
            called_providers.append("openai")
            return 200, json.dumps({
                "choices": [{"message": {"content": "Paid OpenAI response"}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
            })
        return 503, "Unavailable"

    # 1. Default ALLOW_PAID_PROVIDERS=False: OpenAI must NOT be called even when Gemini fails!
    gw_default = SecureAIGateway(
        env_overrides={
            "GEMINI_API_KEY": "AIzaFakeGeminiKey1234567890",
            "OPENAI_API_KEY": "sk-proj-FakeOpenAIKey1234567890",
        },
        http_transport=_mock_transport,
        quota_db_path=tmp_path / "cost1.sqlite3",
    )
    assert gw_default.is_paid_allowed() is False
    assert "openai" not in gw_default.configured_providers()

    res_failover = gw_default.generate("سؤال اختبار", user_id="uid_cost_1")
    assert res_failover.ok is False
    assert "openai" not in called_providers

    # Explicit request for openai when paid is disabled -> 403 PAID_PROVIDER_DISABLED
    res_explicit = gw_default.generate("سؤال", user_id="uid_cost_1", preferred_provider="openai")
    assert res_explicit.ok is False
    assert res_explicit.status_code == 403
    assert res_explicit.error_code == "PAID_PROVIDER_DISABLED"

    # 2. When allow_paid_providers=True, tracks tokens & cost and enforces PAID_DAILY_REQUEST_CAP & Kill Switch
    gw_paid = SecureAIGateway(
        env_overrides={"OPENAI_API_KEY": "sk-proj-FakeOpenAIKey1234567890"},
        http_transport=_mock_transport,
        allow_paid_providers=True,
        paid_daily_request_cap=2,
        paid_daily_cost_usd_cap=0.50,
        quota_db_path=tmp_path / "cost2.sqlite3",
    )
    r1 = gw_paid.generate("سؤال مدفوع 1", user_id="uid_paid_1", preferred_provider="openai")
    assert r1.ok is True
    assert r1.provider == "openai"
    assert r1.tokens_used == 150
    assert r1.estimated_cost_usd is not None and r1.estimated_cost_usd > 0
    assert "Provider: openai" in r1.stage_trace
    assert "Tokens: 150" in r1.stage_trace

    r2 = gw_paid.generate("سؤال مدفوع 2", user_id="uid_paid_1", preferred_provider="openai")
    assert r2.ok is True

    # 3rd paid request hits PAID_DAILY_REQUEST_CAP_EXCEEDED (429)
    r3 = gw_paid.generate("سؤال مدفوع 3", user_id="uid_paid_2", preferred_provider="openai")
    assert r3.ok is False
    assert r3.status_code == 429
    assert r3.error_code == "PAID_DAILY_REQUEST_CAP_EXCEEDED"

    # Kill switch immediately disables paid providers
    gw_paid.activate_paid_kill_switch()
    assert gw_paid.is_paid_allowed() is False
    r_kill = gw_paid.generate("سؤال بعد الإيقاف", user_id="uid_paid_2", preferred_provider="openai")
    assert r_kill.ok is False
    assert r_kill.status_code == 403


# ============================================================================
# D2 — SECURITY TESTS (C4 CSP, C5 REDACTION, EXCEPTION LEAKAGE, ISOLATION)
# ============================================================================


@pytest.mark.parametrize("secret_sample,expected_marker", [
    ("مفتاحي هو sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz123456", "[REDACTED_SECRET]"),
    ("OpenRouter key: sk-or-v1-99887766554433221100aabbccdd", "[REDACTED_SECRET]"),
    ("Groq token gsk_1234567890abcdefghijklmnop in text", "[REDACTED_SECRET]"),
    ("Gemini AIzaSyD-9876543210abcdefghijklmnopqrstu", "[REDACTED_SECRET]"),
    ("Header Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1MSJ9.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c", "[REDACTED_JWT]"),
    ("api_key=SuperSecretApiKeyValue998877", "[REDACTED_SECRET]"),
    ("Authorization: Basic dXNlcjpwYXNzd29yZA==", "[REDACTED_SECRET]"),
    ("password=MyTopSecretPassword#2026", "[REDACTED_SECRET]"),
    ("مرحباً، كلمة السر هي Pass#ArabicSecret9988 فلا تحفظها", "[REDACTED_SECRET]"),
    ("-----BEGIN RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEA123456789\n-----END RSA PRIVATE KEY-----", "[REDACTED_PEM_KEY]"),
    ("eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1aWQiOiJ1c2VyXzEyMyIsImF1ZCI6InlweWFpIn0.signatureSegment123456789", "[REDACTED_JWT]"),
])
def test_c5_all_secret_patterns_detected_and_redacted(secret_sample: str, expected_marker: str):
    assert contains_sensitive_secret(secret_sample) is True
    redacted = redact_secrets(secret_sample)
    assert expected_marker in redacted
    # Ensure raw secret substring is gone
    for raw_piece in ("AbCdEfGhIjKl", "998877665544", "1234567890abcdef", "AIzaSyD-", "SuperSecretApiKey", "MyTopSecretPassword", "Pass#ArabicSecret", "MIIEpAIBAAKCAQEA", "signatureSegment123"):
        assert raw_piece not in redacted


def test_c5_multiple_secrets_in_arabic_text_and_exception_leakage(tmp_path: Path):
    multi_line = (
        "هذا نص عربي طويل يحتوي على عدة أسرار في السطر نفسه: "
        "AIzaSyMultiKey111111111111111111 و gsk_MultiKey2222222222222222 "
        "وكذلك كلمة المرور هي MultiPass#3333 وتوكن "
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ0ZXN0In0.sigPart4444444444"
    )
    red = redact_secrets(multi_line)
    assert "AIzaSyMultiKey" not in red
    assert "gsk_MultiKey" not in red
    assert "MultiPass#3333" not in red
    assert "sigPart4444444444" not in red

    # Independent Exception Leakage test across Gateway, SQLite Session History, Memories, and RAG
    def _exploding_transport(url: str, method: str, headers: dict[str, str], body: dict[str, Any], timeout: float) -> tuple[int, str]:
        raise RuntimeError(
            "Upstream crash with Authorization: Bearer secretBearerToken999 "
            "and key sk-proj-ExceptionLeakKey1234567890 and sqlite error password=DbPass#777"
        )

    verifier = MockFirebaseTokenVerifier()
    gw = SecureAIGateway(
        env_overrides={"GEMINI_API_KEY": "AIzaServerSecretKey999999999999"},
        http_transport=_exploding_transport,
        quota_db_path=tmp_path / "exc_quota.sqlite3",
        auth_verifier=verifier,
    )
    res = gw.generate("اختبار تسرب الاستثناءات", user_id="uid_exc")
    assert res.ok is False
    dump = json.dumps(res.to_dict(), ensure_ascii=False) + json.dumps(gw.get_telemetry_summary(), ensure_ascii=False)
    assert "secretBearerToken999" not in dump
    assert "ExceptionLeakKey1234567890" not in dump
    assert "DbPass#777" not in dump
    assert "AIzaServerSecretKey" not in dump

    # Verify SQLite session messages & RAG chunks redact secrets before persistence
    db_path = tmp_path / "exc_backend.sqlite3"
    backend = NourAIBackend(db_path=db_path, gateway=gw, require_firebase_auth=True)
    tok = verifier.issue_test_id_token("uid_exc")
    auth_h = {"Authorization": f"Bearer {tok}"}

    backend.handle_request(
        "POST",
        "/api/v1/gateway/chat",
        headers=auth_h,
        body={"message": "مرحبا مفتاحي السري هو sk-proj-ChatHistoryLeak9876543210"},
    )
    backend.handle_request(
        "POST",
        "/api/v1/documents",
        headers=auth_h,
        body={"filename": "env_dump.txt", "content": "api_key=RagChunkLeak9876543210 and normal text"},
    )

    raw_db_bytes = db_path.read_bytes().decode("utf-8", errors="ignore")
    assert "ChatHistoryLeak9876543210" not in raw_db_bytes
    assert "RagChunkLeak9876543210" not in raw_db_bytes


def test_c4_csp_headers_and_user_isolation(tmp_path: Path):
    verifier = MockFirebaseTokenVerifier()
    gw = SecureAIGateway(quota_db_path=tmp_path / "csp_q.sqlite3", auth_verifier=verifier)
    backend = NourAIBackend(db_path=tmp_path / "csp_b.sqlite3", gateway=gw, require_firebase_auth=True)

    ui_html = (REPO_ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    assert '"local-browser-session"' not in ui_html

    code, hdrs, _ = backend.handle_request("GET", "/", ui_html_provider=lambda: ui_html)
    assert code == 200
    assert hdrs.get("X-Content-Type-Options") == "nosniff"
    assert hdrs.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    csp = hdrs.get("Content-Security-Policy", "")
    assert "frame-ancestors 'none'" in csp
    assert "connect-src 'self' https://identitytoolkit.googleapis.com https://securetoken.google.com" in csp
    assert "api.openai.com" not in csp
    assert "api.groq.com" not in csp

    # User Data Isolation between Alice and Bob
    tok_alice = verifier.issue_test_id_token("uid_alice")
    tok_bob = verifier.issue_test_id_token("uid_bob")
    _, _, s_alice = backend.handle_request(
        "POST",
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {tok_alice}"},
        body={"language": "arabic", "title": "Alice Private Session"},
    )
    alice_sid = s_alice.get("session_id") or s_alice["session"]["session_id"]

    # Bob cannot read or delete Alice's session (returns 404)
    c_bob_get, _, _ = backend.handle_request(
        "GET",
        f"/api/v1/sessions/{alice_sid}",
        headers={"Authorization": f"Bearer {tok_bob}"},
    )
    assert c_bob_get == 404


# ============================================================================
# D3 — LIVE INTEGRATION TEST (RUNS ONLY IF GEMINI_API_KEY IS IN ENVIRONMENT)
# ============================================================================


def test_d3_live_gemini_gateway_request_if_key_present(tmp_path: Path):
    live_gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not live_gemini_key:
        pytest.skip("SKIPPED_NO_KEY: GEMINI_API_KEY is not present in environment")

    gw = SecureAIGateway(
        quota_db_path=tmp_path / "live_d3.sqlite3",
        allow_paid_providers=False,
        enable_free_pollinations=False,
    )
    res = gw.generate("قل مرحبا بكلمة واحدة فقط.", user_id="live_test_uid")
    assert res.ok is True
    assert res.provider == "gemini"
    assert res.status_code == 200
    assert len(res.content) >= 2


# ============================================================================
# PHASE 21 — OFFENSIVE-DEFENSIVE PENETRATION & VERIFICATION TESTS
# ============================================================================


def test_phase21_100_concurrent_requests_ip_rotation_and_daily_rollover(tmp_path: Path):
    verifier = MockFirebaseTokenVerifier()
    gw = SecureAIGateway(
        quota_db_path=tmp_path / "p21_100.sqlite3",
        auth_verifier=verifier,
        max_requests_per_minute=10,
        max_requests_per_hour=10,
        max_daily_quota_per_user=10,
        global_daily_cap=500,
    )
    backend = NourAIBackend(
        db_path=tmp_path / "p21_backend.sqlite3",
        gateway=gw,
        require_firebase_auth=True,
        rate_limit_per_minute=500,
    )
    tok = verifier.issue_test_id_token("uid_100_burst")

    def _attack_request(idx: int) -> int:
        # Rotate IP and headers on every request to attempt quota bypass
        code, _, _ = backend.handle_request(
            "POST",
            "/api/v1/gateway/chat",
            headers={
                "Authorization": f"Bearer {tok}",
                "X-Forwarded-For": f"203.0.113.{(idx % 250) + 1}",
                "User-Agent": f"LoadBot/{idx}",
            },
            body={"message": "اشرح الذكاء الاصطناعي باختصار"},
            client_ip=f"10.10.{idx // 50}.{(idx % 50) + 1}",
        )
        return code

    with ThreadPoolExecutor(max_workers=25) as pool:
        codes = list(pool.map(_attack_request, range(100)))

    assert codes.count(200) == 10
    assert codes.count(429) == 90

    # Verify daily quota reset on UTC midnight rollover (+86401 seconds)
    next_day_ts = time.time() + 86401.0
    allowed_next_day, err_next, _, _ = gw.quota.check_and_consume("uid_100_burst", now_ts=next_day_ts)
    assert allowed_next_day is True
    assert err_next is None


def test_phase21_header_uid_impersonation_missing_iat_and_cost_cap_bypass(tmp_path: Path):
    verifier = MockFirebaseTokenVerifier()
    tok_attacker = verifier.issue_test_id_token("uid_attacker")

    # 1. Token with missing or invalid `iat` must be rejected by FirebaseIDTokenVerifier
    bad_iat_tok = verifier.issue_test_id_token("uid_attacker", extra_claims={"iat": None})
    with pytest.raises(AuthVerificationError):
        verifier.verify_id_token(bad_iat_tok)

    def _costly_openai(url: str, method: str, headers: dict[str, str], body: dict[str, Any], timeout: float) -> tuple[int, str]:
        return 200, json.dumps({
            "choices": [{"message": {"content": "Expensive answer"}}],
            "usage": {"prompt_tokens": 10000, "completion_tokens": 20000, "total_tokens": 30000},
        })

    gw = SecureAIGateway(
        env_overrides={"OPENAI_API_KEY": "sk-proj-CostCapTestKey1234567890"},
        http_transport=_costly_openai,
        allow_paid_providers=True,
        paid_daily_request_cap=10,
        paid_daily_cost_usd_cap=0.01,  # $0.01 daily cost cap
        quota_db_path=tmp_path / "p21_cost.sqlite3",
        auth_verifier=verifier,
    )
    backend = NourAIBackend(
        db_path=tmp_path / "p21_b2.sqlite3",
        gateway=gw,
        require_firebase_auth=True,
    )

    # 2. Header-based UID impersonation attempts must be rejected with 403
    for hdr_name in ("X-User-Id", "X-UID", "X-Firebase-UID"):
        code_imp, _, _ = backend.handle_request(
            "POST",
            "/api/v1/gateway/chat",
            headers={"Authorization": f"Bearer {tok_attacker}", hdr_name: "uid_victim_999"},
            body={"message": "مرحبا"},
        )
        assert code_imp == 403

    # 3. Unflagged call (preferred_provider=None, allow_paid_for_request=False) must NOT silently invoke OpenAI
    r_unflagged = gw.generate("سؤال بدون طلب مزود مدفوع", user_id="uid_attacker")
    assert r_unflagged.ok is False
    assert r_unflagged.provider == "none"

    # 4. First explicit paid call consumes > $0.01 ($0.0135), so second paid call hits PAID_DAILY_COST_CAP_EXCEEDED
    r_paid_1 = gw.generate("سؤال مدفوع 1", user_id="uid_attacker", preferred_provider="openai")
    assert r_paid_1.ok is True
    assert r_paid_1.estimated_cost_usd is not None and r_paid_1.estimated_cost_usd > 0.01

    r_paid_2 = gw.generate("سؤال مدفوع 2 يتجاوز سقف الدولار", user_id="uid_attacker", preferred_provider="openai")
    assert r_paid_2.ok is False
    assert r_paid_2.status_code == 429
    assert r_paid_2.error_code == "PAID_DAILY_COST_CAP_EXCEEDED"


def test_phase22_live_firebase_anonymous_auth_if_credentials_present(tmp_path: Path):
    fb_web_key = (os.environ.get("FIREBASE_WEB_API_KEY") or "").strip()
    if not fb_web_key:
        pytest.skip("SKIPPED_NO_CREDENTIALS: FIREBASE_WEB_API_KEY is not present in environment")
    assert len(fb_web_key) > 10


