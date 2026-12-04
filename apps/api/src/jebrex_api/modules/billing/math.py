"""Exact integer micro-credit billing math (Zero IEEE-754 Floating-Point Drift)."""
from __future__ import annotations

from decimal import Decimal

MICRO_CREDITS_PER_CREDIT: int = 1_000_000


def ceil_token_cost_micro(
    tokens: int,
    rate_micro_per_1k: int,
    *,
    language_weight: Decimal = Decimal("1.000"),
) -> int:
    """Compute exact ceiling micro-credits for `tokens` at `rate_micro_per_1k`.

    Guarantees:
    - Never uses binary floats.
    - If `tokens >= 1` and `rate_micro_per_1k >= 1`, result is strictly `>= 1`
      (eliminating fractional zero-cost micro-request abuse).
    """
    if tokens < 0:
        raise ValueError("tokens must be non-negative")
    if rate_micro_per_1k < 0:
        raise ValueError("rate_micro_per_1k must be non-negative")
    if language_weight <= Decimal("0") or language_weight > Decimal("1.000"):
        raise ValueError("language_weight must be in (0, 1.000]")
    if tokens == 0 or rate_micro_per_1k == 0:
        return 0

    weight_milli = int((language_weight * 1000).to_integral_value())
    # denominator = 1000 (per-1k tokens) * 1000 (milli-weight) = 1_000_000
    denom = 1_000_000
    numerator = tokens * rate_micro_per_1k * weight_milli
    return max(1, (numerator + denom - 1) // denom)


def compute_worst_case_reserve_micro(
    *,
    prompt_tokens: int,
    max_output_tokens: int,
    input_micro_per_1k: int,
    output_micro_per_1k: int,
    min_reserve_micro: int = 1_000,
    language_weight: Decimal = Decimal("1.000"),
) -> int:
    if max_output_tokens <= 0:
        raise ValueError("max_output_tokens must be > 0")
    in_cost = ceil_token_cost_micro(prompt_tokens, input_micro_per_1k, language_weight=language_weight)
    out_cost = ceil_token_cost_micro(max_output_tokens, output_micro_per_1k, language_weight=language_weight)
    return max(min_reserve_micro, in_cost + out_cost)


def compute_settlement_micro(
    *,
    reserved_micro: int,
    prompt_tokens: int,
    actual_output_tokens: int,
    input_micro_per_1k: int,
    output_micro_per_1k: int,
    server_fault: bool = False,
    language_weight: Decimal = Decimal("1.000"),
) -> tuple[int, int]:
    """Return `(settled_micro, refunded_micro)` obeying conservation `settled + refunded == reserved`.

    - Zero-Fault Billing: if `server_fault=True` (5xx crash before completion), `settled_micro = 0`
      and `refunded_micro = reserved_micro`.
    - Otherwise charges strictly for `prompt_tokens + actual_output_tokens`, capped by `reserved_micro`.
    """
    if reserved_micro <= 0:
        raise ValueError("reserved_micro must be > 0")
    if server_fault:
        return 0, reserved_micro
    actual = ceil_token_cost_micro(prompt_tokens, input_micro_per_1k, language_weight=language_weight) + (
        ceil_token_cost_micro(actual_output_tokens, output_micro_per_1k, language_weight=language_weight)
    )
    settled = min(reserved_micro, actual)
    return settled, reserved_micro - settled
