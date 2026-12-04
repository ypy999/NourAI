"""ACID Persistence Repository for Auth, Sessions, Audit Logs & Atomic One-Time Welcome Grant."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
import uuid

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from jebrex_api.db.models import AuditLog, AuthSession, CreditTransaction, User, Wallet


@dataclass(frozen=True, slots=True)
class UserAuthSnapshot:
    id: uuid.UUID
    email: str
    email_normalized: str
    password_hash: str | None
    display_name: str
    role: str
    status: str
    email_verified_at: datetime | None
    welcome_grant_at: datetime | None
    created_at: datetime
    permissions: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class WalletSnapshot:
    available_micro: int
    reserved_micro: int
    is_frozen: bool


@dataclass(frozen=True, slots=True)
class VerifyGrantOutcome:
    verified: bool
    welcome_grant_awarded: bool
    welcome_grant_micro: int
    available_micro: int


@dataclass(frozen=True, slots=True)
class ActiveSessionResolution:
    sid_hash: str
    user: UserAuthSnapshot
    wallet: WalletSnapshot
    expires_at: datetime
    idle_expires_at: datetime


class AuthRepository(Protocol):
    async def create_unverified_user_if_absent(
        self,
        *,
        email: str,
        email_normalized: str,
        password_hash: str,
        display_name: str,
        request_id: str,
        ip_hmac: str | None,
        ua_hash: str | None,
    ) -> tuple[UserAuthSnapshot, bool]: ...

    async def get_user_by_email(self, email_normalized: str) -> UserAuthSnapshot | None: ...

    async def verify_email_and_grant_welcome_once(
        self,
        *,
        user_id: uuid.UUID,
        welcome_grant_micro: int,
        request_id: str,
        ip_hmac: str | None,
        ua_hash: str | None,
    ) -> VerifyGrantOutcome | None: ...

    async def create_session_and_record_login(
        self,
        *,
        user_id: uuid.UUID,
        sid_hash: str,
        ip_hmac: str | None,
        ua_hash: str | None,
        idle_ttl_seconds: int,
        absolute_ttl_seconds: int,
        rehashed_password: str | None,
        request_id: str,
    ) -> tuple[UserAuthSnapshot, WalletSnapshot, datetime, datetime]: ...

    async def record_failed_login(
        self,
        *,
        user_id: uuid.UUID | None,
        reason: str,
        request_id: str,
        ip_hmac: str | None,
        ua_hash: str | None,
    ) -> None: ...

    async def resolve_and_touch_session(
        self,
        *,
        sid_hash: str,
        idle_ttl_seconds: int,
    ) -> ActiveSessionResolution | None: ...

    async def get_active_user_and_wallet(
        self,
        user_id: uuid.UUID,
    ) -> tuple[UserAuthSnapshot, WalletSnapshot] | None: ...

    async def revoke_session(
        self,
        *,
        sid_hash: str,
        actor_user_id: uuid.UUID,
        reason: str,
        request_id: str,
        ip_hmac: str | None,
        ua_hash: str | None,
    ) -> bool: ...

    async def revoke_all_user_sessions(
        self,
        *,
        user_id: uuid.UUID,
        reason: str,
        request_id: str,
        ip_hmac: str | None,
        ua_hash: str | None,
    ) -> list[str]: ...


def _to_user_snapshot(u: User) -> UserAuthSnapshot:
    return UserAuthSnapshot(
        id=u.id,
        email=u.email,
        email_normalized=u.email_normalized,
        password_hash=u.password_hash,
        display_name=u.display_name,
        role=u.role,
        status=u.status,
        email_verified_at=u.email_verified_at,
        welcome_grant_at=u.welcome_grant_at,
        created_at=u.created_at,
        permissions=tuple(u.permissions or ()),
    )


def _to_wallet_snapshot(w: Wallet) -> WalletSnapshot:
    return WalletSnapshot(
        available_micro=int(w.available_micro),
        reserved_micro=int(w.reserved_micro),
        is_frozen=bool(w.is_frozen),
    )


class SqlAlchemyAuthRepository:
    """PostgreSQL 16 ACID implementation enforcing canonical lock ordering (users -> wallets)."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sf = session_factory

    async def create_unverified_user_if_absent(
        self,
        *,
        email: str,
        email_normalized: str,
        password_hash: str,
        display_name: str,
        request_id: str,
        ip_hmac: str | None,
        ua_hash: str | None,
    ) -> tuple[UserAuthSnapshot, bool]:
        now = datetime.now(UTC)
        try:
            async with self._sf() as session:
                async with session.begin():
                    existing = await session.scalar(
                        select(User).where(User.email_normalized == email_normalized)
                    )
                    if existing is not None:
                        session.add(
                            AuditLog(
                                actor_user_id=existing.id,
                                actor_role="system",
                                action="auth.register.duplicate_ignored",
                                target_type="user",
                                target_id=str(existing.id),
                                request_id=request_id,
                                ip_hmac=ip_hmac,
                                ua_hash=ua_hash,
                            )
                        )
                        return _to_user_snapshot(existing), False

                    user = User(
                        id=uuid.uuid4(),
                        email=email,
                        email_normalized=email_normalized,
                        password_hash=password_hash,
                        display_name=display_name,
                        role="user",
                        permissions=[],
                        status="ACTIVE",
                        email_verified_at=None,
                        welcome_grant_at=None,
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(user)
                    await session.flush()
                    session.add(
                        Wallet(
                            user_id=user.id,
                            available_micro=0,
                            reserved_micro=0,
                            lifetime_credited_micro=0,
                            lifetime_refunded_micro=0,
                            lifetime_debited_micro=0,
                            is_frozen=False,
                            version=1,
                        )
                    )
                    session.add(
                        AuditLog(
                            actor_user_id=user.id,
                            actor_role="user",
                            action="auth.register.created",
                            target_type="user",
                            target_id=str(user.id),
                            request_id=request_id,
                            ip_hmac=ip_hmac,
                            ua_hash=ua_hash,
                        )
                    )
                    await session.flush()
                    return _to_user_snapshot(user), True
        except IntegrityError:
            async with self._sf() as session:
                existing = await session.scalar(
                    select(User).where(User.email_normalized == email_normalized)
                )
                if existing is None:
                    raise
                return _to_user_snapshot(existing), False

    async def get_user_by_email(self, email_normalized: str) -> UserAuthSnapshot | None:
        async with self._sf() as session:
            user = await session.scalar(select(User).where(User.email_normalized == email_normalized))
            return _to_user_snapshot(user) if user is not None else None

    async def verify_email_and_grant_welcome_once(
        self,
        *,
        user_id: uuid.UUID,
        welcome_grant_micro: int,
        request_id: str,
        ip_hmac: str | None,
        ua_hash: str | None,
    ) -> VerifyGrantOutcome | None:
        now = datetime.now(UTC)
        async with self._sf() as session:
            async with session.begin():
                # Canonical lock ordering: 1) users FOR UPDATE -> 2) wallets FOR UPDATE
                user = await session.scalar(select(User).where(User.id == user_id).with_for_update())
                if user is None or user.status != "ACTIVE":
                    return None
                wallet = await session.scalar(
                    select(Wallet).where(Wallet.user_id == user_id).with_for_update()
                )
                if wallet is None:
                    return None

                if user.email_verified_at is None:
                    user.email_verified_at = now
                    user.updated_at = now

                existing_grant_id = await session.scalar(
                    select(CreditTransaction.id).where(
                        CreditTransaction.user_id == user_id,
                        CreditTransaction.tx_type == "WELCOME_GRANT",
                    )
                )

                if user.welcome_grant_at is None and existing_grant_id is None and welcome_grant_micro > 0:
                    user.welcome_grant_at = now
                    user.updated_at = now
                    wallet.available_micro += welcome_grant_micro
                    wallet.lifetime_credited_micro += welcome_grant_micro
                    wallet.version += 1
                    wallet.updated_at = now
                    await session.flush()

                    session.add(
                        CreditTransaction(
                            user_id=user.id,
                            idempotency_key=f"welcome_grant:{user.id}",
                            direction="CREDIT",
                            tx_type="WELCOME_GRANT",
                            amount_micro=welcome_grant_micro,
                            balance_after_micro=wallet.available_micro,
                            description="منحة ترحيبية لمرة واحدة بعد توثيق البريد الإلكتروني (~30 رسالة)",
                            tx_metadata={"source": "email_verification"},
                        )
                    )
                    session.add(
                        AuditLog(
                            actor_user_id=user.id,
                            actor_role=user.role,
                            action="wallet.welcome_grant.issued",
                            target_type="wallet",
                            target_id=str(user.id),
                            request_id=request_id,
                            ip_hmac=ip_hmac,
                            ua_hash=ua_hash,
                            log_metadata={"welcome_grant_micro": welcome_grant_micro},
                        )
                    )
                    return VerifyGrantOutcome(
                        verified=True,
                        welcome_grant_awarded=True,
                        welcome_grant_micro=welcome_grant_micro,
                        available_micro=int(wallet.available_micro),
                    )

                session.add(
                    AuditLog(
                        actor_user_id=user.id,
                        actor_role=user.role,
                        action="auth.verify_email.idempotent_noop",
                        target_type="user",
                        target_id=str(user.id),
                        request_id=request_id,
                        ip_hmac=ip_hmac,
                        ua_hash=ua_hash,
                    )
                )
                return VerifyGrantOutcome(
                    verified=True,
                    welcome_grant_awarded=False,
                    welcome_grant_micro=0,
                    available_micro=int(wallet.available_micro),
                )

    async def create_session_and_record_login(
        self,
        *,
        user_id: uuid.UUID,
        sid_hash: str,
        ip_hmac: str | None,
        ua_hash: str | None,
        idle_ttl_seconds: int,
        absolute_ttl_seconds: int,
        rehashed_password: str | None,
        request_id: str,
    ) -> tuple[UserAuthSnapshot, WalletSnapshot, datetime, datetime]:
        now = datetime.now(UTC)
        expires_at = now + timedelta(seconds=absolute_ttl_seconds)
        idle_expires_at = min(expires_at, now + timedelta(seconds=idle_ttl_seconds))

        async with self._sf() as session:
            async with session.begin():
                user = await session.scalar(select(User).where(User.id == user_id).with_for_update())
                if user is None:
                    raise RuntimeError("User disappeared during login")
                wallet = await session.scalar(select(Wallet).where(Wallet.user_id == user_id))
                if wallet is None:
                    raise RuntimeError("Wallet missing for user")

                user.last_login_at = now
                user.updated_at = now
                if rehashed_password:
                    user.password_hash = rehashed_password

                session.add(
                    AuthSession(
                        user_id=user.id,
                        sid_hash=sid_hash,
                        ip_hmac=ip_hmac,
                        ua_hash=ua_hash,
                        created_at=now,
                        last_used_at=now,
                        idle_expires_at=idle_expires_at,
                        expires_at=expires_at,
                    )
                )
                session.add(
                    AuditLog(
                        actor_user_id=user.id,
                        actor_role=user.role,
                        action="auth.login.succeeded",
                        target_type="user",
                        target_id=str(user.id),
                        request_id=request_id,
                        ip_hmac=ip_hmac,
                        ua_hash=ua_hash,
                    )
                )
                await session.flush()
                return _to_user_snapshot(user), _to_wallet_snapshot(wallet), expires_at, idle_expires_at

    async def record_failed_login(
        self,
        *,
        user_id: uuid.UUID | None,
        reason: str,
        request_id: str,
        ip_hmac: str | None,
        ua_hash: str | None,
    ) -> None:
        async with self._sf() as session:
            async with session.begin():
                session.add(
                    AuditLog(
                        actor_user_id=user_id,
                        actor_role="anonymous",
                        action="auth.login.failed",
                        target_type="user",
                        target_id=str(user_id) if user_id else "unknown",
                        request_id=request_id,
                        ip_hmac=ip_hmac,
                        ua_hash=ua_hash,
                        log_metadata={"reason": reason},
                    )
                )

    async def resolve_and_touch_session(
        self,
        *,
        sid_hash: str,
        idle_ttl_seconds: int,
    ) -> ActiveSessionResolution | None:
        now = datetime.now(UTC)
        async with self._sf() as session:
            async with session.begin():
                auth_sess = await session.scalar(
                    select(AuthSession).where(AuthSession.sid_hash == sid_hash).with_for_update()
                )
                if auth_sess is None or auth_sess.revoked_at is not None:
                    return None
                if auth_sess.expires_at <= now or auth_sess.idle_expires_at <= now:
                    return None

                user = await session.scalar(select(User).where(User.id == auth_sess.user_id))
                if user is None or user.status != "ACTIVE":
                    return None
                wallet = await session.scalar(select(Wallet).where(Wallet.user_id == user.id))
                if wallet is None:
                    return None

                new_idle = min(auth_sess.expires_at, now + timedelta(seconds=idle_ttl_seconds))
                auth_sess.last_used_at = now
                auth_sess.idle_expires_at = new_idle
                await session.flush()

                return ActiveSessionResolution(
                    sid_hash=sid_hash,
                    user=_to_user_snapshot(user),
                    wallet=_to_wallet_snapshot(wallet),
                    expires_at=auth_sess.expires_at,
                    idle_expires_at=new_idle,
                )

    async def get_active_user_and_wallet(
        self,
        user_id: uuid.UUID,
    ) -> tuple[UserAuthSnapshot, WalletSnapshot] | None:
        async with self._sf() as session:
            user = await session.scalar(select(User).where(User.id == user_id))
            if user is None or user.status != "ACTIVE":
                return None
            wallet = await session.scalar(select(Wallet).where(Wallet.user_id == user_id))
            if wallet is None:
                return None
            return _to_user_snapshot(user), _to_wallet_snapshot(wallet)

    async def revoke_session(
        self,
        *,
        sid_hash: str,
        actor_user_id: uuid.UUID,
        reason: str,
        request_id: str,
        ip_hmac: str | None,
        ua_hash: str | None,
    ) -> bool:
        now = datetime.now(UTC)
        async with self._sf() as session:
            async with session.begin():
                auth_sess = await session.scalar(
                    select(AuthSession).where(AuthSession.sid_hash == sid_hash).with_for_update()
                )
                if auth_sess is None or auth_sess.revoked_at is not None:
                    return False
                auth_sess.revoked_at = now
                auth_sess.revoke_reason = reason[:64]
                session.add(
                    AuditLog(
                        actor_user_id=actor_user_id,
                        actor_role="user",
                        action="auth.logout",
                        target_type="auth_session",
                        target_id=str(auth_sess.id),
                        request_id=request_id,
                        ip_hmac=ip_hmac,
                        ua_hash=ua_hash,
                        log_metadata={"reason": reason},
                    )
                )
                return True

    async def revoke_all_user_sessions(
        self,
        *,
        user_id: uuid.UUID,
        reason: str,
        request_id: str,
        ip_hmac: str | None,
        ua_hash: str | None,
    ) -> list[str]:
        now = datetime.now(UTC)
        async with self._sf() as session:
            async with session.begin():
                rows = (
                    await session.scalars(
                        select(AuthSession)
                        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
                        .with_for_update()
                    )
                ).all()
                sid_hashes = [r.sid_hash for r in rows]
                if sid_hashes:
                    await session.execute(
                        update(AuthSession)
                        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
                        .values(revoked_at=now, revoke_reason=reason[:64])
                    )
                session.add(
                    AuditLog(
                        actor_user_id=user_id,
                        actor_role="user",
                        action="auth.logout_all",
                        target_type="user",
                        target_id=str(user_id),
                        request_id=request_id,
                        ip_hmac=ip_hmac,
                        ua_hash=ua_hash,
                        log_metadata={"revoked_sessions": len(sid_hashes), "reason": reason},
                    )
                )
                return sid_hashes
