"""Synthetic Development Seed Script — STRICTLY PROHIBITS REAL CUSTOMER DATA.

Seeds local PostgreSQL 16 (`jebrex_dev`) with:
1. Self-hosted AI model catalog (`jebrex-flash`, `jebrex-pro`, `jebrex-nano-lab`)
2. Synthetic local admin (`admin.synthetic@jebrex.local`) with voucher RBAC permissions
3. Synthetic verified local test user (`user.synthetic@jebrex.local`) + one-time Welcome Grant (75 Credits)
4. Synthetic revocable test voucher (`JBX-DEVTEST-2026-SYNTH`) + immutable audit log
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import uuid

from sqlalchemy import select

from jebrex_api.core.config import Settings
from jebrex_api.core.database import build_async_engine, build_session_factory
from jebrex_api.db.models import (
    AIModel,
    AuditLog,
    CreditTransaction,
    CreditVoucher,
    User,
    Wallet,
)
from jebrex_api.modules.billing.vouchers import hash_voucher_code


SYNTHETIC_VOUCHER_PLAINTEXT = "JBX-DEVTEST-2026-SYNTH"


async def seed_synthetic_dev_data() -> None:
    settings = Settings()
    if settings.app_env != "development" or settings.allow_real_customer_data:
        raise RuntimeError(
            "ABORTED: seed_dev_synthetic.py may ONLY run when APP_ENV=development and ALLOW_REAL_CUSTOMER_DATA=false."
        )
    if settings.data_classification != "SYNTHETIC_DEV_ONLY":
        raise RuntimeError(
            f"ABORTED: Expected DATA_CLASSIFICATION=SYNTHETIC_DEV_ONLY, got '{settings.data_classification}'."
        )

    engine = build_async_engine(settings)
    session_factory = build_session_factory(engine)

    try:
        async with session_factory() as session:
            async with session.begin():
                # 1. Seed Self-Hosted AI Models Catalog
                catalog = [
                    {
                        "slug": "jebrex-flash",
                        "display_name": "JEBREX Flash 14B (Self-Hosted SGLang FP8)",
                        "engine_type": "sglang",
                        "parameter_count": 14_700_000_000,
                        "vocab_size": 152_064,
                        "context_length": 32_768,
                        "max_output_tokens": 4_096,
                        "input_micro_per_1k": 800_000,
                        "output_micro_per_1k": 2_400_000,
                        "min_reserve_micro": 1_000,
                        "arabic_token_weight": Decimal("0.800"),
                        "is_active": True,
                        "is_default": True,
                    },
                    {
                        "slug": "jebrex-pro",
                        "display_name": "JEBREX Pro 32B (Self-Hosted SGLang AWQ)",
                        "engine_type": "sglang",
                        "parameter_count": 32_500_000_000,
                        "vocab_size": 152_064,
                        "context_length": 32_768,
                        "max_output_tokens": 4_096,
                        "input_micro_per_1k": 2_000_000,
                        "output_micro_per_1k": 6_000_000,
                        "min_reserve_micro": 2_500,
                        "arabic_token_weight": Decimal("0.800"),
                        "is_active": True,
                        "is_default": False,
                    },
                    {
                        "slug": "jebrex-nano-lab",
                        "display_name": "JEBREX Nano R&D (Custom PyTorch Pre-LN)",
                        "engine_type": "custom_pytorch",
                        "parameter_count": 25_600_000,
                        "vocab_size": 256,
                        "context_length": 2_048,
                        "max_output_tokens": 512,
                        "input_micro_per_1k": 100_000,
                        "output_micro_per_1k": 300_000,
                        "min_reserve_micro": 500,
                        "arabic_token_weight": Decimal("1.000"),
                        "is_active": True,
                        "is_default": False,
                    },
                ]
                for item in catalog:
                    existing_model = await session.scalar(select(AIModel).where(AIModel.slug == item["slug"]))
                    if existing_model is None:
                        session.add(AIModel(**item))

                # 2. Seed Synthetic Admin User
                admin_email = "admin.synthetic@jebrex.local"
                admin = await session.scalar(select(User).where(User.email_normalized == admin_email))
                now = datetime.now(UTC)
                if admin is None:
                    admin = User(
                        id=uuid.uuid4(),
                        email=admin_email,
                        email_normalized=admin_email,
                        display_name="Synthetic Dev Admin",
                        role="admin",
                        permissions=["vouchers:create", "vouchers:revoke", "ledger:read"],
                        status="ACTIVE",
                        email_verified_at=now,
                    )
                    session.add(admin)
                    await session.flush()
                    session.add(Wallet(user_id=admin.id))

                # 3. Seed Synthetic Verified User + Single Welcome Grant (75 Credits ~= 30 messages)
                user_email = "user.synthetic@jebrex.local"
                dev_user = await session.scalar(select(User).where(User.email_normalized == user_email))
                if dev_user is None:
                    grant_micro = settings.welcome_grant_micro_credits
                    dev_user = User(
                        id=uuid.uuid4(),
                        email=user_email,
                        email_normalized=user_email,
                        display_name="Synthetic Dev Tester",
                        role="user",
                        permissions=[],
                        status="ACTIVE",
                        email_verified_at=now,
                        welcome_grant_at=now,
                    )
                    session.add(dev_user)
                    await session.flush()
                    session.add(
                        Wallet(
                            user_id=dev_user.id,
                            available_micro=grant_micro,
                            reserved_micro=0,
                            lifetime_credited_micro=grant_micro,
                            lifetime_refunded_micro=0,
                            lifetime_debited_micro=0,
                        )
                    )
                    await session.flush()
                    session.add(
                        CreditTransaction(
                            user_id=dev_user.id,
                            idempotency_key=f"seed-welcome-grant:{dev_user.id}",
                            direction="CREDIT",
                            tx_type="WELCOME_GRANT",
                            amount_micro=grant_micro,
                            balance_after_micro=grant_micro,
                            description="منحة ترحيبية تجريبية بعد توثيق البريد (~30 رسالة)",
                            tx_metadata={"synthetic_seed": True},
                        )
                    )

                # 4. Seed Synthetic Top-Up Voucher (SHA-256 hashed only)
                voucher_hash = hash_voucher_code(SYNTHETIC_VOUCHER_PLAINTEXT)
                existing_voucher = await session.scalar(
                    select(CreditVoucher).where(CreditVoucher.code_hash == voucher_hash)
                )
                if existing_voucher is None:
                    voucher = CreditVoucher(
                        id=uuid.uuid4(),
                        code_hash=voucher_hash,
                        code_prefix="JBX-DEVT-****",
                        description="قسيمة شحن تطويرية اصطناعية (50 رصيداً)",
                        credit_amount_micro=50_000_000,
                        max_redemptions=5,
                        redeemed_count=0,
                        status="ACTIVE",
                        expires_at=now + timedelta(days=90),
                        created_by_user_id=admin.id,
                    )
                    session.add(voucher)
                    await session.flush()
                    session.add(
                        AuditLog(
                            actor_user_id=admin.id,
                            actor_role="admin",
                            action="voucher.created.synthetic_seed",
                            target_type="credit_voucher",
                            target_id=str(voucher.id),
                            request_id=f"seed-{uuid.uuid4().hex[:12]}",
                            log_metadata={"code_prefix": voucher.code_prefix, "credit_amount_micro": 50_000_000},
                        )
                    )
        print("Synthetic development seed completed cleanly (SYNTHETIC_DEV_ONLY).")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed_synthetic_dev_data())
