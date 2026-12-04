"""Self-Hosted AI Models Catalog Module."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import uuid

from fastapi import APIRouter, Request
from pydantic import BaseModel

from jebrex_api.modules.auth.schemas import format_credits_from_micro


@dataclass(frozen=True, slots=True)
class CatalogModelSpec:
    id: uuid.UUID
    slug: str
    display_name: str
    description_ar: str
    engine_type: str
    vocab_size: int
    context_length: int
    max_output_tokens: int
    input_micro_per_1k: int
    output_micro_per_1k: int
    min_reserve_micro: int
    arabic_token_weight: Decimal
    is_default: bool


DEFAULT_SELF_HOSTED_MODELS: tuple[CatalogModelSpec, ...] = (
    CatalogModelSpec(
        id=uuid.UUID("00000000-0000-4000-8000-000000000101"),
        slug="jebrex-flash",
        display_name="JEBREX Flash 14B",
        description_ar="نموذج المحادثة اليومي السريع بالعربية والإنجليزية والفرنسية (SGLang FP8)",
        engine_type="sglang",
        vocab_size=152_064,
        context_length=32_768,
        max_output_tokens=2_048,
        input_micro_per_1k=800_000,
        output_micro_per_1k=2_400_000,
        min_reserve_micro=1_000,
        arabic_token_weight=Decimal("0.800"),
        is_default=True,
    ),
    CatalogModelSpec(
        id=uuid.UUID("00000000-0000-4000-8000-000000000102"),
        slug="jebrex-pro",
        display_name="JEBREX Pro 32B",
        description_ar="نموذج التحليل العميق والبرمجة المتقدمة والاستدلال الطويل (SGLang AWQ)",
        engine_type="sglang",
        vocab_size=152_064,
        context_length=32_768,
        max_output_tokens=2_048,
        input_micro_per_1k=2_000_000,
        output_micro_per_1k=6_000_000,
        min_reserve_micro=2_500,
        arabic_token_weight=Decimal("0.800"),
        is_default=False,
    ),
    CatalogModelSpec(
        id=uuid.UUID("00000000-0000-4000-8000-000000000103"),
        slug="jebrex-nano-lab",
        display_name="JEBREX Nano R&D",
        description_ar="النواة البحثية المخصصة خفيفة الاستهلاك (Custom PyTorch Pre-LN)",
        engine_type="custom_pytorch",
        vocab_size=256,
        context_length=2_048,
        max_output_tokens=512,
        input_micro_per_1k=100_000,
        output_micro_per_1k=300_000,
        min_reserve_micro=500,
        arabic_token_weight=Decimal("1.000"),
        is_default=False,
    ),
)

MODELS_BY_SLUG: dict[str, CatalogModelSpec] = {m.slug: m for m in DEFAULT_SELF_HOSTED_MODELS}


class AIModelOut(BaseModel):
    id: uuid.UUID
    slug: str
    display_name: str
    description_ar: str
    engine_type: str
    context_length: int
    max_output_tokens: int
    input_micro_per_1k: int
    output_micro_per_1k: int
    input_credits_per_1k_display: str
    output_credits_per_1k_display: str
    arabic_token_weight: str
    is_default: bool


models_router = APIRouter(prefix="/api/v1/models", tags=["models"])


@models_router.get("", response_model=list[AIModelOut])
async def list_active_models_endpoint(request: Request) -> list[AIModelOut]:
    catalog: tuple[CatalogModelSpec, ...] = getattr(
        request.app.state, "models_catalog", DEFAULT_SELF_HOSTED_MODELS
    )
    return [
        AIModelOut(
            id=m.id,
            slug=m.slug,
            display_name=m.display_name,
            description_ar=m.description_ar,
            engine_type=m.engine_type,
            context_length=m.context_length,
            max_output_tokens=m.max_output_tokens,
            input_micro_per_1k=m.input_micro_per_1k,
            output_micro_per_1k=m.output_micro_per_1k,
            input_credits_per_1k_display=format_credits_from_micro(m.input_micro_per_1k),
            output_credits_per_1k_display=format_credits_from_micro(m.output_micro_per_1k),
            arabic_token_weight=str(m.arabic_token_weight),
            is_default=m.is_default,
        )
        for m in catalog
    ]
