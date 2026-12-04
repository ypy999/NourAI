"""ACID Repository for Phase 3 Atomic Wallet Engine, Reservations, Keyset Ledger, Vouchers & Reaper."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
import uuid

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from jebrex_api.db.models import (
    AuditLog,
    CreditReservation,
    CreditTransaction,
    CreditVoucher,
    User,
    VoucherRedemption,
    Wallet,
)


class WalletDomainError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: dict[str, object] | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


@dataclass(frozen=True, slots=True)
class FullWalletSnapshot:
    user_id: uuid.UUID
    available_micro: int
    reserved_micro: int
    lifetime_credited_micro: int
    lifetime_refunded_micro: int
    lifetime_debited_micro: int
    is_frozen: bool
    version: int


@dataclass(frozen=True, slots=True)
class ReservationSnapshot:
    id: uuid.UUID
    user_id: uuid.UUID
    conversation_id: uuid.UUID
    ai_model_id: uuid.UUID
    stream_id: uuid.UUID
    idempotency_key: str
    request_hash: str
    status: str
    reserved_micro: int
    settled_micro: int
    prompt_tokens: int
    max_output_tokens: int
    actual_output_tokens: int
    expires_at: datetime
    finalized_at: datetime | None
    available_after_micro: int
    idempotent_replay: bool = False


@dataclass(frozen=True, slots=True)
class LedgerRowSnapshot:
    id: uuid.UUID
    direction: str
    tx_type: str
    amount_micro: int
    balance_after_micro: int
    description: str
    reservation_id: uuid.UUID | None
    voucher_id: uuid.UUID | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class VoucherSnapshot:
    id: uuid.UUID
    code_prefix: str
    description: str
    credit_amount_micro: int
    max_redemptions: int
    redeemed_count: int
    status: str
    expires_at: datetime | None
    created_by_user_id: uuid.UUID
    revoked_by_user_id: uuid.UUID | None
    revoked_at: datetime | None
    revoke_reason: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class VoucherRedemptionResult:
    voucher_id: uuid.UUID
    credited_micro: int
    available_micro: int
    idempotent_replay: bool = False


class BillingRepository(Protocol):
    async def get_wallet_detail(self, user_id: uuid.UUID) -> FullWalletSnapshot | None: ...

    async def list_transactions_keyset(
        self,
        *,
        user_id: uuid.UUID,
        limit: int,
        cursor: tuple[datetime, uuid.UUID] | None,
    ) -> list[LedgerRowSnapshot]: ...

    async def reserve_credits(
        self,
        *,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        ai_model_id: uuid.UUID,
        stream_id: uuid.UUID,
        idempotency_key: str,
        request_hash: str,
        prompt_tokens: int,
        max_output_tokens: int,
        reserved_micro: int,
        ttl_seconds: int,
        max_concurrent_streams: int,
    ) -> ReservationSnapshot: ...

    async def finalize_reservation(
        self,
        *,
        reservation_id: uuid.UUID,
        settled_micro: int,
        refunded_micro: int,
        actual_output_tokens: int,
        failure_reason: str | None,
        request_id: str,
    ) -> ReservationSnapshot: ...

    async def reap_expired_reservations(self, *, batch_size: int = 100) -> int: ...

    async def create_voucher(
        self,
        *,
        code_hash: str,
        code_prefix: str,
        description: str,
        credit_amount_micro: int,
        max_redemptions: int,
        expires_at: datetime | None,
        admin_user_id: uuid.UUID,
        request_id: str,
    ) -> VoucherSnapshot: ...

    async def list_vouchers(self, *, limit: int = 50) -> list[VoucherSnapshot]: ...

    async def revoke_voucher(
        self,
        *,
        voucher_id: uuid.UUID,
        admin_user_id: uuid.UUID,
        reason: str,
        request_id: str,
    ) -> VoucherSnapshot: ...

    async def redeem_voucher(
        self,
        *,
        user_id: uuid.UUID,
        code_hash: str,
        idempotency_key: str,
        request_id: str,
        ip_hmac: str | None,
    ) -> VoucherRedemptionResult: ...


def _snap_voucher(v: CreditVoucher) -> VoucherSnapshot:
    return VoucherSnapshot(
        id=v.id,
        code_prefix=v.code_prefix,
        description=v.description,
        credit_amount_micro=int(v.credit_amount_micro),
        max_redemptions=int(v.max_redemptions),
        redeemed_count=int(v.redeemed_count),
        status=v.status,
        expires_at=v.expires_at,
        created_by_user_id=v.created_by_user_id,
        revoked_by_user_id=v.revoked_by_user_id,
        revoked_at=v.revoked_at,
        revoke_reason=v.revoke_reason,
        created_at=v.created_at,
    )


def _snap_res(r: CreditReservation, *, avail_after: int, replay: bool = False) -> ReservationSnapshot:
    return ReservationSnapshot(
        id=r.id,
        user_id=r.user_id,
        conversation_id=r.conversation_id,
        ai_model_id=r.ai_model_id,
        stream_id=r.stream_id,
        idempotency_key=r.idempotency_key,
        request_hash=r.request_hash,
        status=r.status,
        reserved_micro=int(r.reserved_micro),
        settled_micro=int(r.settled_micro),
        prompt_tokens=int(r.prompt_tokens),
        max_output_tokens=int(r.max_output_tokens),
        actual_output_tokens=int(r.actual_output_tokens),
        expires_at=r.expires_at,
        finalized_at=r.finalized_at,
        available_after_micro=int(avail_after),
        idempotent_replay=replay,
    )


class SqlAlchemyBillingRepository:
    """PostgreSQL 16 ACID implementation with canonical lock ordering (vouchers -> users -> wallets -> reservations)."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sf = session_factory

    async def get_wallet_detail(self, user_id: uuid.UUID) -> FullWalletSnapshot | None:
        async with self._sf() as session:
            w = await session.get(Wallet, user_id)
            if w is None:
                return None
            return FullWalletSnapshot(
                user_id=w.user_id,
                available_micro=int(w.available_micro),
                reserved_micro=int(w.reserved_micro),
                lifetime_credited_micro=int(w.lifetime_credited_micro),
                lifetime_refunded_micro=int(w.lifetime_refunded_micro),
                lifetime_debited_micro=int(w.lifetime_debited_micro),
                is_frozen=bool(w.is_frozen),
                version=int(w.version),
            )

    async def list_transactions_keyset(
        self,
        *,
        user_id: uuid.UUID,
        limit: int,
        cursor: tuple[datetime, uuid.UUID] | None,
    ) -> list[LedgerRowSnapshot]:
        async with self._sf() as session:
            stmt = select(CreditTransaction).where(CreditTransaction.user_id == user_id)
            if cursor is not None:
                c_ts, c_id = cursor
                stmt = stmt.where(
                    or_(
                        CreditTransaction.created_at < c_ts,
                        and_(CreditTransaction.created_at == c_ts, CreditTransaction.id < c_id),
                    )
                )
            stmt = stmt.order_by(CreditTransaction.created_at.desc(), CreditTransaction.id.desc()).limit(limit)
            rows = (await session.scalars(stmt)).all()
            return [
                LedgerRowSnapshot(
                    id=r.id,
                    direction=r.direction,
                    tx_type=r.tx_type,
                    amount_micro=int(r.amount_micro),
                    balance_after_micro=int(r.balance_after_micro),
                    description=r.description,
                    reservation_id=r.reservation_id,
                    voucher_id=r.voucher_id,
                    created_at=r.created_at,
                )
                for r in rows
            ]

    async def reserve_credits(
        self,
        *,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        ai_model_id: uuid.UUID,
        stream_id: uuid.UUID,
        idempotency_key: str,
        request_hash: str,
        prompt_tokens: int,
        max_output_tokens: int,
        reserved_micro: int,
        ttl_seconds: int,
        max_concurrent_streams: int,
    ) -> ReservationSnapshot:
        now = datetime.now(UTC)
        async with self._sf() as session:
            async with session.begin():
                wallet = await session.scalar(select(Wallet).where(Wallet.user_id == user_id).with_for_update())
                if wallet is None:
                    raise WalletDomainError(404, "WALLET_NOT_FOUND", "المحفظة غير موجودة.")
                if wallet.is_frozen:
                    raise WalletDomainError(403, "WALLET_FROZEN", "المحفظة مجمدة مؤقتاً للمراجعة الأمنية.")

                existing = await session.scalar(
                    select(CreditReservation).where(
                        CreditReservation.user_id == user_id,
                        CreditReservation.idempotency_key == idempotency_key,
                    )
                )
                if existing is not None:
                    if existing.request_hash != request_hash:
                        raise WalletDomainError(
                            409,
                            "IDEMPOTENCY_CONFLICT",
                            "تم استخدام مفتاح عدم التكرار (Idempotency-Key) مسبقاً مع محتوى طلب مختلف.",
                        )
                    return _snap_res(existing, avail_after=int(wallet.available_micro), replay=True)

                active_count = await session.scalar(
                    select(func.count())
                    .select_from(CreditReservation)
                    .where(
                        CreditReservation.user_id == user_id,
                        CreditReservation.status == "RESERVED",
                        CreditReservation.expires_at > now,
                    )
                )
                if int(active_count or 0) >= max_concurrent_streams:
                    raise WalletDomainError(
                        429,
                        "CONCURRENT_STREAM_LIMIT",
                        "وصلت إلى الحد الأقصى للمحادثات المتدفقة في اللحظة نفسها.",
                        {"max_concurrent_streams": max_concurrent_streams},
                    )

                if wallet.available_micro < reserved_micro:
                    raise WalletDomainError(
                        402,
                        "INSUFFICIENT_CREDITS",
                        "رصيدك المجاني الحالي غير كافٍ لإتمام هذه الرسالة.",
                        {
                            "required_micro": reserved_micro,
                            "available_micro": int(wallet.available_micro),
                        },
                    )

                wallet.available_micro -= reserved_micro
                wallet.reserved_micro += reserved_micro
                wallet.version += 1
                wallet.updated_at = now

                res = CreditReservation(
                    id=uuid.uuid4(),
                    user_id=user_id,
                    conversation_id=conversation_id,
                    ai_model_id=ai_model_id,
                    stream_id=stream_id,
                    idempotency_key=idempotency_key,
                    request_hash=request_hash,
                    status="RESERVED",
                    reserved_micro=reserved_micro,
                    settled_micro=0,
                    prompt_tokens=prompt_tokens,
                    max_output_tokens=max_output_tokens,
                    actual_output_tokens=0,
                    expires_at=now + timedelta(seconds=ttl_seconds),
                    created_at=now,
                )
                session.add(res)
                await session.flush()
                return _snap_res(res, avail_after=int(wallet.available_micro), replay=False)

    async def finalize_reservation(
        self,
        *,
        reservation_id: uuid.UUID,
        settled_micro: int,
        refunded_micro: int,
        actual_output_tokens: int,
        failure_reason: str | None,
        request_id: str,
    ) -> ReservationSnapshot:
        now = datetime.now(UTC)
        async with self._sf() as session:
            async with session.begin():
                res_lookup = await session.get(CreditReservation, reservation_id)
                if res_lookup is None:
                    raise WalletDomainError(404, "RESERVATION_NOT_FOUND", "سجل الحجز غير موجود.")

                # Canonical lock ordering: wallets FOR UPDATE -> credit_reservations FOR UPDATE
                wallet = await session.scalar(
                    select(Wallet).where(Wallet.user_id == res_lookup.user_id).with_for_update()
                )
                res = await session.scalar(
                    select(CreditReservation).where(CreditReservation.id == reservation_id).with_for_update()
                )
                assert wallet is not None and res is not None

                if res.status != "RESERVED":
                    return _snap_res(res, avail_after=int(wallet.available_micro), replay=True)

                if settled_micro + refunded_micro != res.reserved_micro or settled_micro < 0 or refunded_micro < 0:
                    raise ValueError("Settlement conservation mismatch: settled + refunded != reserved")

                wallet.reserved_micro -= res.reserved_micro
                wallet.available_micro += refunded_micro
                wallet.version += 1
                wallet.updated_at = now

                if settled_micro == 0:
                    res.status = "RELEASED"
                    res.settled_micro = 0
                    res.actual_output_tokens = actual_output_tokens
                    res.failure_reason = (failure_reason or "zero_charge_release")[:120]
                    res.finalized_at = now
                    session.add(
                        AuditLog(
                            actor_user_id=res.user_id,
                            actor_role="system",
                            action="wallet.reservation.released",
                            target_type="credit_reservation",
                            target_id=str(res.id),
                            request_id=request_id,
                            log_metadata={"refunded_micro": refunded_micro, "reason": res.failure_reason},
                        )
                    )
                else:
                    wallet.lifetime_debited_micro += settled_micro
                    res.status = "SETTLED"
                    res.settled_micro = settled_micro
                    res.actual_output_tokens = actual_output_tokens
                    res.failure_reason = failure_reason[:120] if failure_reason else None
                    res.finalized_at = now
                    session.add(
                        CreditTransaction(
                            user_id=res.user_id,
                            reservation_id=res.id,
                            idempotency_key=f"settlement:{res.id}",
                            direction="DEBIT",
                            tx_type="SETTLEMENT_DEBIT",
                            amount_micro=settled_micro,
                            balance_after_micro=wallet.available_micro,
                            description="تسوية استهلاك محادثة ذكاء اصطناعي",
                            tx_metadata={
                                "prompt_tokens": res.prompt_tokens,
                                "completion_tokens": actual_output_tokens,
                                "refunded_micro": refunded_micro,
                            },
                        )
                    )

                await session.flush()
                return _snap_res(res, avail_after=int(wallet.available_micro), replay=False)

    async def reap_expired_reservations(self, *, batch_size: int = 100) -> int:
        now = datetime.now(UTC)
        reaped = 0
        async with self._sf() as session:
            expired_ids = (
                await session.scalars(
                    select(CreditReservation.id)
                    .where(CreditReservation.status == "RESERVED", CreditReservation.expires_at <= now)
                    .order_by(CreditReservation.expires_at.asc())
                    .limit(batch_size)
                )
            ).all()

        for rid in expired_ids:
            async with self._sf() as session:
                async with session.begin():
                    probe = await session.get(CreditReservation, rid)
                    if probe is None or probe.status != "RESERVED":
                        continue
                    wallet = await session.scalar(
                        select(Wallet).where(Wallet.user_id == probe.user_id).with_for_update()
                    )
                    res = await session.scalar(
                        select(CreditReservation).where(CreditReservation.id == rid).with_for_update()
                    )
                    if wallet is None or res is None or res.status != "RESERVED" or res.expires_at > now:
                        continue

                    wallet.reserved_micro -= res.reserved_micro
                    wallet.available_micro += res.reserved_micro
                    wallet.version += 1
                    wallet.updated_at = now

                    res.status = "EXPIRED"
                    res.settled_micro = 0
                    res.failure_reason = "orphan_ttl_expired"
                    res.finalized_at = now

                    session.add(
                        AuditLog(
                            actor_user_id=res.user_id,
                            actor_role="system",
                            action="wallet.reservation.reaped_expired",
                            target_type="credit_reservation",
                            target_id=str(res.id),
                            request_id=f"reaper_{uuid.uuid4().hex[:12]}",
                            log_metadata={"released_micro": int(res.reserved_micro)},
                        )
                    )
                    reaped += 1
        return reaped

    async def create_voucher(
        self,
        *,
        code_hash: str,
        code_prefix: str,
        description: str,
        credit_amount_micro: int,
        max_redemptions: int,
        expires_at: datetime | None,
        admin_user_id: uuid.UUID,
        request_id: str,
    ) -> VoucherSnapshot:
        now = datetime.now(UTC)
        async with self._sf() as session:
            async with session.begin():
                v = CreditVoucher(
                    id=uuid.uuid4(),
                    code_hash=code_hash,
                    code_prefix=code_prefix,
                    description=description,
                    credit_amount_micro=credit_amount_micro,
                    max_redemptions=max_redemptions,
                    redeemed_count=0,
                    status="ACTIVE",
                    expires_at=expires_at,
                    created_by_user_id=admin_user_id,
                    created_at=now,
                    updated_at=now,
                )
                session.add(v)
                await session.flush()
                session.add(
                    AuditLog(
                        actor_user_id=admin_user_id,
                        actor_role="admin",
                        action="voucher.created",
                        target_type="credit_voucher",
                        target_id=str(v.id),
                        request_id=request_id,
                        log_metadata={
                            "code_prefix": code_prefix,
                            "credit_amount_micro": credit_amount_micro,
                            "max_redemptions": max_redemptions,
                        },
                    )
                )
                return _snap_voucher(v)

    async def list_vouchers(self, *, limit: int = 50) -> list[VoucherSnapshot]:
        async with self._sf() as session:
            rows = (
                await session.scalars(
                    select(CreditVoucher).order_by(CreditVoucher.created_at.desc()).limit(limit)
                )
            ).all()
            return [_snap_voucher(v) for v in rows]

    async def revoke_voucher(
        self,
        *,
        voucher_id: uuid.UUID,
        admin_user_id: uuid.UUID,
        reason: str,
        request_id: str,
    ) -> VoucherSnapshot:
        now = datetime.now(UTC)
        async with self._sf() as session:
            async with session.begin():
                v = await session.scalar(
                    select(CreditVoucher).where(CreditVoucher.id == voucher_id).with_for_update()
                )
                if v is None:
                    raise WalletDomainError(404, "VOUCHER_NOT_FOUND", "القسيمة غير موجودة.")
                if v.status != "REVOKED":
                    v.status = "REVOKED"
                    v.revoked_by_user_id = admin_user_id
                    v.revoked_at = now
                    v.revoke_reason = reason.strip()[:255]
                    v.updated_at = now
                    session.add(
                        AuditLog(
                            actor_user_id=admin_user_id,
                            actor_role="admin",
                            action="voucher.revoked",
                            target_type="credit_voucher",
                            target_id=str(v.id),
                            request_id=request_id,
                            log_metadata={"reason": v.revoke_reason, "code_prefix": v.code_prefix},
                        )
                    )
                await session.flush()
                return _snap_voucher(v)

    async def redeem_voucher(
        self,
        *,
        user_id: uuid.UUID,
        code_hash: str,
        idempotency_key: str,
        request_id: str,
        ip_hmac: str | None,
    ) -> VoucherRedemptionResult:
        now = datetime.now(UTC)
        async with self._sf() as session:
            async with session.begin():
                existing_idemp = await session.scalar(
                    select(VoucherRedemption).where(
                        VoucherRedemption.user_id == user_id,
                        VoucherRedemption.idempotency_key == idempotency_key,
                    )
                )
                if existing_idemp is not None:
                    tx = await session.get(CreditTransaction, existing_idemp.credit_transaction_id)
                    w = await session.get(Wallet, user_id)
                    assert tx is not None and w is not None
                    return VoucherRedemptionResult(
                        voucher_id=existing_idemp.voucher_id,
                        credited_micro=int(tx.amount_micro),
                        available_micro=int(w.available_micro),
                        idempotent_replay=True,
                    )

                voucher = await session.scalar(
                    select(CreditVoucher).where(CreditVoucher.code_hash == code_hash).with_for_update()
                )
                if voucher is None:
                    raise WalletDomainError(404, "VOUCHER_INVALID", "رمز القسيمة غير صحيح.")
                if voucher.status == "REVOKED":
                    raise WalletDomainError(410, "VOUCHER_REVOKED", "تم إلغاء هذه القسيمة من الإدارة.")
                if voucher.expires_at is not None and voucher.expires_at <= now:
                    voucher.status = "EXPIRED"
                    raise WalletDomainError(410, "VOUCHER_EXPIRED", "انتهت صلاحية هذه القسيمة.")
                if voucher.status != "ACTIVE" or voucher.redeemed_count >= voucher.max_redemptions:
                    voucher.status = "EXHAUSTED"
                    raise WalletDomainError(409, "VOUCHER_EXHAUSTED", "تم استنفاد الحد الأقصى لاستخدام هذه القسيمة.")

                user = await session.scalar(select(User).where(User.id == user_id).with_for_update())
                wallet = await session.scalar(select(Wallet).where(Wallet.user_id == user_id).with_for_update())
                if user is None or wallet is None or user.status != "ACTIVE":
                    raise WalletDomainError(403, "ACCOUNT_INACTIVE", "الحساب غير نشط.")
                if wallet.is_frozen:
                    raise WalletDomainError(403, "WALLET_FROZEN", "المحفظة مجمدة مؤقتاً.")

                already_used = await session.scalar(
                    select(VoucherRedemption.id).where(
                        VoucherRedemption.voucher_id == voucher.id,
                        VoucherRedemption.user_id == user_id,
                    )
                )
                if already_used is not None:
                    raise WalletDomainError(409, "VOUCHER_ALREADY_REDEEMED", "لقد قمت باستخدام هذه القسيمة مسبقاً.")

                credit_micro = int(voucher.credit_amount_micro)
                voucher.redeemed_count += 1
                if voucher.redeemed_count >= voucher.max_redemptions:
                    voucher.status = "EXHAUSTED"
                voucher.updated_at = now

                wallet.available_micro += credit_micro
                wallet.lifetime_credited_micro += credit_micro
                wallet.version += 1
                wallet.updated_at = now

                tx = CreditTransaction(
                    id=uuid.uuid4(),
                    user_id=user_id,
                    voucher_id=voucher.id,
                    idempotency_key=f"voucher_redeem:{voucher.id}:{user_id}",
                    direction="CREDIT",
                    tx_type="VOUCHER_GRANT",
                    amount_micro=credit_micro,
                    balance_after_micro=wallet.available_micro,
                    description=f"شحن رصيد مجاني عبر قسيمة ({voucher.code_prefix})",
                    tx_metadata={"voucher_prefix": voucher.code_prefix},
                )
                session.add(tx)
                await session.flush()

                session.add(
                    VoucherRedemption(
                        voucher_id=voucher.id,
                        user_id=user_id,
                        credit_transaction_id=tx.id,
                        idempotency_key=idempotency_key,
                        redeemed_at=now,
                    )
                )
                session.add(
                    AuditLog(
                        actor_user_id=user_id,
                        actor_role=user.role,
                        action="voucher.redeemed",
                        target_type="credit_voucher",
                        target_id=str(voucher.id),
                        request_id=request_id,
                        ip_hmac=ip_hmac,
                        log_metadata={"credited_micro": credit_micro, "code_prefix": voucher.code_prefix},
                    )
                )
                await session.flush()
                return VoucherRedemptionResult(
                    voucher_id=voucher.id,
                    credited_micro=credit_micro,
                    available_micro=int(wallet.available_micro),
                    idempotent_replay=False,
                )
