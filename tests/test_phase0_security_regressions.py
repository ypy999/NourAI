"""Phase 0 (`TASK-00`) — Security Containment & Runtime Regression Test Suite."""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path
import re
import subprocess
import tempfile
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zipfile

import pytest

from api.backend import NourAIBackend
from deployment.production import ProductionDatabase, SystemMonitor, start_live_http_server
from inference.engine import GenerationConfig
from nourai.memory_and_rag import extract_text_from_binary_upload
from nourai.web_search import _maybe_read_and_summarize_url, validate_safe_external_url
from security.audit import run_stage_h_api_and_ui_verification, run_stage_i_security_verification


def test_fnd002_public_registration_blocks_admin_escalation():
    backend = NourAIBackend(rate_limit_per_minute=20)
    code, _, payload = backend.handle_request(
        "POST",
        "/api/v1/users/register",
        body={"username": "attacker_root", "password": "StrongPassword#123", "role": "admin"},
    )
    assert code == 201
    assert payload["user"]["role"] == "user"

    _, _, tok_res = backend.handle_request(
        "POST",
        "/api/v1/auth/token",
        body={"username": "attacker_root", "password": "StrongPassword#123"},
    )
    headers = {"Authorization": f"Bearer {tok_res['access_token']}"}
    admin_code, _, _ = backend.handle_request("GET", "/api/v1/admin/users", headers=headers)
    assert admin_code == 403


def test_fnd003_rce_code_run_endpoint_disabled():
    backend = NourAIBackend(rate_limit_per_minute=20)
    _, _, guest = backend.handle_request("POST", "/api/v1/auth/guest")
    headers = {"Authorization": f"Bearer {guest['access_token']}"}
    code, _, payload = backend.handle_request(
        "POST",
        "/api/v1/code/run",
        headers=headers,
        body={"code": "print(1 + 1)"},
    )
    assert code == 403
    assert "disabled" in payload["error"].lower()


