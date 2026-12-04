"""Phase 5 — Conversations, 90s Last-Event-ID Ring Buffer, SSE Streaming & 3-Way Credit Settlement."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
import json
import time
from typing import Protocol
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from jebrex_api.db.models import Conversation, Message
from jebrex_api.modules.auth.repository import ActiveSessionResolution
from jebrex_api.modules.auth.router import (
    require_authenticated_session,
    require_csrf_protected_session,
)
from jebrex_api.modules.auth.schemas import format_credits_from_micro
from jebrex_api.modules.billing.service import BillingService, compute_canonical_request_hash
from jebrex_api.modules.models_catalog import CatalogModelSpec, MODELS_BY_SLUG
from jebrex_gateway.protocol import sign_gateway_request
from jebrex_gateway.router import GatewayError, InferenceGatewayRouter
from jebrex_gateway.sanitizer import is_predominantly_arabic, meter_tokens, sanitize_user_prompt


def format_sse_frame(*, event: str, data: dict[str, object], event_id: int | None = None) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    prefix = f"id: {event_id}\n" if event_id is not None else ""
    return f"{prefix}event: {event}\ndata: {payload}\n\n"


class SSERingBuffer:
    """90-second transient ring buffer enabling Last-Event-ID SSE stream recovery without double-charging."""

    def __init__(self, ttl_seconds: float = 90.0) -> None:
        self._ttl = ttl_seconds
        self._streams: dict[str, tuple[float, list[tuple[int, str]]]] = {}

    def append(self, stream_id: str, seq: int, formatted_frame: str) -> None:
        now = time.monotonic()
        self._prune(now)
        _, frames = self._streams.get(stream_id, (now + self._ttl, []))
        frames.append((seq, formatted_frame))
        self._streams[stream_id] = (now + self._ttl, frames)

    def replay_after(self, stream_id: str, last_event_id: int) -> list[str]:
        now = time.monotonic()
        self._prune(now)
        entry = self._streams.get(stream_id)
        if entry is None:
            return []
        _, frames = entry
        return [frame for seq, frame in frames if seq > last_event_id]

    def _prune(self, now: float) -> None:
        expired = [k for k, (exp, _) in self._streams.items() if exp <= now]
        for k in expired:
            self._streams.pop(k, None)


@dataclass(frozen=True, slots=True)
class ConversationSnapshot:
    id: uuid.UUID
    user_id: uuid.UUID
    ai_model_id: uuid.UUID
    model_slug: str
    title: str
    message_count: int
    last_message_at: datetime
    created_at: datetime


@dataclass(frozen=True, slots=True)
class MessageSnapshot:
    id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    status: str
    content: str
    prompt_tokens: int
    completion_tokens: int
    created_at: datetime


class ChatRepository(Protocol):
    async def create_conversation(
        self,
        *,
        user_id: uuid.UUID,
        model: CatalogModelSpec,
        title: str,
        system_prompt: str | None,
    ) -> ConversationSnapshot: ...

    async def list_conversations(self, user_id: uuid.UUID, *, limit: int = 30) -> list[ConversationSnapshot]: ...

    async def get_conversation(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> ConversationSnapshot | None: ...

    async def soft_delete_conversation(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> bool: ...

    async def list_messages(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> list[MessageSnapshot]: ...

    async def append_message(
        self,
        *,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        ai_model_id: uuid.UUID,
        reservation_id: uuid.UUID | None,
        role: str,
        status: str,
        content: str,
        prompt_tokens: int,
        completion_tokens: int,
        finish_reason: str | None = None,
    ) -> MessageSnapshot: ...


class SqlAlchemyChatRepository:
    """PostgreSQL 16 persistence for conversations and messages (short transactions only)."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sf = session_factory
        self._id_to_slug = {m.id: m.slug for m in MODELS_BY_SLUG.values()}

    async def create_conversation(
        self,
        *,
        user_id: uuid.UUID,
        model: CatalogModelSpec,
        title: str,
        system_prompt: str | None,
    ) -> ConversationSnapshot:
        now = datetime.now(UTC)
        async with self._sf() as s, s.begin():
            c = Conversation(
                id=uuid.uuid4(),
                user_id=user_id,
                ai_model_id=model.id,
                title=title.strip()[:200] or "محادثة جديدة",
                system_prompt=system_prompt[:8000] if system_prompt else None,
                message_count=0,
                last_message_at=now,
                created_at=now,
                updated_at=now,
            )
            s.add(c)
            await s.flush()
            return ConversationSnapshot(
                id=c.id,
                user_id=c.user_id,
                ai_model_id=c.ai_model_id,
                model_slug=model.slug,
                title=c.title,
                message_count=0,
                last_message_at=c.last_message_at,
                created_at=c.created_at,
            )

    async def list_conversations(self, user_id: uuid.UUID, *, limit: int = 30) -> list[ConversationSnapshot]:
        async with self._sf() as s:
            rows = (
                await s.scalars(
                    select(Conversation)
                    .where(Conversation.user_id == user_id, Conversation.deleted_at.is_(None))
                    .order_by(Conversation.last_message_at.desc(), Conversation.id.desc())
                    .limit(limit)
                )
            ).all()
            return [
                ConversationSnapshot(
                    id=c.id,
                    user_id=c.user_id,
                    ai_model_id=c.ai_model_id,
                    model_slug=self._id_to_slug.get(c.ai_model_id, "jebrex-flash"),
                    title=c.title,
                    message_count=int(c.message_count),
                    last_message_at=c.last_message_at,
                    created_at=c.created_at,
                )
                for c in rows
            ]

    async def get_conversation(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> ConversationSnapshot | None:
        async with self._sf() as s:
            c = await s.scalar(
                select(Conversation).where(
                    Conversation.id == conversation_id,
                    Conversation.user_id == user_id,
                    Conversation.deleted_at.is_(None),
                )
            )
            if c is None:
                return None
            return ConversationSnapshot(
                id=c.id,
                user_id=c.user_id,
                ai_model_id=c.ai_model_id,
                model_slug=self._id_to_slug.get(c.ai_model_id, "jebrex-flash"),
                title=c.title,
                message_count=int(c.message_count),
                last_message_at=c.last_message_at,
                created_at=c.created_at,
            )

    async def soft_delete_conversation(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        now = datetime.now(UTC)
        async with self._sf() as s, s.begin():
            c = await s.scalar(
                select(Conversation)
                .where(
                    Conversation.id == conversation_id,
                    Conversation.user_id == user_id,
                    Conversation.deleted_at.is_(None),
                )
                .with_for_update()
            )
            if c is None:
                return False
            c.deleted_at = now
            c.updated_at = now
            return True

    async def list_messages(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> list[MessageSnapshot]:
        async with self._sf() as s:
            rows = (
                await s.scalars(
                    select(Message)
                    .where(Message.conversation_id == conversation_id, Message.user_id == user_id)
                    .order_by(Message.created_at.asc(), Message.id.asc())
                )
            ).all()
            return [
                MessageSnapshot(
                    id=m.id,
                    conversation_id=m.conversation_id,
                    role=m.role,
                    status=m.status,
                    content=m.content,
                    prompt_tokens=int(m.prompt_tokens),
                    completion_tokens=int(m.completion_tokens),
                    created_at=m.created_at,
                )
                for m in rows
            ]

    async def append_message(
        self,
        *,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        ai_model_id: uuid.UUID,
        reservation_id: uuid.UUID | None,
        role: str,
        status: str,
        content: str,
        prompt_tokens: int,
        completion_tokens: int,
        finish_reason: str | None = None,
    ) -> MessageSnapshot:
        now = datetime.now(UTC)
        async with self._sf() as s, s.begin():
            c = await s.scalar(select(Conversation).where(Conversation.id == conversation_id).with_for_update())
            if c is not None:
                c.message_count += 1
                c.last_message_at = now
                c.updated_at = now
            m = Message(
                id=uuid.uuid4(),
                conversation_id=conversation_id,
                user_id=user_id,
                ai_model_id=ai_model_id,
                reservation_id=reservation_id,
                role=role,
                status=status,
                content=content,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                finish_reason=finish_reason,
                created_at=now,
                updated_at=now,
            )
            s.add(m)
            await s.flush()
            return MessageSnapshot(
                id=m.id,
                conversation_id=m.conversation_id,
                role=m.role,
                status=m.status,
                content=m.content,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                created_at=m.created_at,
            )


@dataclass
class _MemConv:
    id: uuid.UUID
    user_id: uuid.UUID
    ai_model_id: uuid.UUID
    model_slug: str
    title: str
    system_prompt: str | None
    message_count: int = 0
    last_message_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    deleted_at: datetime | None = None


class InMemoryChatRepository:
    """Thread-safe in-memory ChatRepository for unit tests & standalone local preview."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.conversations: dict[uuid.UUID, _MemConv] = {}
        self.messages: list[MessageSnapshot] = []

    async def create_conversation(
        self,
        *,
        user_id: uuid.UUID,
        model: CatalogModelSpec,
        title: str,
        system_prompt: str | None,
    ) -> ConversationSnapshot:
        async with self._lock:
            now = datetime.now(UTC)
            c = _MemConv(
                id=uuid.uuid4(),
                user_id=user_id,
                ai_model_id=model.id,
                model_slug=model.slug,
                title=title.strip()[:200] or "محادثة جديدة",
                system_prompt=system_prompt,
                last_message_at=now,
                created_at=now,
            )
            self.conversations[c.id] = c
            return ConversationSnapshot(
                id=c.id,
                user_id=c.user_id,
                ai_model_id=c.ai_model_id,
                model_slug=c.model_slug,
                title=c.title,
                message_count=0,
                last_message_at=c.last_message_at,
                created_at=c.created_at,
            )

    async def list_conversations(self, user_id: uuid.UUID, *, limit: int = 30) -> list[ConversationSnapshot]:
        async with self._lock:
            items = [
                c for c in self.conversations.values() if c.user_id == user_id and c.deleted_at is None
            ]
            items.sort(key=lambda x: x.last_message_at, reverse=True)
            return [
                ConversationSnapshot(
                    id=c.id,
                    user_id=c.user_id,
                    ai_model_id=c.ai_model_id,
                    model_slug=c.model_slug,
                    title=c.title,
                    message_count=c.message_count,
                    last_message_at=c.last_message_at,
                    created_at=c.created_at,
                )
                for c in items[:limit]
            ]

    async def get_conversation(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> ConversationSnapshot | None:
        async with self._lock:
            c = self.conversations.get(conversation_id)
            if c is None or c.user_id != user_id or c.deleted_at is not None:
                return None
            return ConversationSnapshot(
                id=c.id,
                user_id=c.user_id,
                ai_model_id=c.ai_model_id,
                model_slug=c.model_slug,
                title=c.title,
                message_count=c.message_count,
                last_message_at=c.last_message_at,
                created_at=c.created_at,
            )

    async def soft_delete_conversation(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        async with self._lock:
            c = self.conversations.get(conversation_id)
            if c is None or c.user_id != user_id or c.deleted_at is not None:
                return False
            c.deleted_at = datetime.now(UTC)
            return True

    async def list_messages(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> list[MessageSnapshot]:
        async with self._lock:
            c = self.conversations.get(conversation_id)
            if c is None or c.user_id != user_id:
                return []
            return [m for m in self.messages if m.conversation_id == conversation_id]

    async def append_message(
        self,
        *,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        ai_model_id: uuid.UUID,
        reservation_id: uuid.UUID | None,
        role: str,
        status: str,
        content: str,
        prompt_tokens: int,
        completion_tokens: int,
        finish_reason: str | None = None,
    ) -> MessageSnapshot:
        async with self._lock:
            now = datetime.now(UTC)
            c = self.conversations.get(conversation_id)
            if c is not None:
                c.message_count += 1
                c.last_message_at = now
            snap = MessageSnapshot(
                id=uuid.uuid4(),
                conversation_id=conversation_id,
                role=role,
                status=status,
                content=content,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                created_at=now,
            )
            self.messages.append(snap)
            return snap


class CreateConversationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_slug: str = Field(default="jebrex-flash", min_length=2, max_length=64)
    title: str = Field(default="محادثة جديدة", min_length=1, max_length=200)
    system_prompt: str | None = Field(default=None, max_length=8000)


class ConversationOut(BaseModel):
    id: uuid.UUID
    model_slug: str
    title: str
    message_count: int
    last_message_at: datetime
    created_at: datetime


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    status: str
    content: str
    prompt_tokens: int
    completion_tokens: int
    created_at: datetime


class StreamMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(..., min_length=1, max_length=16_000)
    model_slug: str | None = Field(default=None, max_length=64)
    max_output_tokens: int = Field(default=512, ge=16, le=2048)


chat_router = APIRouter(prefix="/api/v1", tags=["chat"])


@chat_router.post("/conversations", status_code=201, response_model=ConversationOut)
async def create_conversation_endpoint(
    payload: CreateConversationRequest,
    request: Request,
    resolved: ActiveSessionResolution = Depends(require_csrf_protected_session),
) -> ConversationOut:
    model = MODELS_BY_SLUG.get(payload.model_slug)
    if model is None:
        raise HTTPException(
            status_code=422,
            detail={"code": "UNKNOWN_MODEL", "message": f"النموذج '{payload.model_slug}' غير معرف."},
        )
    repo: ChatRepository = request.app.state.chat_repo
    snap = await repo.create_conversation(
        user_id=resolved.user.id,
        model=model,
        title=payload.title,
        system_prompt=payload.system_prompt,
    )
    return ConversationOut(
        id=snap.id,
        model_slug=snap.model_slug,
        title=snap.title,
        message_count=snap.message_count,
        last_message_at=snap.last_message_at,
        created_at=snap.created_at,
    )


@chat_router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations_endpoint(
    request: Request,
    resolved: ActiveSessionResolution = Depends(require_authenticated_session),
) -> list[ConversationOut]:
    repo: ChatRepository = request.app.state.chat_repo
    rows = await repo.list_conversations(resolved.user.id)
    return [
        ConversationOut(
            id=c.id,
            model_slug=c.model_slug,
            title=c.title,
            message_count=c.message_count,
            last_message_at=c.last_message_at,
            created_at=c.created_at,
        )
        for c in rows
    ]


@chat_router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
async def list_messages_endpoint(
    conversation_id: uuid.UUID,
    request: Request,
    resolved: ActiveSessionResolution = Depends(require_authenticated_session),
) -> list[MessageOut]:
    repo: ChatRepository = request.app.state.chat_repo
    conv = await repo.get_conversation(conversation_id, resolved.user.id)
    if conv is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "CONVERSATION_NOT_FOUND", "message": "المحادثة غير موجودة."},
        )
    msgs = await repo.list_messages(conversation_id, resolved.user.id)
    return [
        MessageOut(
            id=m.id,
            role=m.role,
            status=m.status,
            content=m.content,
            prompt_tokens=m.prompt_tokens,
            completion_tokens=m.completion_tokens,
            created_at=m.created_at,
        )
        for m in msgs
    ]


@chat_router.delete("/conversations/{conversation_id}")
async def delete_conversation_endpoint(
    conversation_id: uuid.UUID,
    request: Request,
    resolved: ActiveSessionResolution = Depends(require_csrf_protected_session),
) -> dict[str, bool]:
    repo: ChatRepository = request.app.state.chat_repo
    deleted = await repo.soft_delete_conversation(conversation_id, resolved.user.id)
    if not deleted:
        raise HTTPException(
            status_code=404,
            detail={"code": "CONVERSATION_NOT_FOUND", "message": "المحادثة غير موجودة."},
        )
    return {"deleted": True}


@chat_router.post("/streams/{stream_id}/cancel")
async def cancel_stream_endpoint(
    stream_id: uuid.UUID,
    request: Request,
    resolved: ActiveSessionResolution = Depends(require_csrf_protected_session),
) -> dict[str, object]:
    owners: dict[str, uuid.UUID] = request.app.state.stream_owners
    sid_str = str(stream_id)
    owner_id = owners.get(sid_str)
    if owner_id is None or owner_id != resolved.user.id:
        raise HTTPException(
            status_code=404,
            detail={"code": "STREAM_NOT_FOUND", "message": "جلسة البث غير نشطة أو لا تخص هذا الحساب."},
        )
    gw: InferenceGatewayRouter = request.app.state.gateway_router
    aborted = gw.abort_stream(sid_str)
    return {"aborted": aborted, "stream_id": sid_str}


@chat_router.post("/conversations/{conversation_id}/messages/stream")
async def stream_chat_message_endpoint(
    conversation_id: uuid.UUID,
    payload: StreamMessageRequest,
    request: Request,
    idempotency_key: str = Header(default="", alias="Idempotency-Key"),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    resolved: ActiveSessionResolution = Depends(require_csrf_protected_session),
) -> StreamingResponse:
    clean_idemp = idempotency_key.strip()
    if len(clean_idemp) < 8 or len(clean_idemp) > 128:
        raise HTTPException(
            status_code=422,
            detail={"code": "MISSING_IDEMPOTENCY_KEY", "message": "ترويسة Idempotency-Key مطلوبة للبث المحاسبي الآمن."},
        )

    chat_repo: ChatRepository = request.app.state.chat_repo
    billing_svc: BillingService = request.app.state.billing_service
    gw: InferenceGatewayRouter = request.app.state.gateway_router
    ring: SSERingBuffer = request.app.state.sse_ring_buffer
    owners: dict[str, uuid.UUID] = request.app.state.stream_owners

    conv = await chat_repo.get_conversation(conversation_id, resolved.user.id)
    if conv is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "CONVERSATION_NOT_FOUND", "message": "المحادثة غير موجودة."},
        )

    slug = payload.model_slug or conv.model_slug
    model = MODELS_BY_SLUG.get(slug)
    if model is None:
        raise HTTPException(
            status_code=422,
            detail={"code": "UNKNOWN_MODEL", "message": f"النموذج '{slug}' غير متاح."},
        )

    sanitized_prompt = sanitize_user_prompt(payload.content)
    if not sanitized_prompt:
        raise HTTPException(
            status_code=422,
            detail={"code": "EMPTY_PROMPT", "message": "نص الرسالة فارغ بعد التنقية الأمنية."},
        )

    history = await chat_repo.list_messages(conversation_id, resolved.user.id)
    context_messages = [{"role": m.role, "content": m.content} for m in history[-10:]]
    context_messages.append({"role": "user", "content": sanitized_prompt})

    prompt_tokens = sum(meter_tokens(m["content"], vocab_size=model.vocab_size) for m in context_messages)
    lang_weight = model.arabic_token_weight if is_predominantly_arabic(sanitized_prompt) else Decimal("1.000")
    capped_out = min(payload.max_output_tokens, model.max_output_tokens)

    req_hash = compute_canonical_request_hash(
        {
            "conversation_id": str(conversation_id),
            "model": model.slug,
            "content": sanitized_prompt,
            "max_output_tokens": capped_out,
        }
    )

    # Tx1 (Short < 3ms): Reserve worst-case credits (or retrieve idempotent reservation on Last-Event-ID reconnect)
    provisional_stream_id = uuid.uuid4()
    reservation = await billing_svc.reserve_for_inference(
        user_id=resolved.user.id,
        conversation_id=conversation_id,
        ai_model_id=model.id,
        stream_id=provisional_stream_id,
        idempotency_key=clean_idemp,
        request_hash=req_hash,
        prompt_tokens=prompt_tokens,
        max_output_tokens=capped_out,
        input_micro_per_1k=model.input_micro_per_1k,
        output_micro_per_1k=model.output_micro_per_1k,
        min_reserve_micro=model.min_reserve_micro,
        language_weight=lang_weight,
    )

    stream_id_str = str(reservation.stream_id)

    # Handle Last-Event-ID seamless stream replay from 90s Ring Buffer without re-running or re-charging!
    if reservation.idempotent_replay and last_event_id is not None and last_event_id.strip().isdigit():
        missed = ring.replay_after(stream_id_str, int(last_event_id.strip()))

        async def _replay_gen() -> AsyncIterator[str]:
            for frame in missed:
                yield frame

        return StreamingResponse(
            _replay_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        )

    await chat_repo.append_message(
        conversation_id=conversation_id,
        user_id=resolved.user.id,
        ai_model_id=model.id,
        reservation_id=None,
        role="user",
        status="COMPLETED",
        content=sanitized_prompt,
        prompt_tokens=prompt_tokens,
        completion_tokens=0,
    )

    # Sign internal request envelope to AI Inference Gateway (HMAC-SHA256 + Timestamp + Nonce)
    now_ts = int(time.time())
    nonce = uuid.uuid4().hex
    gw_body = json.dumps(
        {"model": model.slug, "messages": context_messages, "max_tokens": capped_out},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    gw_sig = sign_gateway_request(
        secret=billing_svc.settings.gateway_hmac_secret,
        timestamp=now_ts,
        nonce=nonce,
        reservation_id=str(reservation.id),
        raw_body=gw_body,
    )

    owners[stream_id_str] = resolved.user.id
    req_id = getattr(request.state, "request_id", "stream")

    async def _sse_generator() -> AsyncIterator[str]:
        assembled: list[str] = []
        actual_out_tokens = 0
        server_fault = False
        fault_reason: str | None = None

        yield format_sse_frame(
            event="reservation",
            data={
                "reservation_id": str(reservation.id),
                "stream_id": stream_id_str,
                "reserved_micro": reservation.reserved_micro,
                "reserved_credits_display": format_credits_from_micro(reservation.reserved_micro),
                "available_after_micro": reservation.available_after_micro,
                "available_after_credits_display": format_credits_from_micro(reservation.available_after_micro),
            },
        )

        try:
            gw.verify_signed_envelope(
                timestamp=now_ts,
                nonce=nonce,
                reservation_id=str(reservation.id),
                raw_body=gw_body,
                signature=gw_sig,
            )
            async for chunk in gw.stream_inference(
                stream_id=stream_id_str,
                model_slug=model.slug,
                messages=context_messages,
                max_output_tokens=capped_out,
                vocab_size=model.vocab_size,
            ):
                assembled.append(chunk.delta)
                actual_out_tokens += meter_tokens(chunk.delta, vocab_size=model.vocab_size)
                frame = format_sse_frame(
                    event="token",
                    event_id=chunk.seq,
                    data={"delta": chunk.delta, "seq": chunk.seq},
                )
                ring.append(stream_id_str, chunk.seq, frame)
                yield frame
        except GatewayError as gw_err:
            server_fault = True
            fault_reason = gw_err.code
        except Exception:
            server_fault = True
            fault_reason = "internal_stream_fault"
        finally:
            owners.pop(stream_id_str, None)
            # Tx2 (Short < 3ms): 3-Way Atomic Settlement (Zero-Fault Billing on server_fault=True!)
            finalized = await billing_svc.settle_inference(
                reservation=reservation,
                actual_output_tokens=actual_out_tokens,
                input_micro_per_1k=model.input_micro_per_1k,
                output_micro_per_1k=model.output_micro_per_1k,
                server_fault=server_fault,
                failure_reason=fault_reason,
                language_weight=lang_weight,
                request_id=req_id,
            )

            full_reply = "".join(assembled)
            msg_status = "FAILED" if server_fault else "COMPLETED"
            if full_reply or server_fault:
                await chat_repo.append_message(
                    conversation_id=conversation_id,
                    user_id=resolved.user.id,
                    ai_model_id=model.id,
                    reservation_id=reservation.id,
                    role="assistant",
                    status=msg_status,
                    content=full_reply,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=actual_out_tokens,
                    finish_reason=fault_reason or "stop",
                )

            if server_fault:
                err_frame = format_sse_frame(
                    event="error",
                    data={
                        "code": fault_reason or "STREAM_FAILED_ZERO_CHARGE",
                        "charged_micro": 0,
                        "refunded_micro": reservation.reserved_micro,
                        "available_micro": finalized.available_after_micro,
                        "available_credits_display": format_credits_from_micro(finalized.available_after_micro),
                    },
                )
                yield err_frame
            else:
                refunded = reservation.reserved_micro - finalized.settled_micro
                settled_frame = format_sse_frame(
                    event="usage_settled",
                    data={
                        "reservation_id": str(reservation.id),
                        "prompt_tokens": prompt_tokens,
                        "completion_tokens": actual_out_tokens,
                        "settled_micro": finalized.settled_micro,
                        "settled_credits_display": format_credits_from_micro(finalized.settled_micro),
                        "refunded_micro": refunded,
                        "available_micro": finalized.available_after_micro,
                        "available_credits_display": format_credits_from_micro(finalized.available_after_micro),
                    },
                )
                done_frame = format_sse_frame(
                    event="done",
                    data={"stream_id": stream_id_str, "status": finalized.status},
                )
                ring.append(stream_id_str, actual_out_tokens + 100_000, settled_frame)
                ring.append(stream_id_str, actual_out_tokens + 100_001, done_frame)
                yield settled_frame
                yield done_frame

    return StreamingResponse(
        _sse_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
