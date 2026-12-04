"""JEBREX AI v2.0.1 — Authoritative 14-Table PostgreSQL 16 Schema (SQLAlchemy 2.0 ORM).

Covers:
1. users                  — Independent user accounts + single-claim welcome_grant_at
2. auth_sessions          — SHA-256 hashed opaque session cookies (__Host-jebrex_sid)
3. wallets                — BIGINT micro_credits with chk_wallet_conservation law
4. credit_reservations    — Two-phase atomic hold state machine (RESERVED -> SETTLED|RELEASED|EXPIRED)
5. credit_transactions    — Immutable append-only ledger + uq_one_welcome_grant_per_user + uq_one_debit_per_reservation
6. credit_vouchers        — Admin-managed & revocable top-up vouchers (SHA-256 hashed codes)
7. voucher_redemptions    — Atomic idempotent voucher redemption records
8. payment_intents        — Gateway-agnostic payment intents (Moyasar / Tap / Stripe decoupled from ledger)
9. subscriptions          — Future/recurring plan entitlements & concurrency caps
10. ai_models             — Self-hosted model catalog, pricing in micro_credits, and Arabic fertility weight
11. conversations         — User chat threads with Keyset pagination index
12. messages              — Conversation turns linked to credit_reservations
13. model_usage           — Per-message token, latency, TTFT, and GPU worker telemetry
14. audit_logs            — Immutable security, voucher, and financial audit trail
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
import uuid

from sqlalchemy import (
    BigInteger,
    Boolean,
    CHAR,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


MAX_SAFE_MICRO_CREDITS = 1_000_000_000_000_000  # 1 billion credits in micro_credits


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    email_normalized: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'user'"))
    permissions: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'ACTIVE'"))
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    welcome_grant_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("length(btrim(email)) >= 5", name="users_email_nonempty"),
        CheckConstraint("email_normalized = lower(btrim(email))", name="users_email_normalized_match"),
        CheckConstraint("role IN ('user', 'admin')", name="users_role_valid"),
        CheckConstraint("status IN ('ACTIVE', 'SUSPENDED', 'DELETED')", name="users_status_valid"),
        CheckConstraint(
            "welcome_grant_at IS NULL OR email_verified_at IS NOT NULL",
            name="users_welcome_requires_verified_email",
        ),
        Index("idx_users_status_created", "status", text("created_at DESC")),
    )


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    sid_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False, unique=True)
    ip_hmac: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    ua_hash: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    idle_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        CheckConstraint("expires_at > created_at", name="auth_sessions_expiry_valid"),
        Index(
            "idx_auth_sessions_user_active",
            "user_id",
            text("expires_at DESC"),
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )


class Wallet(Base):
    __tablename__ = "wallets"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
    )
    available_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    reserved_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    lifetime_credited_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    lifetime_refunded_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    lifetime_debited_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    is_frozen: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint(
            f"available_micro >= 0 AND available_micro <= {MAX_SAFE_MICRO_CREDITS}",
            name="wallets_available_bounds",
        ),
        CheckConstraint(
            f"reserved_micro >= 0 AND reserved_micro <= {MAX_SAFE_MICRO_CREDITS}",
            name="wallets_reserved_bounds",
        ),
        CheckConstraint(
            "lifetime_credited_micro >= 0 AND lifetime_refunded_micro >= 0 AND lifetime_debited_micro >= 0",
            name="wallets_lifetime_non_negative",
        ),
        CheckConstraint(
            "available_micro + reserved_micro = lifetime_credited_micro + lifetime_refunded_micro - lifetime_debited_micro",
            name="wallet_conservation",
        ),
    )


class AIModel(Base):
    __tablename__ = "ai_models"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    engine_type: Mapped[str] = mapped_column(String(24), nullable=False, server_default=text("'sglang'"))
    parameter_count: Mapped[int] = mapped_column(BigInteger, nullable=False)
    vocab_size: Mapped[int] = mapped_column(Integer, nullable=False)
    context_length: Mapped[int] = mapped_column(Integer, nullable=False)
    max_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    input_micro_per_1k: Mapped[int] = mapped_column(BigInteger, nullable=False)
    output_micro_per_1k: Mapped[int] = mapped_column(BigInteger, nullable=False)
    min_reserve_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("1000"))
    arabic_token_weight: Mapped[Decimal] = mapped_column(
        Numeric(4, 3), nullable=False, server_default=text("1.000")
    )
    weights_sha256: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("engine_type IN ('sglang', 'vllm', 'custom_pytorch')", name="ai_models_engine_valid"),
        CheckConstraint("parameter_count > 0 AND vocab_size > 0", name="ai_models_params_positive"),
        CheckConstraint(
            "context_length > 0 AND max_output_tokens > 0 AND max_output_tokens <= context_length",
            name="ai_models_ctx_bounds",
        ),
        CheckConstraint(
            "input_micro_per_1k >= 0 AND output_micro_per_1k >= 0 AND min_reserve_micro >= 0",
            name="ai_models_pricing_non_negative",
        ),
        CheckConstraint(
            "arabic_token_weight > 0.100 AND arabic_token_weight <= 1.000",
            name="ai_models_arabic_weight_bounds",
        ),
        Index(
            "uq_ai_models_single_default",
            "is_default",
            unique=True,
            postgresql_where=text("is_default = true"),
        ),
        Index("idx_ai_models_active", "is_active", "slug"),
    )


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    ai_model_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_models.id", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, server_default=text("'محادثة جديدة'"))
    system_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    message_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    last_message_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("message_count >= 0", name="conversations_msg_count_non_negative"),
        CheckConstraint(
            "system_prompt IS NULL OR length(system_prompt) <= 8000",
            name="conversations_sys_prompt_len",
        ),
        Index(
            "idx_conversations_user_recent",
            "user_id",
            text("last_message_at DESC"),
            text("id DESC"),
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )


class CreditReservation(Base):
    __tablename__ = "credit_reservations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wallets.user_id", ondelete="RESTRICT"), nullable=False
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False
    )
    ai_model_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_models.id", ondelete="RESTRICT"), nullable=False
    )
    stream_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, unique=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'RESERVED'"))
    reserved_micro: Mapped[int] = mapped_column(BigInteger, nullable=False)
    settled_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    max_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    actual_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    failure_reason: Mapped[str | None] = mapped_column(String(120), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_reservation_user_idemp"),
        CheckConstraint(
            "status IN ('RESERVED', 'SETTLED', 'RELEASED', 'EXPIRED')",
            name="reservation_status_valid",
        ),
        CheckConstraint("reserved_micro > 0", name="reservation_amount_positive"),
        CheckConstraint(
            "settled_micro >= 0 AND settled_micro <= reserved_micro",
            name="reservation_settled_bounds",
        ),
        CheckConstraint(
            "prompt_tokens >= 0 AND max_output_tokens > 0 AND max_output_tokens <= 8192 AND actual_output_tokens >= 0",
            name="reservation_tokens_bounds",
        ),
        CheckConstraint(
            "(status = 'RESERVED' AND settled_micro = 0 AND finalized_at IS NULL) OR "
            "(status = 'SETTLED'  AND settled_micro > 0 AND finalized_at IS NOT NULL) OR "
            "(status = 'RELEASED' AND settled_micro = 0 AND finalized_at IS NOT NULL) OR "
            "(status = 'EXPIRED'  AND settled_micro >= 0 AND finalized_at IS NOT NULL)",
            name="reservation_state_invariants",
        ),
        Index(
            "idx_reservations_active_user",
            "user_id",
            postgresql_where=text("status = 'RESERVED'"),
        ),
        Index(
            "idx_reservations_reaper",
            "expires_at",
            postgresql_where=text("status = 'RESERVED'"),
        ),
    )


class Subscription(Base):
    __tablename__ = "subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    plan_code: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    monthly_grant_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    max_concurrent_streams: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("2"))
    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    current_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    canceled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint(
            "status IN ('TRIALING', 'ACTIVE', 'PAST_DUE', 'CANCELED', 'EXPIRED')",
            name="subscriptions_status_valid",
        ),
        CheckConstraint("current_period_end > current_period_start", name="subscriptions_period_valid"),
        CheckConstraint(
            "monthly_grant_micro >= 0 AND max_concurrent_streams BETWEEN 1 AND 20",
            name="subscriptions_grants_valid",
        ),
        Index(
            "uq_subscriptions_one_active_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("status IN ('TRIALING', 'ACTIVE', 'PAST_DUE')"),
        ),
    )


class PaymentIntent(Base):
    """Gateway-agnostic top-up payment tracking (Moyasar, Tap, Stripe, etc. decoupled from Wallet Ledger)."""

    __tablename__ = "payment_intents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    country_code: Mapped[str] = mapped_column(CHAR(2), nullable=False)
    currency_code: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    credits_micro: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'CREATED'"))
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    provider_metadata: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    webhook_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("amount_minor > 0 AND credits_micro > 0", name="payment_intents_positive_amounts"),
        CheckConstraint(
            "status IN ('CREATED', 'AUTHORIZED', 'CAPTURED', 'FAILED', 'CANCELED', 'REFUNDED')",
            name="payment_intents_status_valid",
        ),
        UniqueConstraint("provider_code", "provider_reference", name="uq_payment_provider_ref"),
        Index("idx_payment_intents_user_created", "user_id", text("created_at DESC")),
    )


class CreditVoucher(Base):
    """Admin-managed and revocable credit top-up vouchers (codes stored as SHA-256 hashes only)."""

    __tablename__ = "credit_vouchers"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False, unique=True)
    code_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    credit_amount_micro: Mapped[int] = mapped_column(BigInteger, nullable=False)
    max_redemptions: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    redeemed_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'ACTIVE'"))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    revoked_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("credit_amount_micro > 0", name="credit_vouchers_amount_positive"),
        CheckConstraint(
            "max_redemptions >= 1 AND redeemed_count >= 0 AND redeemed_count <= max_redemptions",
            name="credit_vouchers_redemption_bounds",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'REVOKED', 'EXHAUSTED', 'EXPIRED')",
            name="credit_vouchers_status_valid",
        ),
        CheckConstraint(
            "(status <> 'REVOKED') OR (revoked_by_user_id IS NOT NULL AND revoked_at IS NOT NULL)",
            name="credit_vouchers_revocation_audit",
        ),
    )


class CreditTransaction(Base):
    """Strictly immutable append-only BIGINT micro_credits ledger."""

    __tablename__ = "credit_transactions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wallets.user_id", ondelete="RESTRICT"), nullable=False
    )
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("credit_reservations.id", ondelete="RESTRICT"), nullable=True
    )
    subscription_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("subscriptions.id", ondelete="RESTRICT"), nullable=True
    )
    payment_intent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payment_intents.id", ondelete="RESTRICT"), nullable=True
    )
    voucher_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("credit_vouchers.id", ondelete="RESTRICT"), nullable=True
    )
    parent_tx_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("credit_transactions.id", ondelete="RESTRICT"), nullable=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    direction: Mapped[str] = mapped_column(String(6), nullable=False)
    tx_type: Mapped[str] = mapped_column(String(32), nullable=False)
    amount_micro: Mapped[int] = mapped_column(BigInteger, nullable=False)
    balance_after_micro: Mapped[int] = mapped_column(BigInteger, nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    tx_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_tx_user_idempotency"),
        CheckConstraint("direction IN ('CREDIT', 'DEBIT')", name="credit_tx_direction_valid"),
        CheckConstraint(
            "tx_type IN ("
            "'WELCOME_GRANT', 'VOUCHER_GRANT', 'TOPUP_CREDIT', 'SUBSCRIPTION_GRANT', "
            "'SETTLEMENT_DEBIT', 'EXPIRED_PARTIAL_DEBIT', 'REFUND_CREDIT', 'ADMIN_CLAWBACK_DEBIT'"
            ")",
            name="credit_tx_type_valid",
        ),
        CheckConstraint("amount_micro > 0 AND balance_after_micro >= 0", name="credit_tx_amounts_valid"),
        CheckConstraint(
            "(direction = 'CREDIT' AND tx_type IN ('WELCOME_GRANT', 'VOUCHER_GRANT', 'TOPUP_CREDIT', 'SUBSCRIPTION_GRANT', 'REFUND_CREDIT')) OR "
            "(direction = 'DEBIT'  AND tx_type IN ('SETTLEMENT_DEBIT', 'EXPIRED_PARTIAL_DEBIT', 'ADMIN_CLAWBACK_DEBIT'))",
            name="credit_tx_direction_type_match",
        ),
        CheckConstraint(
            "(tx_type <> 'REFUND_CREDIT') OR (parent_tx_id IS NOT NULL AND direction = 'CREDIT')",
            name="credit_tx_refund_requires_parent",
        ),
        CheckConstraint(
            "(tx_type NOT IN ('SETTLEMENT_DEBIT', 'EXPIRED_PARTIAL_DEBIT')) OR (reservation_id IS NOT NULL)",
            name="credit_tx_settlement_requires_reservation",
        ),
        CheckConstraint(
            "(tx_type <> 'VOUCHER_GRANT') OR (voucher_id IS NOT NULL)",
            name="credit_tx_voucher_requires_ref",
        ),
        # Hard DB guarantee: Welcome grant can NEVER be issued twice to the same user
        Index(
            "uq_one_welcome_grant_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("tx_type = 'WELCOME_GRANT'"),
        ),
        # Hard DB guarantee: A reservation can NEVER be debited more than once
        Index(
            "uq_one_debit_per_reservation",
            "reservation_id",
            unique=True,
            postgresql_where=text("tx_type IN ('SETTLEMENT_DEBIT', 'EXPIRED_PARTIAL_DEBIT')"),
        ),
        Index("idx_credit_tx_user_created", "user_id", text("created_at DESC"), text("id DESC")),
    )


class VoucherRedemption(Base):
    __tablename__ = "voucher_redemptions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    voucher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("credit_vouchers.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    credit_transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("credit_transactions.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    redeemed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("voucher_id", "user_id", name="uq_voucher_once_per_user"),
        UniqueConstraint("user_id", "idempotency_key", name="uq_voucher_redemption_idemp"),
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    parent_message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    ai_model_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_models.id", ondelete="RESTRICT"), nullable=True
    )
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("credit_reservations.id", ondelete="RESTRICT"), nullable=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'COMPLETED'"))
    content: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    finish_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("conversation_id", "idempotency_key", name="uq_messages_conv_idemp"),
        CheckConstraint("role IN ('system', 'user', 'assistant')", name="messages_role_valid"),
        CheckConstraint(
            "status IN ('STREAMING', 'COMPLETED', 'PARTIAL_STOPPED', 'FAILED')",
            name="messages_status_valid",
        ),
        CheckConstraint("prompt_tokens >= 0 AND completion_tokens >= 0", name="messages_tokens_non_negative"),
        Index("idx_messages_conversation_order", "conversation_id", text("created_at ASC"), text("id ASC")),
    )


class ModelUsage(Base):
    __tablename__ = "model_usage"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False
    )
    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("messages.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    ai_model_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_models.id", ondelete="RESTRICT"), nullable=False
    )
    reservation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("credit_reservations.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    settled_micro: Mapped[int] = mapped_column(BigInteger, nullable=False)
    queue_wait_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    ttft_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    tokens_per_second: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    worker_node: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint(
            "prompt_tokens >= 0 AND completion_tokens >= 0 AND settled_micro >= 0 "
            "AND queue_wait_ms >= 0 AND total_latency_ms >= 0 AND (ttft_ms IS NULL OR ttft_ms >= 0)",
            name="model_usage_metrics_non_negative",
        ),
        CheckConstraint(
            "status IN ('COMPLETED', 'PARTIAL_STOPPED', 'FAILED')",
            name="model_usage_status_valid",
        ),
        Index("idx_model_usage_model_created", "ai_model_id", text("created_at DESC")),
        Index("idx_model_usage_user_created", "user_id", text("created_at DESC")),
    )


class AuditLog(Base):
    """Strictly immutable append-only security, voucher, and administrative audit log."""

    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_role: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'system'"))
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    target_type: Mapped[str] = mapped_column(String(40), nullable=False)
    target_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    ip_hmac: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    ua_hash: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    log_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("length(btrim(action)) > 0", name="audit_logs_action_nonempty"),
        Index("idx_audit_logs_created_brin", "created_at", postgresql_using="brin"),
        Index("idx_audit_logs_target", "target_type", "target_id", text("created_at DESC")),
    )
