"""Phase 3 Verification Suite — Free-Credits Launch Mode, 50-Way Reservation Race, 3-Way Settlement, Orphan Reaper, Keyset Ledger & Revocable Vouchers RBAC."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import uuid

import httpx
import pytest

from jebrex_api.core.config import Settings
from jebrex_api.core.redis_limiter import InMemoryTestRuntimeStore
from jebrex_api.core.security import Argon2idGate
from jebrex_api.main import create_app
from jebrex_api.modules.auth.service import InMemoryEmailOutbox
from jebrex_api.modules.billing.repository import (
    FullWalletSnapshot,
    LedgerRowSnapshot,
    ReservationSnapshot,
    VoucherRedemptionResult,
    VoucherSnapshot,
    WalletDomainError,
)
from jebrex_api.modules.billing.service import compute_canonical_request_hash
from jebrex_api.workers.reaper import run_reaper_tick

from .test_phase2_auth_and_security import _MemUser, _MemWallet, _MutexAcidsAuthRepository


@dataclass
class _MemReservation:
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
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    finalized_at: datetime | None = None
    failure_reason: str | None = None


@dataclass
class _MemVoucher:
    id: uuid.UUID
    code_hash: str
    code_prefix: str
    description: str
    credit_amount_micro: int
    max_redemptions: int
    redeemed_count: int
    status: str
    expires_at: datetime | None
    created_by_user_id: uuid.UUID
    revoked_by_user_id: uuid.UUID | None = None
    revoked_at: datetime | None = None
    revoke_reason: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class _SharedMutexBillingRepository:
    """Strict mutex-locked BillingRepository sharing the exact wallet & ledger state of _MutexAcidsAuthRepository."""

    def __init__(self, auth_repo: _MutexAcidsAuthRepository) -> None:
        self._auth = auth_repo
        self.reservations: dict[uuid.UUID, _MemReservation] = {}
        self.reservations_by_idemp: dict[tuple[uuid.UUID, str], _MemReservation] = {}
        self.vouchers_by_id: dict[uuid.UUID, _MemVoucher] = {}
        self.vouchers_by_hash: dict[str, _MemVoucher] = {}
        self.redemptions_by_user_voucher: set[tuple[uuid.UUID, uuid.UUID]] = set()
        self.redemptions_by_idemp: dict[tuple[uuid.UUID, str], tuple[uuid.UUID, int]] = {}

    def _assert_conservation(self, w: _MemWallet) -> None:
        assert w.available_micro >= 0 and w.reserved_micro >= 0
        assert (
            w.available_micro + w.reserved_micro
            == w.lifetime_credited_micro + w.lifetime_refunded_micro - w.lifetime_debited_micro
        ), "chk_wallet_conservation violated!"

    def _snap_res(self, r: _MemReservation, avail_after: int, replay: bool = False) -> ReservationSnapshot:
        return ReservationSnapshot(
            id=r.id,
            user_id=r.user_id,
            conversation_id=r.conversation_id,
            ai_model_id=r.ai_model_id,
            stream_id=r.stream_id,
            idempotency_key=r.idempotency_key,
            request_hash=r.request_hash,
            status=r.status,
            reserved_micro=r.reserved_micro,
            settled_micro=r.settled_micro,
            prompt_tokens=r.prompt_tokens,
            max_output_tokens=r.max_output_tokens,
            actual_output_tokens=r.actual_output_tokens,
            expires_at=r.expires_at,
            finalized_at=r.finalized_at,
            available_after_micro=avail_after,
            idempotent_replay=replay,
        )

    def _snap_voucher(self, v: _MemVoucher) -> VoucherSnapshot:
        return VoucherSnapshot(
            id=v.id,
            code_prefix=v.code_prefix,
            description=v.description,
            credit_amount_micro=v.credit_amount_micro,
            max_redemptions=v.max_redemptions,
            redeemed_count=v.redeemed_count,
            status=v.status,
            expires_at=v.expires_at,
            created_by_user_id=v.created_by_user_id,
            revoked_by_user_id=v.revoked_by_user_id,
            revoked_at=v.revoked_at,
            revoke_reason=v.revoke_reason,
            created_at=v.created_at,
        )

    async def get_wallet_detail(self, user_id: uuid.UUID) -> FullWalletSnapshot | None:
        async with self._auth._lock:
            w = self._auth.wallets.get(user_id)
            if w is None:
                return None
            self._assert_conservation(w)
            return FullWalletSnapshot(
                user_id=w.user_id,
                available_micro=w.available_micro,
                reserved_micro=w.reserved_micro,
                lifetime_credited_micro=w.lifetime_credited_micro,
                lifetime_refunded_micro=w.lifetime_refunded_micro,
                lifetime_debited_micro=w.lifetime_debited_micro,
                is_frozen=w.is_frozen,
                version=w.version,
            )

    async def list_transactions_keyset(
        self,
        *,
        user_id: uuid.UUID,
        limit: int,
        cursor: tuple[datetime, uuid.UUID] | None,
    ) -> list[LedgerRowSnapshot]:
        async with self._auth._lock:
            rows: list[LedgerRowSnapshot] = []
            for idx, tx in enumerate(self._auth.ledger):
                if tx["user_id"] != user_id:
                    continue
                tx_id = tx.setdefault("id", uuid.UUID(int=idx + 1))
                created_at = tx.setdefault("created_at", datetime(2026, 11, 28, 6, 0, idx, tzinfo=UTC))
                assert isinstance(tx_id, uuid.UUID) and isinstance(created_at, datetime)
                rows.append(
                    LedgerRowSnapshot(
                        id=tx_id,
                        direction=str(tx["direction"]),
                        tx_type=str(tx["tx_type"]),
                        amount_micro=int(tx["amount_micro"]),
                        balance_after_micro=int(tx["balance_after_micro"]),
                        description=str(tx.get("description", tx["tx_type"])),
                        reservation_id=tx.get("reservation_id"),  # type: ignore[arg-type]
                        voucher_id=tx.get("voucher_id"),  # type: ignore[arg-type]
                        created_at=created_at,
                    )
                )
            rows.sort(key=lambda r: (r.created_at, r.id), reverse=True)
            if cursor is not None:
                c_ts, c_id = cursor
                rows = [r for r in rows if (r.created_at, r.id) < (c_ts, c_id)]
            return rows[:limit]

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
        async with self._auth._lock:
            now = datetime.now(UTC)
            w = self._auth.wallets.get(user_id)
            if w is None:
                raise WalletDomainError(404, "WALLET_NOT_FOUND", "Wallet missing")
            if w.is_frozen:
                raise WalletDomainError(403, "WALLET_FROZEN", "Wallet frozen")

            existing = self.reservations_by_idemp.get((user_id, idempotency_key))
            if existing is not None:
                if existing.request_hash != request_hash:
                    raise WalletDomainError(409, "IDEMPOTENCY_CONFLICT", "Payload mismatch on Idempotency-Key")
                return self._snap_res(existing, w.available_micro, replay=True)

            active_count = sum(
                1
                for r in self.reservations.values()
                if r.user_id == user_id and r.status == "RESERVED" and r.expires_at > now
            )
            if active_count >= max_concurrent_streams:
                raise WalletDomainError(429, "CONCURRENT_STREAM_LIMIT", "Max concurrent streams reached")

            if w.available_micro < reserved_micro:
                raise WalletDomainError(
                    402,
                    "INSUFFICIENT_CREDITS",
                    "Insufficient credits",
                    {"required_micro": reserved_micro, "available_micro": w.available_micro},
                )

            w.available_micro -= reserved_micro
            w.reserved_micro += reserved_micro
            w.version += 1
            self._assert_conservation(w)

            r = _MemReservation(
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
            )
            self.reservations[r.id] = r
            self.reservations_by_idemp[(user_id, idempotency_key)] = r
            return self._snap_res(r, w.available_micro, replay=False)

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
        async with self._auth._lock:
            r = self.reservations.get(reservation_id)
            if r is None:
                raise WalletDomainError(404, "RESERVATION_NOT_FOUND", "Not found")
            w = self._auth.wallets[r.user_id]
            if r.status != "RESERVED":
                return self._snap_res(r, w.available_micro, replay=True)

            assert settled_micro + refunded_micro == r.reserved_micro
            now = datetime.now(UTC)
            w.reserved_micro -= r.reserved_micro
            w.available_micro += refunded_micro
            w.version += 1

            if settled_micro == 0:
                r.status = "RELEASED"
                r.settled_micro = 0
                r.actual_output_tokens = actual_output_tokens
                r.finalized_at = now
                r.failure_reason = failure_reason or "zero_charge_release"
            else:
                w.lifetime_debited_micro += settled_micro
                r.status = "SETTLED"
                r.settled_micro = settled_micro
                r.actual_output_tokens = actual_output_tokens
                r.finalized_at = now
                self._auth.ledger.append(
                    {
                        "id": uuid.uuid4(),
                        "user_id": r.user_id,
                        "reservation_id": r.id,
                        "direction": "DEBIT",
                        "tx_type": "SETTLEMENT_DEBIT",
                        "amount_micro": settled_micro,
                        "balance_after_micro": w.available_micro,
                        "description": "تسوية محادثة",
                        "created_at": now + timedelta(microseconds=len(self._auth.ledger) + 1),
                    }
                )
            self._assert_conservation(w)
            return self._snap_res(r, w.available_micro, replay=False)

    async def reap_expired_reservations(self, *, batch_size: int = 100) -> int:
        async with self._auth._lock:
            now = datetime.now(UTC)
            reaped = 0
            for r in list(self.reservations.values()):
                if r.status == "RESERVED" and r.expires_at <= now:
                    w = self._auth.wallets[r.user_id]
                    w.reserved_micro -= r.reserved_micro
                    w.available_micro += r.reserved_micro
                    w.version += 1
                    r.status = "EXPIRED"
                    r.settled_micro = 0
                    r.failure_reason = "orphan_ttl_expired"
                    r.finalized_at = now
                    self._assert_conservation(w)
                    reaped += 1
                    if reaped >= batch_size:
                        break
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
        async with self._auth._lock:
            v = _MemVoucher(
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
            )
            self.vouchers_by_id[v.id] = v
            self.vouchers_by_hash[code_hash] = v
            self._auth.audit_logs.append({"action": "voucher.created", "target_id": str(v.id)})
            return self._snap_voucher(v)

    async def list_vouchers(self, *, limit: int = 50) -> list[VoucherSnapshot]:
        async with self._auth._lock:
            vals = sorted(self.vouchers_by_id.values(), key=lambda x: x.created_at, reverse=True)
            return [self._snap_voucher(v) for v in vals[:limit]]

    async def revoke_voucher(
        self,
        *,
        voucher_id: uuid.UUID,
        admin_user_id: uuid.UUID,
        reason: str,
        request_id: str,
    ) -> VoucherSnapshot:
        async with self._auth._lock:
            v = self.vouchers_by_id.get(voucher_id)
            if v is None:
                raise WalletDomainError(404, "VOUCHER_NOT_FOUND", "Voucher not found")
            v.status = "REVOKED"
            v.revoked_by_user_id = admin_user_id
            v.revoked_at = datetime.now(UTC)
            v.revoke_reason = reason
            self._auth.audit_logs.append({"action": "voucher.revoked", "target_id": str(v.id), "reason": reason})
            return self._snap_voucher(v)

    async def redeem_voucher(
        self,
        *,
        user_id: uuid.UUID,
        code_hash: str,
        idempotency_key: str,
        request_id: str,
        ip_hmac: str | None,
    ) -> VoucherRedemptionResult:
        async with self._auth._lock:
            prev = self.redemptions_by_idemp.get((user_id, idempotency_key))
            if prev is not None:
                vid, amt = prev
                w = self._auth.wallets[user_id]
                return VoucherRedemptionResult(
                    voucher_id=vid,
                    credited_micro=amt,
                    available_micro=w.available_micro,
                    idempotent_replay=True,
                )

            v = self.vouchers_by_hash.get(code_hash)
            if v is None:
                raise WalletDomainError(404, "VOUCHER_INVALID", "Invalid voucher")
            if v.status == "REVOKED":
                raise WalletDomainError(410, "VOUCHER_REVOKED", "Voucher revoked")
            if v.expires_at and v.expires_at <= datetime.now(UTC):
                v.status = "EXPIRED"
                raise WalletDomainError(410, "VOUCHER_EXPIRED", "Voucher expired")
            if v.status != "ACTIVE" or v.redeemed_count >= v.max_redemptions:
                v.status = "EXHAUSTED"
                raise WalletDomainError(409, "VOUCHER_EXHAUSTED", "Voucher exhausted")
            if (v.id, user_id) in self.redemptions_by_user_voucher:
                raise WalletDomainError(409, "VOUCHER_ALREADY_REDEEMED", "Already redeemed")

            w = self._auth.wallets[user_id]
            v.redeemed_count += 1
            if v.redeemed_count >= v.max_redemptions:
                v.status = "EXHAUSTED"

            w.available_micro += v.credit_amount_micro
            w.lifetime_credited_micro += v.credit_amount_micro
            w.version += 1
            self._assert_conservation(w)

            now = datetime.now(UTC)
            self._auth.ledger.append(
                {
                    "id": uuid.uuid4(),
                    "user_id": user_id,
                    "voucher_id": v.id,
                    "direction": "CREDIT",
                    "tx_type": "VOUCHER_GRANT",
                    "amount_micro": v.credit_amount_micro,
                    "balance_after_micro": w.available_micro,
                    "description": f"شحن قسيمة {v.code_prefix}",
                    "created_at": now + timedelta(microseconds=len(self._auth.ledger) + 1),
                }
            )
            self.redemptions_by_user_voucher.add((v.id, user_id))
            self.redemptions_by_idemp[(user_id, idempotency_key)] = (v.id, v.credit_amount_micro)
            return VoucherRedemptionResult(
                voucher_id=v.id,
                credited_micro=v.credit_amount_micro,
                available_micro=w.available_micro,
                idempotent_replay=False,
            )


def _patch_permissions_support_on_mem_auth(auth_repo: _MutexAcidsAuthRepository) -> None:
    """Allow delegated RBAC permissions on _MemUser snapshots in Phase 3 tests."""
    orig_snap = auth_repo._snap_user

    def _snap_with_perms(u: _MemUser):
        base = orig_snap(u)
        perms = getattr(u, "permissions", ())
        return type(base)(
            id=base.id,
            email=base.email,
            email_normalized=base.email_normalized,
            password_hash=base.password_hash,
            display_name=base.display_name,
            role=base.role,
            status=base.status,
            email_verified_at=base.email_verified_at,
            welcome_grant_at=base.welcome_grant_at,
            created_at=base.created_at,
            permissions=tuple(perms),
        )

    auth_repo._snap_user = _snap_with_perms  # type: ignore[method-assign]


def _build_phase3_harness(*, max_concurrent_streams: int = 2):
    settings = Settings(
        app_env="test",
        billing_mode="free_credits",
        active_payment_provider="none",
        default_max_concurrent_streams=max_concurrent_streams,
        argon2_memory_cost_kib=19_456,
        argon2_time_cost=2,
        argon2_parallelism=1,
    )
    auth_repo = _MutexAcidsAuthRepository()
    _patch_permissions_support_on_mem_auth(auth_repo)
    billing_repo = _SharedMutexBillingRepository(auth_repo)
    runtime = InMemoryTestRuntimeStore()
    outbox = InMemoryEmailOutbox()
    gate = Argon2idGate(memory_cost_kib=19_456, time_cost=2, parallelism=1, max_concurrency=4)
    app = create_app(
        settings,
        auth_repo=auth_repo,
        billing_repo=billing_repo,
        runtime_store=runtime,
        email_outbox=outbox,
        argon2_gate=gate,
    )
    return app, auth_repo, billing_repo, outbox


async def _register_verify_and_login(
    client: httpx.AsyncClient,
    outbox: InMemoryEmailOutbox,
    *,
    email: str,
    password: str = "StrongPass#2026_Jebrex!",
    display_name: str = "مستخدم",
) -> str:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "display_name": display_name},
    )
    assert reg.status_code == 202
    tok = outbox.latest_token_for(email)
    assert tok is not None
    ver = await client.post("/api/v1/auth/verify-email", json={"token": tok})
    assert ver.status_code == 200
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    return str(login.json()["csrf_token"])


async def test_free_credits_mode_guardrails_and_deferred_checkout_503():
    # Misconfiguration guard: cannot activate a payment provider while billing_mode='free_credits'
    with pytest.raises(ValueError, match="must be 'none' while billing_mode='free_credits'"):
        Settings(app_env="test", billing_mode="free_credits", active_payment_provider="moyasar")

    app, _, _, outbox = _build_phase3_harness()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        status_res = await client.get("/api/v1/wallet/payment-status")
        assert status_res.status_code == 200
        st = status_res.json()
        assert st["billing_mode"] == "free_credits"
        assert st["payment_checkout_enabled"] is False
        assert st["vouchers_enabled"] is True
        assert st["welcome_grant_credits_display"] == "75.00"
        assert len(st["future_ready_providers"]) >= 2

        csrf = await _register_verify_and_login(client, outbox, email="freeuser@jebrex.local")
        wallet_res = await client.get("/api/v1/wallet")
        assert wallet_res.status_code == 200
        assert wallet_res.json()["available_micro"] == 75_000_000
        assert wallet_res.json()["billing_mode"] == "free_credits"
        assert wallet_res.json()["payment_checkout_enabled"] is False

        # Attempting paid checkout in free_credits mode cleanly returns 503 PAYMENT_CHECKOUT_DEFERRED
        chk = await client.post(
            "/api/v1/wallet/checkout",
            headers={
                "Origin": "https://localhost:3000",
                "X-CSRF-Token": csrf,
                "Content-Type": "application/json",
            },
            json={"package_credits": 100, "country_code": "SA", "currency_code": "SAR"},
        )
        assert chk.status_code == 503
        assert chk.json()["error"]["code"] == "PAYMENT_CHECKOUT_DEFERRED"


async def test_50_concurrent_wallet_reservations_idempotency_and_3way_settlement():
    # Set max_concurrent_streams=10 here? Wait: let's set max_concurrent_streams=10 (Config max) or test BillingRepository directly with 100
    app, auth_repo, billing_repo, outbox = _build_phase3_harness(max_concurrent_streams=10)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        await _register_verify_and_login(client, outbox, email="race50@jebrex.local")

    user = auth_repo.users_by_email["race50@jebrex.local"]
    conv_id = uuid.uuid4()
    model_id = uuid.uuid4()

    # 1. Race 50 concurrent 10-Credit (10,000,000 micro) holds on a 75-Credit wallet (with stream cap=100)
    async def _worker(i: int):
        try:
            r = await billing_repo.reserve_credits(
                user_id=user.id,
                conversation_id=conv_id,
                ai_model_id=model_id,
                stream_id=uuid.uuid4(),
                idempotency_key=f"race-key-{i}",
                request_hash=compute_canonical_request_hash({"i": i, "prompt": "مرحبا"}),
                prompt_tokens=1000,
                max_output_tokens=3000,
                reserved_micro=10_000_000,
                ttl_seconds=120,
                max_concurrent_streams=100,
            )
            return ("ok", r)
        except WalletDomainError as err:
            return ("err", err.code)

    results = await asyncio.gather(*(_worker(i) for i in range(50)))
    succeeded = [r for tag, r in results if tag == "ok"]
    failed = [code for tag, code in results if tag == "err"]

    assert len(succeeded) == 7
    assert len(failed) == 43
    assert all(c == "INSUFFICIENT_CREDITS" for c in failed)

    w_mid = await billing_repo.get_wallet_detail(user.id)
    assert w_mid is not None
    assert w_mid.available_micro == 5_000_000
    assert w_mid.reserved_micro == 70_000_000

    # 2. Idempotency replay returns identical reservation; payload tamper returns 409 IDEMPOTENCY_CONFLICT
    first_res: ReservationSnapshot = succeeded[0]  # type: ignore[assignment]
    replay = await billing_repo.reserve_credits(
        user_id=user.id,
        conversation_id=conv_id,
        ai_model_id=model_id,
        stream_id=uuid.uuid4(),
        idempotency_key=first_res.idempotency_key,
        request_hash=first_res.request_hash,
        prompt_tokens=1000,
        max_output_tokens=3000,
        reserved_micro=10_000_000,
        ttl_seconds=120,
        max_concurrent_streams=100,
    )
    assert replay.idempotent_replay is True
    assert replay.id == first_res.id

    with pytest.raises(WalletDomainError) as exc_info:
        await billing_repo.reserve_credits(
            user_id=user.id,
            conversation_id=conv_id,
            ai_model_id=model_id,
            stream_id=uuid.uuid4(),
            idempotency_key=first_res.idempotency_key,
            request_hash="f" * 64,
            prompt_tokens=1000,
            max_output_tokens=3000,
            reserved_micro=10_000_000,
            ttl_seconds=120,
            max_concurrent_streams=100,
        )
    assert exc_info.value.code == "IDEMPOTENCY_CONFLICT"

    # 3. Normal settlement on Reservation 0 (prompt=1000 @ 1M/1k = 1M, output=500 @ 3M/1k = 1.5M -> settled=2.5M, refund=7.5M)
    billing_svc = app.state.billing_service
    settled_0 = await billing_svc.settle_inference(
        reservation=first_res,
        actual_output_tokens=500,
        input_micro_per_1k=1_000_000,
        output_micro_per_1k=3_000_000,
        server_fault=False,
        language_weight=Decimal("1.000"),
    )
    assert settled_0.status == "SETTLED"
    assert settled_0.settled_micro == 2_500_000

    # Double-settlement attempt is an idempotent no-op
    settled_0_again = await billing_svc.settle_inference(
        reservation=first_res,
        actual_output_tokens=500,
        input_micro_per_1k=1_000_000,
        output_micro_per_1k=3_000_000,
        server_fault=False,
    )
    assert settled_0_again.idempotent_replay is True

    # 4. Zero-Fault Billing (5xx server crash) on Reservation 1 -> 100% refunded, settled_micro == 0
    second_res: ReservationSnapshot = succeeded[1]  # type: ignore[assignment]
    released_1 = await billing_svc.settle_inference(
        reservation=second_res,
        actual_output_tokens=120,
        input_micro_per_1k=1_000_000,
        output_micro_per_1k=3_000_000,
        server_fault=True,
        failure_reason="gpu_worker_502",
    )
    assert released_1.status == "RELEASED"
    assert released_1.settled_micro == 0

    w_after = await billing_repo.get_wallet_detail(user.id)
    assert w_after is not None
    # Started 75M: 5 still reserved (50M), 1 released (0 debit), 1 settled (2.5M debit) -> available = 22.5M!
    assert w_after.reserved_micro == 50_000_000
    assert w_after.lifetime_debited_micro == 2_500_000
    assert w_after.available_micro == 22_500_000


async def test_orphan_reservation_reaper_recovers_expired_holds_and_keyset_pagination():
    app, auth_repo, billing_repo, outbox = _build_phase3_harness(max_concurrent_streams=5)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        await _register_verify_and_login(client, outbox, email="reaper@jebrex.local")
        user = auth_repo.users_by_email["reaper@jebrex.local"]

        # Create 1 already-expired orphan reservation (-5s TTL) and 1 healthy active reservation (+120s TTL)
        expired_res = await billing_repo.reserve_credits(
            user_id=user.id,
            conversation_id=uuid.uuid4(),
            ai_model_id=uuid.uuid4(),
            stream_id=uuid.uuid4(),
            idempotency_key="orphan-1",
            request_hash="1" * 64,
            prompt_tokens=500,
            max_output_tokens=500,
            reserved_micro=15_000_000,
            ttl_seconds=-5,
            max_concurrent_streams=5,
        )
        active_res = await billing_repo.reserve_credits(
            user_id=user.id,
            conversation_id=uuid.uuid4(),
            ai_model_id=uuid.uuid4(),
            stream_id=uuid.uuid4(),
            idempotency_key="active-1",
            request_hash="2" * 64,
            prompt_tokens=500,
            max_output_tokens=500,
            reserved_micro=10_000_000,
            ttl_seconds=120,
            max_concurrent_streams=5,
        )

        reaped_count = await run_reaper_tick(app.state.billing_service)
        assert reaped_count == 1
        assert billing_repo.reservations[expired_res.id].status == "EXPIRED"
        assert billing_repo.reservations[active_res.id].status == "RESERVED"

        # Settle active_res so we have 2 ledger entries (WELCOME_GRANT + SETTLEMENT_DEBIT) and test keyset pagination
        await app.state.billing_service.settle_inference(
            reservation=active_res,
            actual_output_tokens=500,
            input_micro_per_1k=1_000_000,
            output_micro_per_1k=2_000_000,
        )

        page1 = await client.get("/api/v1/wallet/transactions?limit=1")
        assert page1.status_code == 200
        p1 = page1.json()
        assert len(p1["items"]) == 1
        assert p1["has_more"] is True
        assert p1["next_cursor"] is not None

        page2 = await client.get(f"/api/v1/wallet/transactions?limit=1&cursor={p1['next_cursor']}")
        assert page2.status_code == 200
        p2 = page2.json()
        assert len(p2["items"]) == 1
        assert p2["has_more"] is False
        assert p1["items"][0]["id"] != p2["items"][0]["id"]


async def test_voucher_admin_rbac_creation_redemption_idempotency_and_revocation():
    app, auth_repo, _, outbox = _build_phase3_harness()
    transport = httpx.ASGITransport(app=app)

    async with (
        httpx.AsyncClient(transport=transport, base_url="https://localhost") as mgr_client,
        httpx.AsyncClient(transport=transport, base_url="https://localhost") as user_a_client,
        httpx.AsyncClient(transport=transport, base_url="https://localhost") as user_b_client,
    ):
        csrf_mgr = await _register_verify_and_login(mgr_client, outbox, email="manager@jebrex.local")
        csrf_a = await _register_verify_and_login(user_a_client, outbox, email="usera@jebrex.local")
        csrf_b = await _register_verify_and_login(user_b_client, outbox, email="userb@jebrex.local")

        # 1. Without RBAC permission, creating a voucher is rejected with 403
        denied = await user_a_client.post(
            "/api/v1/admin/vouchers",
            headers={
                "Origin": "https://localhost:3000",
                "X-CSRF-Token": csrf_a,
                "Content-Type": "application/json",
            },
            json={"description": "Unauthorized", "credit_amount_micro": 25_000_000, "max_redemptions": 2},
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "INSUFFICIENT_PERMISSIONS"

        # 2. Grant granular RBAC permissions to manager (without full admin role!)
        mgr_mem = auth_repo.users_by_email["manager@jebrex.local"]
        mgr_mem.permissions = ("vouchers:create", "vouchers:revoke", "vouchers:inspect")  # type: ignore[attr-defined]

        created = await mgr_client.post(
            "/api/v1/admin/vouchers",
            headers={
                "Origin": "https://localhost:3000",
                "X-CSRF-Token": csrf_mgr,
                "Content-Type": "application/json",
            },
            json={
                "prefix": "JBX",
                "description": "قسيمة إطلاق تجريبي مجانية (25 رصيداً)",
                "credit_amount_micro": 25_000_000,
                "max_redemptions": 2,
                "expires_in_days": 30,
            },
        )
        assert created.status_code == 201
        c_body = created.json()
        plain_code = c_body["plaintext_code_once"]
        voucher_id = c_body["voucher"]["id"]
        assert plain_code.startswith("JBX-")

        # Listing vouchers NEVER exposes plaintext code
        listed = await mgr_client.get("/api/v1/admin/vouchers")
        assert listed.status_code == 200
        assert plain_code not in listed.text
        assert listed.json()[0]["code_prefix"].endswith("-****")

        # 3. User A redeems voucher -> 75.00 + 25.00 = 100.00 Credits
        redeem_a = await user_a_client.post(
            "/api/v1/wallet/redeem-voucher",
            headers={
                "Origin": "https://localhost:3000",
                "X-CSRF-Token": csrf_a,
                "Idempotency-Key": "redeem-user-a-001",
                "Content-Type": "application/json",
            },
            json={"code": plain_code.lower().replace("-", " ")},
        )
        assert redeem_a.status_code == 200
        assert redeem_a.json()["available_credits_display"] == "100.00"
        assert redeem_a.json()["idempotent_replay"] is False

        # Exact retry with same Idempotency-Key returns 200 replay without double-crediting
        redeem_a_retry = await user_a_client.post(
            "/api/v1/wallet/redeem-voucher",
            headers={
                "Origin": "https://localhost:3000",
                "X-CSRF-Token": csrf_a,
                "Idempotency-Key": "redeem-user-a-001",
                "Content-Type": "application/json",
            },
            json={"code": plain_code},
        )
        assert redeem_a_retry.status_code == 200
        assert redeem_a_retry.json()["idempotent_replay"] is True
        assert redeem_a_retry.json()["available_micro"] == 100_000_000

        # Second distinct redemption attempt by same User A fails with 409 VOUCHER_ALREADY_REDEEMED
        redeem_a_dup = await user_a_client.post(
            "/api/v1/wallet/redeem-voucher",
            headers={
                "Origin": "https://localhost:3000",
                "X-CSRF-Token": csrf_a,
                "Idempotency-Key": "redeem-user-a-002",
                "Content-Type": "application/json",
            },
            json={"code": plain_code},
        )
        assert redeem_a_dup.status_code == 409
        assert redeem_a_dup.json()["error"]["code"] == "VOUCHER_ALREADY_REDEEMED"

        # 4. Manager revokes the voucher before User B uses the 2nd redemption slot
        revoked = await mgr_client.post(
            f"/api/v1/admin/vouchers/{voucher_id}/revoke",
            headers={
                "Origin": "https://localhost:3000",
                "X-CSRF-Token": csrf_mgr,
                "Content-Type": "application/json",
            },
            json={"reason": "انتهاء حملة الإطلاق التجريبي"},
        )
        assert revoked.status_code == 200
        assert revoked.json()["status"] == "REVOKED"

        # 5. User B attempts to redeem the revoked voucher -> 410 VOUCHER_REVOKED
        redeem_b = await user_b_client.post(
            "/api/v1/wallet/redeem-voucher",
            headers={
                "Origin": "https://localhost:3000",
                "X-CSRF-Token": csrf_b,
                "Idempotency-Key": "redeem-user-b-001",
                "Content-Type": "application/json",
            },
            json={"code": plain_code},
        )
        assert redeem_b.status_code == 410
        assert redeem_b.json()["error"]["code"] == "VOUCHER_REVOKED"
