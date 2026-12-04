"""Centralized configuration with strict Development vs Production data isolation guardrails."""
from __future__ import annotations

from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "JEBREX AI Platform API"
    app_version: str = "2.0.0"
    app_env: Literal["development", "test", "staging", "production"] = "development"
    data_classification: str = "SYNTHETIC_DEV_ONLY"
    allow_real_customer_data: bool = False

    # PostgreSQL 16 & Redis 7
    database_url: str = "postgresql+asyncpg://jebrex_dev:jebrex_local_dev_only_pw@127.0.0.1:5432/jebrex_dev"
    db_pool_size: int = Field(default=10, ge=2, le=100)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    redis_url: str = "redis://:jebrex_local_redis_dev_pw@127.0.0.1:6379/0"

    # Security, Argon2id Semaphore & Session Cookies
    allowed_origins: tuple[str, ...] = (
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "https://localhost:3000",
        "https://localhost",
    )
    session_cookie_name: str = "__Host-jebrex_sid"
    session_ttl_seconds: int = 604_800  # 7 days absolute lifetime
    session_idle_seconds: int = 900     # 15 min sliding Redis cache & idle timeout
    email_verification_ttl_seconds: int = 1_800  # 30 min one-time verification token TTL
    argon2_memory_cost_kib: int = Field(default=65_536, ge=19_456, le=262_144)  # 64 MiB OWASP high-security
    argon2_time_cost: int = Field(default=3, ge=2, le=10)
    argon2_parallelism: int = Field(default=2, ge=1, le=8)
    argon2_max_concurrency: int = Field(default=4, ge=1, le=32)  # Semaphore(4) bounds RAM <= 256 MiB
    csrf_hmac_secret: str = Field(default="dev_only_replace_with_32_byte_random_hex_in_prod_000000000000", min_length=32)
    gateway_hmac_secret: str = Field(default="dev_only_gateway_hmac_secret_replace_in_prod_00000000000000", min_length=32)
    audit_ip_hmac_secret: str = Field(default="dev_only_audit_ip_hmac_secret_replace_in_prod_0000000000000", min_length=32)
    email_verify_hmac_secret: str = Field(default="dev_only_email_verify_secret_replace_in_prod_00000000000000", min_length=32)

    # Credits Economy (Launch Mode: Free Credits + Vouchers; Online Payments Deferred)
    billing_mode: Literal["free_credits", "paid_enabled"] = "free_credits"
    micro_credits_per_credit: int = 1_000_000
    welcome_grant_micro_credits: int = Field(default=75_000_000, ge=0)
    reservation_ttl_seconds: int = Field(default=120, ge=30, le=900)
    default_max_concurrent_streams: int = Field(default=2, ge=1, le=10)

    # Isolated Self-Hosted AI Inference Gateway
    inference_gateway_url: str = "http://127.0.0.1:8090"
    default_model_slug: str = "jebrex-flash"

    # Payment Gateway Evaluation (Strictly decoupled from ledger schema)
    active_payment_provider: Literal["none", "moyasar", "tap", "stripe"] = "none"
    target_billing_country: str = Field(default="SA", min_length=2, max_length=2)
    target_billing_currency: str = Field(default="SAR", min_length=3, max_length=3)

    @model_validator(mode="after")
    def enforce_environment_isolation(self) -> "Settings":
        parsed_db = urlparse(self.database_url)
        db_host = (parsed_db.hostname or "").lower()

        if self.app_env in ("development", "test"):
            if self.allow_real_customer_data:
                raise ValueError(
                    "SECURITY POLICY VIOLATION: Real customer data is strictly prohibited in local/test environments."
                )
            if db_host not in ("127.0.0.1", "localhost", "postgres", ""):
                raise ValueError(
                    f"SECURITY POLICY VIOLATION: Non-local database host '{db_host}' is blocked when APP_ENV={self.app_env}."
                )
        elif self.app_env == "production":
            if not self.session_cookie_name.startswith("__Host-"):
                raise ValueError("SECURITY POLICY VIOLATION: session_cookie_name must use __Host- prefix in production.")
            for secret_name, val in (
                ("csrf_hmac_secret", self.csrf_hmac_secret),
                ("gateway_hmac_secret", self.gateway_hmac_secret),
                ("audit_ip_hmac_secret", self.audit_ip_hmac_secret),
                ("email_verify_hmac_secret", self.email_verify_hmac_secret),
            ):
                if val.startswith("dev_only_"):
                    raise ValueError(f"SECURITY POLICY VIOLATION: Default {secret_name} is forbidden in production.")
        if self.billing_mode == "free_credits" and self.active_payment_provider != "none":
            raise ValueError(
                "BILLING POLICY VIOLATION: active_payment_provider must be 'none' while billing_mode='free_credits'."
            )
        if self.billing_mode == "paid_enabled" and self.active_payment_provider == "none":
            raise ValueError(
                "BILLING POLICY VIOLATION: active_payment_provider must be configured before enabling billing_mode='paid_enabled'."
            )
        return self
