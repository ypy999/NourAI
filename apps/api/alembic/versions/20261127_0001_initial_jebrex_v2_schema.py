"""Initial JEBREX AI v2.0.1 PostgreSQL 16 schema (14 tables + immutability & conservation triggers).

Revision ID: 20261127_0001
Revises: None
Create Date: 2026-11-27T22:35:00Z
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261127_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MAX_SAFE_MICRO = 1_000_000_000_000_000


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto;")

    # PL/pgSQL helper functions for updated_at, append-only ledger/audit, and reservation terminal guard
    op.execute(
        """
        CREATE OR REPLACE FUNCTION set_updated_at_timestamp()
        RETURNS TRIGGER LANGUAGE plpgsql AS $$
        BEGIN
            NEW.updated_at = NOW();
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION enforce_append_only_table()
        RETURNS TRIGGER LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'SECURITY_VIOLATION: Table % is strictly append-only (% prohibited)', TG_TABLE_NAME, TG_OP
                USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION enforce_reservation_terminal_guard()
        RETURNS TRIGGER LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.status IN ('SETTLED', 'RELEASED', 'EXPIRED') THEN
                RAISE EXCEPTION 'STATE_VIOLATION: credit_reservation % is already in terminal state %', OLD.id, OLD.status
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )

    # 1. users
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("email_normalized", sa.String(320), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=True),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("role", sa.String(20), nullable=False, server_default=sa.text("'user'")),
        sa.Column("permissions", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("welcome_grant_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(btrim(email)) >= 5", name="ck_users_users_email_nonempty"),
        sa.CheckConstraint("email_normalized = lower(btrim(email))", name="ck_users_users_email_normalized_match"),
        sa.CheckConstraint("role IN ('user', 'admin')", name="ck_users_users_role_valid"),
        sa.CheckConstraint("status IN ('ACTIVE', 'SUSPENDED', 'DELETED')", name="ck_users_users_status_valid"),
        sa.CheckConstraint(
            "welcome_grant_at IS NULL OR email_verified_at IS NOT NULL",
            name="ck_users_users_welcome_requires_verified_email",
        ),
    )
    op.create_index("idx_users_status_created", "users", ["status", sa.text("created_at DESC")])

    # 2. auth_sessions
    op.create_table(
        "auth_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sid_hash", sa.CHAR(64), nullable=False, unique=True),
        sa.Column("ip_hmac", sa.CHAR(64), nullable=True),
        sa.Column("ua_hash", sa.CHAR(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("idle_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoke_reason", sa.String(64), nullable=True),
        sa.CheckConstraint("expires_at > created_at", name="ck_auth_sessions_auth_sessions_expiry_valid"),
    )
    op.create_index(
        "idx_auth_sessions_user_active",
        "auth_sessions",
        ["user_id", sa.text("expires_at DESC")],
        postgresql_where=sa.text("revoked_at IS NULL"),
    )

    # 3. wallets
    op.create_table(
        "wallets",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("available_micro", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("reserved_micro", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("lifetime_credited_micro", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("lifetime_refunded_micro", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("lifetime_debited_micro", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("is_frozen", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("version", sa.BigInteger(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            f"available_micro >= 0 AND available_micro <= {MAX_SAFE_MICRO}",
            name="ck_wallets_wallets_available_bounds",
        ),
        sa.CheckConstraint(
            f"reserved_micro >= 0 AND reserved_micro <= {MAX_SAFE_MICRO}",
            name="ck_wallets_wallets_reserved_bounds",
        ),
        sa.CheckConstraint(
            "lifetime_credited_micro >= 0 AND lifetime_refunded_micro >= 0 AND lifetime_debited_micro >= 0",
            name="ck_wallets_wallets_lifetime_non_negative",
        ),
        sa.CheckConstraint(
            "available_micro + reserved_micro = lifetime_credited_micro + lifetime_refunded_micro - lifetime_debited_micro",
            name="ck_wallets_wallet_conservation",
        ),
    )

    # 4. ai_models
    op.create_table(
        "ai_models",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("slug", sa.String(64), nullable=False, unique=True),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("engine_type", sa.String(24), nullable=False, server_default=sa.text("'sglang'")),
        sa.Column("parameter_count", sa.BigInteger(), nullable=False),
        sa.Column("vocab_size", sa.Integer(), nullable=False),
        sa.Column("context_length", sa.Integer(), nullable=False),
        sa.Column("max_output_tokens", sa.Integer(), nullable=False),
        sa.Column("input_micro_per_1k", sa.BigInteger(), nullable=False),
        sa.Column("output_micro_per_1k", sa.BigInteger(), nullable=False),
        sa.Column("min_reserve_micro", sa.BigInteger(), nullable=False, server_default=sa.text("1000")),
        sa.Column("arabic_token_weight", sa.Numeric(4, 3), nullable=False, server_default=sa.text("1.000")),
        sa.Column("weights_sha256", sa.CHAR(64), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("engine_type IN ('sglang', 'vllm', 'custom_pytorch')", name="ck_ai_models_ai_models_engine_valid"),
        sa.CheckConstraint("parameter_count > 0 AND vocab_size > 0", name="ck_ai_models_ai_models_params_positive"),
        sa.CheckConstraint(
            "context_length > 0 AND max_output_tokens > 0 AND max_output_tokens <= context_length",
            name="ck_ai_models_ai_models_ctx_bounds",
        ),
        sa.CheckConstraint(
            "input_micro_per_1k >= 0 AND output_micro_per_1k >= 0 AND min_reserve_micro >= 0",
            name="ck_ai_models_ai_models_pricing_non_negative",
        ),
        sa.CheckConstraint(
            "arabic_token_weight > 0.100 AND arabic_token_weight <= 1.000",
            name="ck_ai_models_ai_models_arabic_weight_bounds",
        ),
    )
    op.create_index(
        "uq_ai_models_single_default",
        "ai_models",
        ["is_default"],
        unique=True,
        postgresql_where=sa.text("is_default = true"),
    )
    op.create_index("idx_ai_models_active", "ai_models", ["is_active", "slug"])

    # 5. conversations
    op.create_table(
        "conversations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("ai_model_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("ai_models.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False, server_default=sa.text("'محادثة جديدة'")),
        sa.Column("system_prompt", sa.Text(), nullable=True),
        sa.Column("message_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("message_count >= 0", name="ck_conversations_conversations_msg_count_non_negative"),
        sa.CheckConstraint(
            "system_prompt IS NULL OR length(system_prompt) <= 8000",
            name="ck_conversations_conversations_sys_prompt_len",
        ),
    )
    op.create_index(
        "idx_conversations_user_recent",
        "conversations",
        ["user_id", sa.text("last_message_at DESC"), sa.text("id DESC")],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 6. credit_reservations
    op.create_table(
        "credit_reservations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("wallets.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("ai_model_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("ai_models.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("stream_id", postgresql.UUID(as_uuid=True), nullable=False, unique=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.CHAR(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'RESERVED'")),
        sa.Column("reserved_micro", sa.BigInteger(), nullable=False),
        sa.Column("settled_micro", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("max_output_tokens", sa.Integer(), nullable=False),
        sa.Column("actual_output_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("failure_reason", sa.String(120), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_reservation_user_idemp"),
        sa.CheckConstraint(
            "status IN ('RESERVED', 'SETTLED', 'RELEASED', 'EXPIRED')",
            name="ck_credit_reservations_reservation_status_valid",
        ),
        sa.CheckConstraint("reserved_micro > 0", name="ck_credit_reservations_reservation_amount_positive"),
        sa.CheckConstraint(
            "settled_micro >= 0 AND settled_micro <= reserved_micro",
            name="ck_credit_reservations_reservation_settled_bounds",
        ),
        sa.CheckConstraint(
            "prompt_tokens >= 0 AND max_output_tokens > 0 AND max_output_tokens <= 8192 AND actual_output_tokens >= 0",
            name="ck_credit_reservations_reservation_tokens_bounds",
        ),
        sa.CheckConstraint(
            "(status = 'RESERVED' AND settled_micro = 0 AND finalized_at IS NULL) OR "
            "(status = 'SETTLED'  AND settled_micro > 0 AND finalized_at IS NOT NULL) OR "
            "(status = 'RELEASED' AND settled_micro = 0 AND finalized_at IS NOT NULL) OR "
            "(status = 'EXPIRED'  AND settled_micro >= 0 AND finalized_at IS NOT NULL)",
            name="ck_credit_reservations_reservation_state_invariants",
        ),
    )
    op.create_index(
        "idx_reservations_active_user",
        "credit_reservations",
        ["user_id"],
        postgresql_where=sa.text("status = 'RESERVED'"),
    )
    op.create_index(
        "idx_reservations_reaper",
        "credit_reservations",
        ["expires_at"],
        postgresql_where=sa.text("status = 'RESERVED'"),
    )

    # 7. subscriptions
    op.create_table(
        "subscriptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("plan_code", sa.String(32), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("monthly_grant_micro", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("max_concurrent_streams", sa.SmallInteger(), nullable=False, server_default=sa.text("2")),
        sa.Column("current_period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancel_at_period_end", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("canceled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('TRIALING', 'ACTIVE', 'PAST_DUE', 'CANCELED', 'EXPIRED')",
            name="ck_subscriptions_subscriptions_status_valid",
        ),
        sa.CheckConstraint("current_period_end > current_period_start", name="ck_subscriptions_subscriptions_period_valid"),
        sa.CheckConstraint(
            "monthly_grant_micro >= 0 AND max_concurrent_streams BETWEEN 1 AND 20",
            name="ck_subscriptions_subscriptions_grants_valid",
        ),
    )
    op.create_index(
        "uq_subscriptions_one_active_per_user",
        "subscriptions",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('TRIALING', 'ACTIVE', 'PAST_DUE')"),
    )

    # 8. payment_intents
    op.create_table(
        "payment_intents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("provider_code", sa.String(32), nullable=False),
        sa.Column("provider_reference", sa.String(128), nullable=True),
        sa.Column("country_code", sa.CHAR(2), nullable=False),
        sa.Column("currency_code", sa.CHAR(3), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("credits_micro", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'CREATED'")),
        sa.Column("idempotency_key", sa.String(128), nullable=False, unique=True),
        sa.Column("provider_metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("webhook_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("amount_minor > 0 AND credits_micro > 0", name="ck_payment_intents_payment_intents_positive_amounts"),
        sa.CheckConstraint(
            "status IN ('CREATED', 'AUTHORIZED', 'CAPTURED', 'FAILED', 'CANCELED', 'REFUNDED')",
            name="ck_payment_intents_payment_intents_status_valid",
        ),
        sa.UniqueConstraint("provider_code", "provider_reference", name="uq_payment_provider_ref"),
    )
    op.create_index("idx_payment_intents_user_created", "payment_intents", ["user_id", sa.text("created_at DESC")])

    # 9. credit_vouchers
    op.create_table(
        "credit_vouchers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("code_hash", sa.CHAR(64), nullable=False, unique=True),
        sa.Column("code_prefix", sa.String(16), nullable=False),
        sa.Column("description", sa.String(255), nullable=False),
        sa.Column("credit_amount_micro", sa.BigInteger(), nullable=False),
        sa.Column("max_redemptions", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("redeemed_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("revoked_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoke_reason", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("credit_amount_micro > 0", name="ck_credit_vouchers_credit_vouchers_amount_positive"),
        sa.CheckConstraint(
            "max_redemptions >= 1 AND redeemed_count >= 0 AND redeemed_count <= max_redemptions",
            name="ck_credit_vouchers_credit_vouchers_redemption_bounds",
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'REVOKED', 'EXHAUSTED', 'EXPIRED')",
            name="ck_credit_vouchers_credit_vouchers_status_valid",
        ),
        sa.CheckConstraint(
            "(status <> 'REVOKED') OR (revoked_by_user_id IS NOT NULL AND revoked_at IS NOT NULL)",
            name="ck_credit_vouchers_credit_vouchers_revocation_audit",
        ),
    )

    # 10. credit_transactions (Immutable Append-Only Ledger)
    op.create_table(
        "credit_transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("wallets.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reservation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("credit_reservations.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("subscription_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("subscriptions.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("payment_intent_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("payment_intents.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("voucher_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("credit_vouchers.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("parent_tx_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("credit_transactions.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("direction", sa.String(6), nullable=False),
        sa.Column("tx_type", sa.String(32), nullable=False),
        sa.Column("amount_micro", sa.BigInteger(), nullable=False),
        sa.Column("balance_after_micro", sa.BigInteger(), nullable=False),
        sa.Column("description", sa.String(255), nullable=False),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_tx_user_idempotency"),
        sa.CheckConstraint("direction IN ('CREDIT', 'DEBIT')", name="ck_credit_transactions_credit_tx_direction_valid"),
        sa.CheckConstraint(
            "tx_type IN ("
            "'WELCOME_GRANT', 'VOUCHER_GRANT', 'TOPUP_CREDIT', 'SUBSCRIPTION_GRANT', "
            "'SETTLEMENT_DEBIT', 'EXPIRED_PARTIAL_DEBIT', 'REFUND_CREDIT', 'ADMIN_CLAWBACK_DEBIT'"
            ")",
            name="ck_credit_transactions_credit_tx_type_valid",
        ),
        sa.CheckConstraint("amount_micro > 0 AND balance_after_micro >= 0", name="ck_credit_transactions_credit_tx_amounts_valid"),
        sa.CheckConstraint(
            "(direction = 'CREDIT' AND tx_type IN ('WELCOME_GRANT', 'VOUCHER_GRANT', 'TOPUP_CREDIT', 'SUBSCRIPTION_GRANT', 'REFUND_CREDIT')) OR "
            "(direction = 'DEBIT'  AND tx_type IN ('SETTLEMENT_DEBIT', 'EXPIRED_PARTIAL_DEBIT', 'ADMIN_CLAWBACK_DEBIT'))",
            name="ck_credit_transactions_credit_tx_direction_type_match",
        ),
        sa.CheckConstraint(
            "(tx_type <> 'REFUND_CREDIT') OR (parent_tx_id IS NOT NULL AND direction = 'CREDIT')",
            name="ck_credit_transactions_credit_tx_refund_requires_parent",
        ),
        sa.CheckConstraint(
            "(tx_type NOT IN ('SETTLEMENT_DEBIT', 'EXPIRED_PARTIAL_DEBIT')) OR (reservation_id IS NOT NULL)",
            name="ck_credit_transactions_credit_tx_settlement_requires_reservation",
        ),
        sa.CheckConstraint(
            "(tx_type <> 'VOUCHER_GRANT') OR (voucher_id IS NOT NULL)",
            name="ck_credit_transactions_credit_tx_voucher_requires_ref",
        ),
    )
    op.create_index(
        "uq_one_welcome_grant_per_user",
        "credit_transactions",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("tx_type = 'WELCOME_GRANT'"),
    )
    op.create_index(
        "uq_one_debit_per_reservation",
        "credit_transactions",
        ["reservation_id"],
        unique=True,
        postgresql_where=sa.text("tx_type IN ('SETTLEMENT_DEBIT', 'EXPIRED_PARTIAL_DEBIT')"),
    )
    op.create_index("idx_credit_tx_user_created", "credit_transactions", ["user_id", sa.text("created_at DESC"), sa.text("id DESC")])

    # 11. voucher_redemptions
    op.create_table(
        "voucher_redemptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("voucher_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("credit_vouchers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("credit_transaction_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("credit_transactions.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("redeemed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("voucher_id", "user_id", name="uq_voucher_once_per_user"),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_voucher_redemption_idemp"),
    )

    # 12. messages
    op.create_table(
        "messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("parent_message_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("messages.id", ondelete="SET NULL"), nullable=True),
        sa.Column("ai_model_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("ai_models.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("reservation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("credit_reservations.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'COMPLETED'")),
        sa.Column("content", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("finish_reason", sa.String(32), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("conversation_id", "idempotency_key", name="uq_messages_conv_idemp"),
        sa.CheckConstraint("role IN ('system', 'user', 'assistant')", name="ck_messages_messages_role_valid"),
        sa.CheckConstraint(
            "status IN ('STREAMING', 'COMPLETED', 'PARTIAL_STOPPED', 'FAILED')",
            name="ck_messages_messages_status_valid",
        ),
        sa.CheckConstraint("prompt_tokens >= 0 AND completion_tokens >= 0", name="ck_messages_messages_tokens_non_negative"),
    )
    op.create_index("idx_messages_conversation_order", "messages", ["conversation_id", sa.text("created_at ASC"), sa.text("id ASC")])

    # 13. model_usage
    op.create_table(
        "model_usage",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("message_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("messages.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("ai_model_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("ai_models.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reservation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("credit_reservations.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("settled_micro", sa.BigInteger(), nullable=False),
        sa.Column("queue_wait_ms", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("ttft_ms", sa.Integer(), nullable=True),
        sa.Column("total_latency_ms", sa.Integer(), nullable=False),
        sa.Column("tokens_per_second", sa.Numeric(8, 2), nullable=True),
        sa.Column("worker_node", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "prompt_tokens >= 0 AND completion_tokens >= 0 AND settled_micro >= 0 "
            "AND queue_wait_ms >= 0 AND total_latency_ms >= 0 AND (ttft_ms IS NULL OR ttft_ms >= 0)",
            name="ck_model_usage_model_usage_metrics_non_negative",
        ),
        sa.CheckConstraint(
            "status IN ('COMPLETED', 'PARTIAL_STOPPED', 'FAILED')",
            name="ck_model_usage_model_usage_status_valid",
        ),
    )
    op.create_index("idx_model_usage_model_created", "model_usage", ["ai_model_id", sa.text("created_at DESC")])
    op.create_index("idx_model_usage_user_created", "model_usage", ["user_id", sa.text("created_at DESC")])

    # 14. audit_logs (Immutable Append-Only)
    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("actor_role", sa.String(20), nullable=False, server_default=sa.text("'system'")),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("target_type", sa.String(40), nullable=False),
        sa.Column("target_id", sa.String(64), nullable=False),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column("ip_hmac", sa.CHAR(64), nullable=True),
        sa.Column("ua_hash", sa.CHAR(64), nullable=True),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("length(btrim(action)) > 0", name="ck_audit_logs_audit_logs_action_nonempty"),
    )
    op.create_index("idx_audit_logs_created_brin", "audit_logs", ["created_at"], postgresql_using="brin")
    op.create_index("idx_audit_logs_target", "audit_logs", ["target_type", "target_id", sa.text("created_at DESC")])

    # Attach updated_at triggers
    for tbl in ("users", "wallets", "ai_models", "conversations", "subscriptions", "payment_intents", "credit_vouchers", "messages"):
        op.execute(
            f"CREATE TRIGGER trg_{tbl}_updated_at BEFORE UPDATE ON {tbl} "
            f"FOR EACH ROW EXECUTE FUNCTION set_updated_at_timestamp();"
        )

    # Attach strict immutability & reservation terminal triggers
    op.execute(
        "CREATE TRIGGER trg_immutable_credit_transactions "
        "BEFORE UPDATE OR DELETE ON credit_transactions "
        "FOR EACH ROW EXECUTE FUNCTION enforce_append_only_table();"
    )
    op.execute(
        "CREATE TRIGGER trg_immutable_audit_logs "
        "BEFORE UPDATE OR DELETE ON audit_logs "
        "FOR EACH ROW EXECUTE FUNCTION enforce_append_only_table();"
    )
    op.execute(
        "CREATE TRIGGER trg_reservation_terminal_guard "
        "BEFORE UPDATE ON credit_reservations "
        "FOR EACH ROW EXECUTE FUNCTION enforce_reservation_terminal_guard();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_reservation_terminal_guard ON credit_reservations;")
    op.execute("DROP TRIGGER IF EXISTS trg_immutable_audit_logs ON audit_logs;")
    op.execute("DROP TRIGGER IF EXISTS trg_immutable_credit_transactions ON credit_transactions;")
    for tbl in ("messages", "credit_vouchers", "payment_intents", "subscriptions", "conversations", "ai_models", "wallets", "users"):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_updated_at ON {tbl};")

    for tbl in (
        "audit_logs",
        "model_usage",
        "messages",
        "voucher_redemptions",
        "credit_transactions",
        "credit_vouchers",
        "payment_intents",
        "subscriptions",
        "credit_reservations",
        "conversations",
        "ai_models",
        "wallets",
        "auth_sessions",
        "users",
    ):
        op.drop_table(tbl)

    op.execute("DROP FUNCTION IF EXISTS enforce_reservation_terminal_guard();")
    op.execute("DROP FUNCTION IF EXISTS enforce_append_only_table();")
    op.execute("DROP FUNCTION IF EXISTS set_updated_at_timestamp();")
