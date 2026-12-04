"""Live PostgreSQL 16 Integration & 50-Way Concurrency Verification Suite.

Requires Docker Desktop (`docker compose up -d`) running local `postgres:16-alpine` on 127.0.0.1:5432.
Never mocks PostgreSQL — skips explicitly when live PostgreSQL 16 is unreachable on the host.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import os
from pathlib import Path
import socket
import subprocess
import sys
import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from jebrex_api.db.models import (
    AIModel,
    AuditLog,
    Conversation,
    CreditReservation,
    CreditTransaction,
    CreditVoucher,
    User,
    Wallet,
)
from jebrex_api.modules.billing.vouchers import generate_voucher_code


LIVE_TEST_DB_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://jebrex_dev:jebrex_local_dev_only_pw@127.0.0.1:5432/jebrex_test",
)


def _is_local_postgres_reachable() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 5432), timeout=0.75):
            return True
    except OSError:
        return False


pytestmark = pytest.mark.skipif(
    not _is_local_postgres_reachable(),
    reason="Live PostgreSQL 16 (127.0.0.1:5432) is not running. Start Docker Desktop and run 'docker compose up -d'.",
)


@pytest.fixture(scope="module")
def migrated_test_db() -> str:
    api_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["APP_ENV"] = "test"
    env["DATABASE_URL"] = LIVE_TEST_DB_URL
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(api_dir),
        env=env,
        check=True,
    )
    return LIVE_TEST_DB_URL


async def test_live_pg16_immutability_triggers_welcome_grant_uniqueness_and_voucher_revocation(
    migrated_test_db: str,
) -> None:
    engine = create_async_engine(migrated_test_db, pool_size=5, max_overflow=5)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC)

    try:
        user_id = uuid.uuid4()
        email = f"welcome-{user_id.hex[:10]}@jebrex.local"

        # 1. Welcome grant BEFORE email verification must be rejected by users_welcome_requires_verified_email
        async with session_factory() as s1:
            with pytest.raises(IntegrityError):
                async with s1.begin():
                    s1.add(
                        User(
                            id=uuid.uuid4(),
                            email=f"unverified-{user_id.hex[:8]}@jebrex.local",
                            email_normalized=f"unverified-{user_id.hex[:8]}@jebrex.local",
                            display_name="Unverified User",
                            email_verified_at=None,
                            welcome_grant_at=now,
                        )
                    )

        # 2. Verified user receives single Welcome Grant (75,000,000 micro_credits)
        tx_id = uuid.uuid4()
        audit_id = uuid.uuid4()
        async with session_factory() as s2:
            async with s2.begin():
                s2.add(
                    User(
                        id=user_id,
                        email=email,
                        email_normalized=email,
                        display_name="Verified Synthetic User",
                        role="admin",
                        email_verified_at=now,
                        welcome_grant_at=now,
                    )
                )
                await s2.flush()
                s2.add(
                    Wallet(
                        user_id=user_id,
                        available_micro=75_000_000,
                        reserved_micro=0,
                        lifetime_credited_micro=75_000_000,
                    )
                )
                await s2.flush()
                s2.add(
                    CreditTransaction(
                        id=tx_id,
                        user_id=user_id,
                        idempotency_key=f"welcome:{user_id}:1",
                        direction="CREDIT",
                        tx_type="WELCOME_GRANT",
                        amount_micro=75_000_000,
                        balance_after_micro=75_000_000,
                        description="Welcome grant",
                    )
                )
                s2.add(
                    AuditLog(
                        id=audit_id,
                        actor_user_id=user_id,
                        actor_role="system",
                        action="wallet.welcome_grant",
                        target_type="wallet",
                        target_id=str(user_id),
                        request_id=uuid.uuid4().hex,
                    )
                )

        # 3. Second WELCOME_GRANT for the same user MUST fail uq_one_welcome_grant_per_user even with new idempotency_key
        async with session_factory() as s3:
            with pytest.raises(IntegrityError):
                async with s3.begin():
                    w = await s3.get(Wallet, user_id, with_for_update=True)
                    assert w is not None
                    w.available_micro += 75_000_000
                    w.lifetime_credited_micro += 75_000_000
                    s3.add(
                        CreditTransaction(
                            user_id=user_id,
                            idempotency_key=f"welcome:{user_id}:retry-bypass",
                            direction="CREDIT",
                            tx_type="WELCOME_GRANT",
                            amount_micro=75_000_000,
                            balance_after_micro=w.available_micro,
                            description="Duplicate welcome grant attempt",
                        )
                    )

        # 4. UPDATE and DELETE on credit_transactions and audit_logs MUST fail immutability triggers
        for stmt in (
            text("UPDATE credit_transactions SET amount_micro = 1 WHERE id = :id"),
            text("DELETE FROM credit_transactions WHERE id = :id"),
        ):
            async with session_factory() as s_imm:
                with pytest.raises(DBAPIError, match="IMMUTABLE_TABLE_VIOLATION"):
                    async with s_imm.begin():
                        await s_imm.execute(stmt, {"id": tx_id})

        async with session_factory() as s_aud:
            with pytest.raises(DBAPIError, match="IMMUTABLE_TABLE_VIOLATION"):
                async with s_aud.begin():
                    await s_aud.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": audit_id})

        # 5. Revoking a voucher without actor/timestamp MUST fail credit_vouchers_revocation_audit
        _, code_sha, hint = generate_voucher_code("JBX")
        async with session_factory() as s_v:
            with pytest.raises(IntegrityError):
                async with s_v.begin():
                    s_v.add(
                        CreditVoucher(
                            code_hash=code_sha,
                            code_prefix=hint,
                            description="Invalid revoked voucher missing actor",
                            credit_amount_micro=10_000_000,
                            status="REVOKED",
                            created_by_user_id=user_id,
                            revoked_by_user_id=None,
                            revoked_at=None,
                        )
                    )
    finally:
        await engine.dispose()


async def test_live_pg16_50_concurrent_wallet_reservations_zero_overdraft(migrated_test_db: str) -> None:
    """50 concurrent workers race on a 75-Credit wallet requesting 10 Credits each -> exactly 7 succeed, 43 fail."""
    engine = create_async_engine(migrated_test_db, pool_size=20, max_overflow=35)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC)

    try:
        user_id = uuid.uuid4()
        model_id = uuid.uuid4()
        conv_id = uuid.uuid4()
        async with session_factory() as setup:
            async with setup.begin():
                setup.add(
                    User(
                        id=user_id,
                        email=f"race50-{user_id.hex[:10]}@jebrex.local",
                        email_normalized=f"race50-{user_id.hex[:10]}@jebrex.local",
                        display_name="Race 50 User",
                        email_verified_at=now,
                    )
                )
                setup.add(
                    AIModel(
                        id=model_id,
                        slug=f"race-model-{model_id.hex[:8]}",
                        display_name="Race Test Model",
                        engine_type="sglang",
                        parameter_count=14_000_000_000,
                        vocab_size=152_064,
                        context_length=8_192,
                        max_output_tokens=1_024,
                        input_micro_per_1k=1_000_000,
                        output_micro_per_1k=3_000_000,
                        arabic_token_weight=Decimal("0.800"),
                        is_default=False,
                    )
                )
                await setup.flush()
                setup.add(
                    Wallet(
                        user_id=user_id,
                        available_micro=75_000_000,
                        reserved_micro=0,
                        lifetime_credited_micro=75_000_000,
                    )
                )
                setup.add(Conversation(id=conv_id, user_id=user_id, ai_model_id=model_id, title="Race Thread"))

        reserve_each = 10_000_000  # 10 Credits

        async def _try_reserve(idx: int) -> bool:
            async with session_factory() as s:
                async with s.begin():
                    wallet = await s.scalar(
                        select(Wallet).where(Wallet.user_id == user_id).with_for_update()
                    )
                    assert wallet is not None
                    if wallet.available_micro < reserve_each:
                        return False
                    wallet.available_micro -= reserve_each
                    wallet.reserved_micro += reserve_each
                    wallet.version += 1
                    s.add(
                        CreditReservation(
                            user_id=user_id,
                            conversation_id=conv_id,
                            ai_model_id=model_id,
                            stream_id=uuid.uuid4(),
                            idempotency_key=f"race-50:{idx}",
                            request_hash="a" * 64,
                            status="RESERVED",
                            reserved_micro=reserve_each,
                            prompt_tokens=500,
                            max_output_tokens=500,
                            expires_at=now + timedelta(minutes=5),
                        )
                    )
                    return True

        outcomes = await asyncio.gather(*(_try_reserve(i) for i in range(50)))
        assert sum(1 for ok in outcomes if ok) == 7
        assert sum(1 for ok in outcomes if not ok) == 43

        async with session_factory() as verify_s:
            final_wallet = await verify_s.get(Wallet, user_id)
            assert final_wallet is not None
            assert final_wallet.available_micro == 5_000_000
            assert final_wallet.reserved_micro == 70_000_000
            assert (
                final_wallet.available_micro + final_wallet.reserved_micro
                == final_wallet.lifetime_credited_micro
                + final_wallet.lifetime_refunded_micro
                - final_wallet.lifetime_debited_micro
            )
    finally:
        await engine.dispose()
