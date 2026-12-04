"""Provider-agnostic payment gateway evaluation & capability verification (Moyasar, Tap, Stripe).

ARCHITECTURAL RULE: The internal Credits & Wallet ledger (`wallets`, `credit_transactions`)
never depends on any specific payment gateway. Gateways must pass explicit country & currency
support verification before creating a `PaymentIntent`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class GatewayCapabilityProfile:
    provider_code: str
    display_name: str
    supported_countries: frozenset[str]
    supported_currencies: frozenset[str]
    supports_mada: bool
    supports_apple_pay: bool
    supports_stc_pay: bool


GATEWAY_PROFILES: dict[str, GatewayCapabilityProfile] = {
    "moyasar": GatewayCapabilityProfile(
        provider_code="moyasar",
        display_name="Moyasar (مُيسّر)",
        supported_countries=frozenset({"SA"}),
        supported_currencies=frozenset({"SAR", "USD", "AED", "KWD", "BHD", "OMR", "QAR"}),
        supports_mada=True,
        supports_apple_pay=True,
        supports_stc_pay=True,
    ),
    "tap": GatewayCapabilityProfile(
        provider_code="tap",
        display_name="Tap Payments",
        supported_countries=frozenset({"SA", "AE", "KW", "BH", "QA", "OM", "EG", "JO"}),
        supported_currencies=frozenset({"SAR", "AED", "KWD", "BHD", "QAR", "OMR", "EGP", "USD", "EUR"}),
        supports_mada=True,
        supports_apple_pay=True,
        supports_stc_pay=False,
    ),
    "stripe": GatewayCapabilityProfile(
        provider_code="stripe",
        display_name="Stripe",
        supported_countries=frozenset({"AE", "US", "GB", "FR", "DE", "CA"}),
        supported_currencies=frozenset({"USD", "EUR", "GBP", "AED", "SAR"}),
        supports_mada=False,
        supports_apple_pay=True,
        supports_stc_pay=False,
    ),
}


class PaymentGatewayAdapter(Protocol):
    provider_code: str

    async def create_checkout_session(
        self,
        *,
        intent_id: str,
        amount_minor: int,
        currency_code: str,
        country_code: str,
        idempotency_key: str,
    ) -> dict[str, str]: ...

    def verify_webhook_signature(self, raw_body: bytes, signature_header: str) -> bool: ...


def validate_gateway_for_market(provider_code: str, *, country_code: str, currency_code: str) -> GatewayCapabilityProfile:
    """Verify that `provider_code` officially supports the target merchant country and currency."""
    code = provider_code.strip().lower()
    country = country_code.strip().upper()
    currency = currency_code.strip().upper()

    profile = GATEWAY_PROFILES.get(code)
    if profile is None:
        raise ValueError(f"unsupported payment provider: {provider_code}")
    if country not in profile.supported_countries:
        raise ValueError(
            f"provider '{code}' is not verified for merchant country '{country}'; "
            f"supported={sorted(profile.supported_countries)}"
        )
    if currency not in profile.supported_currencies:
        raise ValueError(
            f"provider '{code}' does not support settlement/presentment currency '{currency}'; "
            f"supported={sorted(profile.supported_currencies)}"
        )
    return profile