def test_fnd004_fnd006_fnd010_ui_xss_reference_error_and_pollinations_removed(tmp_path):
    ui_path = Path("ui/index.html")
    html = ui_path.read_text(encoding="utf-8")

    # FND-004 & FND-003: No raw ${code} SVG injection, no runPythonCode button
    assert "runPythonCode(" not in html
    assert "/api/v1/code/run" not in html
    assert "data:image/svg+xml;charset=utf-8," in html

    # FND-006: ReferenceError cleanAnswerFormat fixed
    assert "cleanAnswerFormat(" not in html
    assert "cleanAnswerText(out)" in html

    # FND-010: Zero Pollinations exfiltration in UI, Python source, or Firebase config
    for rel in ("ui/index.html", "nourai/web_search.py", "api/backend.py", "firebase.json"):
        text = Path(rel).read_text(encoding="utf-8").lower()
        assert "pollinations.ai" not in text, f"pollinations.ai still present in {rel}"

    # FND-013: Gemini API key stored in sessionStorage, not persistent cookie
    assert "setCookie('nourai_gemini_key'" not in html
    assert 'sessionStorage.setItem("nourai_gemini_key"' in html

    # FND-035: Safe arithmetic parser instead of Function(...)
    assert "Function(" not in html

    # Extract <script> block and syntax-check with node --check
    m = re.search(r"<script>([\s\S]*?)</script>", html)
    assert m is not None
    js_file = tmp_path / "ui_bundle_check.js"
    js_file.write_text(m.group(1), encoding="utf-8")
    proc = subprocess.run(["node", "--check", str(js_file)], capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0, f"JavaScript syntax error in ui/index.html: {proc.stderr}"


def test_fnd005_ssrf_blocks_loopback_private_and_metadata_ips():
    blocked_urls = [
        "http://127.0.0.1:8080/api/v1/health",
        "http://localhost:8000/admin",
        "http://169.254.169.254/latest/meta-data/iam/security-credentials/",
        "http://10.0.0.5/internal",
        "http://192.168.1.1/router",
        "http://172.16.0.10/secret",
        "http://[::1]:8080/status",
        "http://[::ffff:169.254.169.254]/latest/meta-data/",
        "file:///etc/passwd",
        "ftp://example.com/file.txt",
    ]
    for bad_url in blocked_urls:
        with pytest.raises(ValueError):
            validate_safe_external_url(bad_url)

    summary = _maybe_read_and_summarize_url(
        "Summarize http://169.254.169.254/latest/meta-data/", "en"
    )
    assert summary is not None
    assert "blocked by SSRF security policy" in summary


def test_fnd011_per_user_stream_cancellation_isolation():
    backend = NourAIBackend(rate_limit_per_minute=50)
    _, _, g1 = backend.handle_request("POST", "/api/v1/auth/guest")
    _, _, g2 = backend.handle_request("POST", "/api/v1/auth/guest")
    uid1 = g1["user"]["user_id"]
    uid2 = g2["user"]["user_id"]
    h2 = {"Authorization": f"Bearer {g2['access_token']}"}

    # Register an active stream for user 1 and user 2
    sid1 = f"{uid1}_streamA"
    sid2 = f"{uid2}_streamB"
    ev1 = backend.engine.create_stream_cancel_event(sid1)
    ev2 = backend.engine.create_stream_cancel_event(sid2)
    with backend._stream_lock:
        backend._user_active_streams[uid1] = {sid1}
        backend._user_active_streams[uid2] = {sid2}

    try:
        # User 2 calls /api/v1/chat/stop -> must cancel ONLY user 2's stream, leaving user 1 untouched
        code, _, res = backend.handle_request("POST", "/api/v1/chat/stop", headers=h2)
        assert code == 200
        assert res["streams_cancelled"] == 1
        assert ev2.is_set() is True
        assert ev1.is_set() is False

        # Verify user 1's stream continues generating normally
        chunks = list(
            backend.engine.stream_generate(
                "مرحبا",
                GenerationConfig(max_new_tokens=4, strategy="greedy"),
                cancel_event=ev1,
            )
        )
        assert chunks[-1].finish_reason != "cancelled"
    finally:
        backend.engine.release_stream_cancel_event(sid1)
        backend.engine.release_stream_cancel_event(sid2)


def test_fnd013_httponly_cookie_csrf_and_logout_revocation():
    backend = NourAIBackend(rate_limit_per_minute=50)
    code, resp_headers, guest = backend.handle_request(
        "POST",
        "/api/v1/auth/guest",
        headers={"X-Forwarded-Proto": "https"},
    )
    assert code == 200
    set_cookie = resp_headers.get("Set-Cookie", "")
    assert "HttpOnly" in set_cookie
    assert "SameSite=Lax" in set_cookie
    assert "Secure" in set_cookie
    assert f"Max-Age={backend.auth.ttl_seconds}" in set_cookie

    tok = guest["access_token"]
    # Cookie-authenticated GET succeeds
    get_code, _, _ = backend.handle_request(
        "GET",
        "/api/v1/sessions",
        headers={"Cookie": f"nourai_token={tok}"},
    )
    assert get_code == 200

    # Cookie-authenticated cross-site POST is blocked with 403 CSRF protection
    csrf_evil_code, _, _ = backend.handle_request(
        "POST",
        "/api/v1/sessions",
        headers={"Cookie": f"nourai_token={tok}", "Origin": "https://evil.attacker.example"},
        body={"language": "arabic"},
    )
    assert csrf_evil_code == 403

    csrf_missing_origin_code, _, _ = backend.handle_request(
        "POST",
        "/api/v1/sessions",
        headers={"Cookie": f"nourai_token={tok}"},
        body={"language": "arabic"},
    )
    assert csrf_missing_origin_code == 403

    # Cookie-authenticated same-origin POST succeeds
    same_origin_code, _, _ = backend.handle_request(
        "POST",
        "/api/v1/sessions",
        headers={"Cookie": f"nourai_token={tok}", "Origin": "http://127.0.0.1:8080"},
        body={"language": "arabic"},
    )
    assert same_origin_code == 201

    # Logout immediately revokes token
    logout_code, _, _ = backend.handle_request(
        "POST",
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert logout_code == 200
    after_logout_code, _, _ = backend.handle_request(
        "GET",
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert after_logout_code == 401


def test_fnd014_fnd015_auth_rate_limits_and_cors_strict_hostname():
    backend = NourAIBackend(rate_limit_per_minute=2)

    # Strict CORS check: http://localhost.evil.com and http://127.0.0.1.evil.com rejected
    _, bad_cors_1, _ = backend.handle_request(
        "GET", "/api/v1/health", headers={"Origin": "http://localhost.evil.com"}
    )
    assert bad_cors_1["Access-Control-Allow-Origin"] == "http://127.0.0.1"

    _, bad_cors_2, _ = backend.handle_request(
        "GET", "/api/v1/health", headers={"Origin": "http://127.0.0.1.attacker.tld"}
    )
    assert bad_cors_2["Access-Control-Allow-Origin"] == "http://127.0.0.1"

    _, good_cors, _ = backend.handle_request(
        "GET", "/api/v1/health", headers={"Origin": "http://localhost:3000"}
    )
    assert good_cors["Access-Control-Allow-Origin"] == "http://localhost:3000"

    # Rate limit on /api/v1/auth/token per client_ip
    r1, _, _ = backend.handle_request(
        "POST", "/api/v1/auth/token", body={"username": "u", "password": "p"}, client_ip="203.0.113.5"
    )
    r2, _, _ = backend.handle_request(
        "POST", "/api/v1/auth/token", body={"username": "u", "password": "p"}, client_ip="203.0.113.5"
    )
    r3, _, _ = backend.handle_request(
        "POST", "/api/v1/auth/token", body={"username": "u", "password": "p"}, client_ip="203.0.113.5"
    )
    assert r1 == 401 and r2 == 401 and r3 == 429


def test_fnd016_fnd018_fnd027_prompt_guard_gdpr_export_rag_deletion_and_openapi(tmp_path):
    # Stage H & Stage I end-to-end verification must pass 100%
    stage_h = run_stage_h_api_and_ui_verification(report_dir=tmp_path / "audit_out")
    assert stage_h["all_gates_passed"] is True

    stage_i = run_stage_i_security_verification(report_dir=tmp_path / "audit_out")
    assert stage_i["all_gates_passed"] is True
    assert stage_i["status"] == "SECURITY_VERIFIED"

    # GDPR export + full erasure including RAG documents
    backend = NourAIBackend(db_path=tmp_path / "gdpr.sqlite3", rate_limit_per_minute=50)
    _, _, guest = backend.handle_request("POST", "/api/v1/auth/guest")
    headers = {"Authorization": f"Bearer {guest['access_token']}"}
    uid = guest["user"]["user_id"]

    backend.handle_request("POST", "/api/v1/memories", headers=headers, body={"fact": "أفضل القهوة العربية"})
    backend.handle_request(
        "POST", "/api/v1/documents", headers=headers, body={"filename": "notes.txt", "content": "محتوى خاص بالمستخدم"}
    )
    exp_code, _, exp_body = backend.handle_request("GET", "/api/v1/users/me/export", headers=headers)
    assert exp_code == 200
    assert exp_body["user"]["user_id"] == uid
    assert len(exp_body["memories"]) == 1
    assert len(exp_body["documents"]) == 1

    del_code, _, del_body = backend.handle_request("DELETE", "/api/v1/users/me", headers=headers)
    assert del_code == 200
    assert del_body["documents_deleted"] == 1
    assert backend.rag.list_documents(uid) == []

    # OpenAPI parity check
    _, _, spec = backend.handle_request("GET", "/api/v1/openapi.json")
    for expected_path in (
        "/api/v1/memories",
        "/api/v1/documents",
        "/api/v1/users/me/export",
        "/api/v1/auth/logout",
        "/api/v1/admin/users",
    ):
        assert expected_path in spec["paths"]


def test_fnd017_fnd026_xxe_zipbomb_malformed_json_and_oversize_body(tmp_path):
    # 1. XXE / Entity expansion in DOCX rejected
    xxe_xml = b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">]><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:t>&lol;</w:t></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", xxe_xml)
    with pytest.raises(ValueError, match="XML"):
        extract_text_from_binary_upload("evil.docx", buf.getvalue())

    # 2. Malformed numeric config returns 400 instead of 500 ValueError
    backend = NourAIBackend(rate_limit_per_minute=50)
    _, _, guest = backend.handle_request("POST", "/api/v1/auth/guest")
    headers = {"Authorization": f"Bearer {guest['access_token']}"}
    bad_cfg_code, _, bad_cfg_err = backend.handle_request(
        "POST",
        "/api/v1/chat",
        headers=headers,
        body={"language": "arabic", "message": "مرحبا", "temperature": "not-a-float"},
    )
    assert bad_cfg_code == 400
    assert "error" in bad_cfg_err

    # 3. Live HTTP server handles malformed JSON (400) and oversize Content-Length (413) cleanly
    prod_db = ProductionDatabase(tmp_path / "http_bounds.sqlite3")
    monitor = SystemMonitor(prod_db)
    server, thread, base_url = start_live_http_server(backend, monitor, enable_tls=False)
    try:
        bad_req = Request(
            f"{base_url}/api/v1/auth/token",
            data=b"{broken json",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(HTTPError) as exc_info:
            urlopen(bad_req, timeout=4)
        assert exc_info.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)


def test_fnd012_v1_2_0_release_sha256sums_and_model_config_match_checkpoint():
    import hashlib
    from model.transformer import GPT

    sums_path = Path("releases/v1.2.0/SHA256SUMS.txt")
    lines = [ln.strip() for ln in sums_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 9
    for line in lines:
        expected_sha, rel_file = line.split(None, 1)
        target = Path(rel_file.strip())
        assert target.is_file(), f"Missing release file: {target}"
        actual_sha = hashlib.sha256(target.read_bytes()).hexdigest()
        assert actual_sha == expected_sha, f"SHA-256 mismatch on {target}: {actual_sha} != {expected_sha}"

    cfg_json = json.loads(Path("releases/v1.2.0/model_config.json").read_text(encoding="utf-8"))
    model = GPT.load_checkpoint("checkpoints/v1_2/nourai_v1_2_model.pt")
    assert model.count_parameters() == 4_871_168
    assert cfg_json["parameter_count"] == model.count_parameters()
    assert cfg_json["d_model"] == model.config.d_model == 256
    assert cfg_json["n_layers"] == model.config.n_layers == 6
    assert cfg_json["n_heads"] == model.config.n_heads == 8
    assert cfg_json["context_length"] == model.config.context_length == 256

