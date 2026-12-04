"""Strict Pydantic v2 Contracts for Auth, Sessions & User Profile (extra='forbid')."""
from __future__ import annotations

from datetime import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field


def format_credits_from_micro(micro_credits: int) -> str:
    """Format integer micro_credits as fixed 2-decimal Credits string without IEEE-754 floats."""
    sign = "-" if micro_credits < 0 else ""
    abs_val = abs(int(micro_credits))
    whole = abs_val // 1_000_000
    centi = (abs_val % 1_000_000) // 10_000
    return f"{sign}{whole}.{centi:02d}"


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=5, max_length=320)
    password: str = Field(..., min_length=12, max_length=128)
    display_name: str = Field(..., min_length=2, max_length=120)
    turnstile_token: str | None = Field(default=None, max_length=2048)


class RegisterAcceptedResponse(BaseModel):
    message: str
    verification_required: bool = True


class VerifyEmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., min_length=20, max_length=256)


class VerifyEmailResponse(BaseModel):
    verified: bool
    welcome_grant_awarded: bool
    welcome_grant_micro: int
    available_micro: int
    available_credits_display: str


class ResendVerificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=5, max_length=320)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=5, max_length=320)
    password: str = Field(..., min_length=1, max_length=256)


class UserProfileOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    role: str
    status: str
    email_verified: bool
    welcome_grant_claimed: bool
    created_at: datetime


class WalletSummaryOut(BaseModel):
    available_micro: int
    reserved_micro: int
    available_credits_display: str
    reserved_credits_display: str
    is_frozen: bool


class AuthenticatedSessionResponse(BaseModel):
    user: UserProfileOut
    wallet: WalletSummaryOut
    csrf_token: str


class CSRFTokenResponse(BaseModel):
    csrf_token: str


class LogoutResponse(BaseModel):
    revoked: bool
    revoked_count: int = 1
