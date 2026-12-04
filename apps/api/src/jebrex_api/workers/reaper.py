"""Orphan Credit Reservation Reaper Worker (30s Sweep).

Ensures ZERO stuck user credits in `reserved_micro` if an API worker suffers SIGKILL,
network partition, or crash mid-SSE stream.
"""
from __future__ import annotations

import asyncio
import logging

from jebrex_api.modules.billing.service import BillingService

logger = logging.getLogger("jebrex.reaper")


async def run_reaper_tick(billing_service: BillingService, *, batch_size: int = 100) -> int:
    reaped = await billing_service.reap_orphan_reservations(batch_size=batch_size)
    if reaped > 0:
        logger.warning("Reaped %d expired orphan credit reservations back to available balances.", reaped)
    return reaped


async def run_reaper_loop(
    billing_service: BillingService,
    *,
    interval_seconds: float = 30.0,
    stop_event: asyncio.Event | None = None,
) -> None:
    stopper = stop_event or asyncio.Event()
    while not stopper.is_set():
        try:
            await run_reaper_tick(billing_service)
        except Exception:
            logger.exception("Orphan reservation reaper tick encountered an unexpected error")
        try:
            await asyncio.wait_for(stopper.wait(), timeout=interval_seconds)
        except TimeoutError:
            continue
