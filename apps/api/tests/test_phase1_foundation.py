"""Phase 1 Verification Suite — Schema, Alembic PostgreSQL DDL, Environment Isolation, Billing Math, Vouchers, and Gateway Auth."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
import subprocess
import sys
import uuid

import httpx
import pytest

from jebrex_api.core.config import Settings
from jebrex_api.db import models  # noqa: F401
from jebrex_api.db.base import Base
from jebrex_api.main import create_app
from jebrex_api.modules.billing.math import (
    ceil_token_cost_micro,
    compute_settlement_micro,
    compute_worst_case_reserve_micro,
)
from jebrex_api.modules.billing.payment_gateways import validate_gateway_for_market
from jebrex_api.modules.billing.vouchers import generate_voucher_code, hash_voucher_code
from jebrex_gateway.protocol import sign_gateway_request, verify_gateway_request


EXPECTED_TABLES = {
    "users",
    "auth_sessions",
    "wallets",
    "ai_models",
    "conversations",
    "credit_reservations",
    "subscriptions",
    "payment_intents",
    "credit_vouchers",
    "credit_transactions",
    "voucher_redemptions",
    "messages",
    "model_usage",
    "audit_logs",
}


def test_all_14_sqlalchemy_tables_and_financial_constraints_registered():
    registered = set(Base.metadata.tables.keys())
    assert registered == EXPECTED_TABLES

    wallets_tbl = Base.metadata.tables["wallets"]
    wallet_ck_names = {c.name for c in wallets_tbl.constraints if c.name}
    assert any("wallet_conservation" in n for n in wallet_ck_names)

    tx_tbl = Base.metadata.tables["credit_transactions"]
    tx_index_names = {idx.name for idx in tx_tbl.indexes}
    assert "uq_one_welcome_grant_per_user" in tx_index_names
    assert "uq_one_debit_per_reservation" in tx_index_names

    # Ensure financial foreign keys enforce ON DELETE RESTRICT
    for fk in tx_tbl.foreign_keys:
        assert fk.ondelete == "RESTRICT"


def test_alembic_offline_postgresql_ddl_compiles_cleanly_with_immutability_triggers():
    api_dir = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=str(api_dir),
        capture_output=True,
        text=True,
        check=True,
    )
    ddl = proc.stdout
    for tbl in EXPECTED_TABLES:
        assert f"CREATE TABLE {tbl}" in ddl
    assert "CREATE UNIQUE INDEX uq_one_welcome_grant_per_user" in ddl
    assert "CREATE UNIQUE INDEX uq_one_debit_per_reservation" in ddl
    assert "CREATE TRIGGER trg_immutable_credit_transactions" in ddl
    assert "CREATE TRIGGER trg_immutable_audit_logs" in ddl
    assert "CREATE TRIGGER trg_reservation_terminal_guard" in ddl


def test_dev_prod_environment_isolation_guardrails():
    # 1. Real customer data flag strictly blocked in development/test
    with pytest.raises(ValueError, match="Real customer data is strictly prohibited"):
        Settings(app_env="development", allow_real_customer_data=True)

    # 2. Remote/production DB URL blocked when APP_ENV=development
    with pytest.raises(ValueError, match="Non-local database host"):
        Settings(
            app_env="development",
            database_url="postgresql+asyncpg://prod_user:pw@prod-db.jebrex.internal:5432/jebrex_prod",
        )

    # 3. Default dev_only secrets blocked in production
    with pytest.raises(ValueError, match="Default csrf_hmac_secret is forbidden in production"):
        Settings(
            app_env="production",
            database_url="postgresql+asyncpg://prod_user:pw@prod-db.jebrex.internal:5432/jebrex_prod",
        )


def test_bigint_micro_credits_ceiling_math_and_zero_fault_settlement():
    # Micro-request exploit defeated: even 1 token at 1,000,000 micro/1k costs >= 1000 micro (never 0)
    assert ceil_token_cost_micro(1, 1_000_000) == 1_000
    assert ceil_token_cost_micro(1, 1) == 1
    assert ceil_token_cost_micro(0, 1_000_000) == 0

    # Arabic fertility normalization weight reduces effective cost fairly
    en_cost = ceil_token_cost_micro(1000, 1_000_000, language_weight=Decimal("1.000"))
    ar_cost = ceil_token_cost_micro(1000, 1_000_000, language_weight=Decimal("0.800"))
    assert en_cost == 1_000_000
    assert ar_cost == 800_000

    # Conservation law holds across normal settlement AND 5xx Zero-Fault Billing
    reserved = compute_worst_case_reserve_micro(
        prompt_tokens=1000,
        max_output_tokens=400,
        input_micro_per_1k=1_000_000,
        output_micro_per_1k=3_000_000,
    )
    assert reserved == 2_200_000  # 1.0 Credit in + 1.2 Credits max out

    settled_ok, refunded_ok = compute_settlement_micro(
        reserved_micro=reserved,
        prompt_tokens=1000,
        actual_output_tokens=150,
        input_micro_per_1k=1_000_000,
        output_micro_per_1k=3_000_000,
        server_fault=False,
    )
    assert settled_ok == 1_450_000
    assert settled_ok + refunded_ok == reserved

    settled_5xx, refunded_5xx = compute_settlement_micro(
        reserved_micro=reserved,
        prompt_tokens=1000,
        actual_output_tokens=150,
        input_micro_per_1k=1_000_000,
        output_micro_per_1k=3_000_000,
        server_fault=True,
    )
    assert settled_5xx == 0
    assert refunded_5xx == reserved


def test_payment_gateway_country_currency_verification_moyasar_and_tap():
    moyasar_sa = validate_gateway_for_market("moyasar", country_code="SA", currency_code="SAR")
    assert moyasar_sa.supports_mada is True
    assert moyasar_sa.supports_apple_pay is True

    tap_sa = validate_gateway_for_market("tap", country_code="SA", currency_code="SAR")
    assert tap_sa.supports_mada is True

    # Unsupported country/currency combinations fail closed before PaymentIntent creation
    with pytest.raises(ValueError, match="not verified for merchant country"):
        validate_gateway_for_market("moyasar", country_code="FR", currency_code="SAR")

    with pytest.raises(ValueError, match="does not support settlement/presentment currency"):
        validate_gateway_for_market("tap", country_code="SA", currency_code="JPY")


def test_voucher_hashing_and_gateway_hmac_nonce_replay_guard():
    plain, sha, hint = generate_voucher_code("JBX")
    assert plain.startswith("JBX-")
    assert hint.endswith("-****")
    assert hash_voucher_code(plain.lower().replace("-", " ")) == sha

    secret = "super_secret_internal_gateway_hmac_key_32bytes"
    seen: set[str] = set()
    nonce = uuid.uuid4().hex
    res_id = str(uuid.uuid4())
    body = b'{"model":"jebrex-flash","messages":[{"role":"user","content":"hello"}]}'
    sig = sign_gateway_request(secret=secret, timestamp=1700000000, nonce=nonce, reservation_id=res_id, raw_body=body)

    # 1. Valid request within 30s skew window succeeds
    assert verify_gateway_request(
        secret=secret,
        timestamp=1700000000,
        nonce=nonce,
        reservation_id=res_id,
        raw_body=body,
        signature=sig,
        seen_nonces=seen,
        now_ts=1700000015,
    ) is True

    # 2. Exact replay with same nonce must fail
    assert verify_gateway_request(
        secret=secret,
        timestamp=1700000000,
        nonce=nonce,
        reservation_id=res_id,
        raw_body=body,
        signature=sig,
        seen_nonces=seen,
        now_ts=1700000016,
    ) is False

    # 3. Tampered timestamp header (fresh nonce) must fail HMAC verification
    nonce_tamper = uuid.uuid4().hex
    sig_tamper = sign_gateway_request(
        secret=secret, timestamp=1700000000, nonce=nonce_tamper, reservation_id=res_id, raw_body=body
    )
    assert verify_gateway_request(
        secret=secret,
        timestamp=1700000010,
        nonce=nonce_tamper,
        reservation_id=res_id,
        raw_body=body,
        signature=sig_tamper,
        seen_nonces=seen,
        now_ts=1700000015,
    ) is False

    # 4. Stale request beyond 30s skew window must fail closed
    nonce_stale = uuid.uuid4().hex
    sig_stale = sign_gateway_request(
        secret=secret, timestamp=1700000000, nonce=nonce_stale, reservation_id=res_id, raw_body=body
    )
    assert verify_gateway_request(
        secret=secret,
        timestamp=1700000000,
        nonce=nonce_stale,
        reservation_id=res_id,
        raw_body=body,
        signature=sig_stale,
        seen_nonces=seen,
        now_ts=1700000045,
    ) is False


async def test_fastapi_monolith_health_strict_cors_and_error_contract():
    app = create_app(Settings(app_env="test"))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        res = await client.get("/api/v1/health", headers={"Origin": "http://localhost.evil.com"})
        assert res.status_code == 200
        assert res.headers["Access-Control-Allow-Origin"] == "http://localhost:3000"
        payload = res.json()
        assert payload["platform"] == "JEBREX AI"
        assert payload["ledger_unit"] == "micro_credits_bigint"
        assert payload["data_classification"] == "SYNTHETIC_DEV_ONLY"

        # Allowed origin gets reflected cleanly
        res_ok = await client.get("/api/v1/health", headers={"Origin": "http://127.0.0.1:3000"})
        assert res_ok.headers["Access-Control-Allow-Origin"] == "http://127.0.0.1:3000"
