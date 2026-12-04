"""JEBREX AI Control Plane — FastAPI Modular Monolith Entrypoint (Phases 1–5 Complete)."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.asyncio import Redis

from jebrex_gateway.router import InferenceGatewayRouter

from .core.config import Settings
from .core.database import build_async_engine, build_session_factory
from .core.redis_limiter import AuthRuntimeStore, Redis7RuntimeStore
from .core.security import Argon2idGate, CSRFProtector
from .modules.auth.repository import AuthRepository, SqlAlchemyAuthRepository
from .modules.auth.router import auth_router, users_router
from .modules.auth.service import AuthService, EmailOutbox, InMemoryEmailOutbox
from .modules.billing.repository import BillingRepository, SqlAlchemyBillingRepository
from .modules.billing.router import admin_vouchers_router, wallet_router
from .modules.billing.service import BillingService
from .modules.chat import ChatRepository, SSERingBuffer, SqlAlchemyChatRepository, chat_router
from .modules.models_catalog import DEFAULT_SELF_HOSTED_MODELS, models_router


def create_app(
    settings: Settings | None = None,
    *,
    auth_repo: AuthRepository | None = None,
    billing_repo: BillingRepository | None = None,
    chat_repo: ChatRepository | None = None,
    runtime_store: AuthRuntimeStore | None = None,
    email_outbox: EmailOutbox | None = None,
    argon2_gate: Argon2idGate | None = None,
    gateway_router: InferenceGatewayRouter | None = None,
) -> FastAPI:
    cfg = settings or Settings()

    owned_engine = None
    owned_redis = None
    session_factory = None

    if auth_repo is None or billing_repo is None or chat_repo is None:
        owned_engine = build_async_engine(cfg)
        session_factory = build_session_factory(owned_engine)

    if auth_repo is None:
        assert session_factory is not None
        auth_repo = SqlAlchemyAuthRepository(session_factory)

    if billing_repo is None:
        assert session_factory is not None
        billing_repo = SqlAlchemyBillingRepository(session_factory)

    if chat_repo is None:
        assert session_factory is not None
        chat_repo = SqlAlchemyChatRepository(session_factory)

    if runtime_store is None:
        owned_redis = Redis.from_url(cfg.redis_url, decode_responses=False)
        runtime_store = Redis7RuntimeStore(owned_redis)

    if email_outbox is None:
        email_outbox = InMemoryEmailOutbox()

    if argon2_gate is None:
        argon2_gate = Argon2idGate(
            memory_cost_kib=cfg.argon2_memory_cost_kib,
            time_cost=cfg.argon2_time_cost,
            parallelism=cfg.argon2_parallelism,
            max_concurrency=cfg.argon2_max_concurrency,
        )

    if gateway_router is None:
        gateway_router = InferenceGatewayRouter(hmac_secret=cfg.gateway_hmac_secret)

    csrf_protector = CSRFProtector(
        secret=cfg.csrf_hmac_secret,
        allowed_origins=cfg.allowed_origins,
        max_age_seconds=cfg.session_ttl_seconds,
    )

    auth_service = AuthService(
        settings=cfg,
        repo=auth_repo,
        runtime_store=runtime_store,
        argon2_gate=argon2_gate,
        csrf_protector=csrf_protector,
        email_outbox=email_outbox,
    )
    billing_service = BillingService(
        settings=cfg,
        repo=billing_repo,
        runtime_store=runtime_store,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            if owned_redis is not None:
                await owned_redis.aclose()
            if owned_engine is not None:
                await owned_engine.dispose()

    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs" if cfg.app_env != "production" else None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.auth_service = auth_service
    app.state.billing_service = billing_service
    app.state.chat_repo = chat_repo
    app.state.gateway_router = gateway_router
    app.state.sse_ring_buffer = SSERingBuffer(ttl_seconds=90.0)
    app.state.stream_owners = {}
    app.state.models_catalog = DEFAULT_SELF_HOSTED_MODELS
    app.state.email_outbox = email_outbox
    app.state.argon2_gate = argon2_gate

    @app.middleware("http")
    async def security_and_exact_cors_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or f"req_{uuid.uuid4().hex[:16]}"
        request.state.request_id = request_id
        origin = (request.headers.get("Origin") or "").strip()
        allow_origin = origin if origin in cfg.allowed_origins else cfg.allowed_origins[0]

        if request.method == "OPTIONS":
            resp = JSONResponse(status_code=204, content=None)
        else:
            resp = await call_next(request)

        resp.headers["X-Request-ID"] = request_id
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Vary"] = "Origin"
        resp.headers["Access-Control-Allow-Origin"] = allow_origin
        resp.headers["Access-Control-Allow-Credentials"] = "true"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, DELETE, OPTIONS"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, X-CSRF-Token, Idempotency-Key, Last-Event-ID"
        return resp

    @app.exception_handler(HTTPException)
    async def http_exception_envelope(request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "HTTP_ERROR", "message": str(exc.detail)}
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": detail.get("code", "HTTP_ERROR"),
                    "message": detail.get("message", "Request failed"),
                    "status": exc.status_code,
                    "request_id": getattr(request.state, "request_id", "unknown"),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "details": detail.get("details"),
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_envelope(request: Request, exc: RequestValidationError) -> JSONResponse:
        safe_errors = [
            {
                "loc": list(err.get("loc", ())),
                "msg": str(err.get("msg", "")),
                "type": str(err.get("type", "")),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "VALIDATION_FAILED",
                    "message": "Invalid request payload or parameters",
                    "status": 422,
                    "request_id": getattr(request.state, "request_id", "unknown"),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "details": safe_errors,
                }
            },
        )

    @app.get("/api/v1/health", tags=["system"])
    async def health_check() -> dict[str, object]:
        return {
            "status": "ok",
            "platform": "JEBREX AI",
            "architecture_version": cfg.app_version,
            "environment": cfg.app_env,
            "billing_mode": cfg.billing_mode,
            "payment_checkout_enabled": cfg.billing_mode == "paid_enabled",
            "data_classification": cfg.data_classification,
            "supported_languages": ["ar", "en", "fr"],
            "ledger_unit": "micro_credits_bigint",
        }

    app.include_router(auth_router)
    app.include_router(users_router)
    app.include_router(wallet_router)
    app.include_router(admin_vouchers_router)
    app.include_router(models_router)
    app.include_router(chat_router)

    return app


_default_app: FastAPI | None = None


def __getattr__(name: str) -> object:
    global _default_app
    if name == "app":
        if _default_app is None:
            _default_app = create_app()
        return _default_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
