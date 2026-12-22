"""Applies due order deadlines while the API is awake (docs/TRANSACTIONS_DESIGN.md §4).

Reads already apply a due deadline to the order they show. This covers orders nobody
opens: an unanswered request must refund its buyer and put the item back on sale.
Free hosting sleeps when unused, so this also runs once right after waking up.
"""

import asyncio
import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.db import integration_transaction

logger = logging.getLogger("app.sweeper")

EVERY_SECONDS = 300
BATCH = 50


async def sweep(engine: AsyncEngine) -> int:
    """Apply every due deadline, one order per transaction. Returns how many worked."""
    async with integration_transaction(engine) as conn:
        due = list((await conn.execute(text("select app.orders_due(:n)"), {"n": BATCH})).scalars())
    done = 0
    for order_id in due:
        try:
            async with integration_transaction(engine) as conn:
                await conn.execute(text("select app.order_sweep(:id)"), {"id": order_id})
            done += 1
        except Exception:  # one bad order must not stop the others
            logger.exception("Could not apply the deadline of order %s", order_id)
    return done


async def run(engine: AsyncEngine) -> None:
    while True:
        try:
            if n := await sweep(engine):
                logger.info("Applied %s due order deadlines", n)
        except Exception:  # e.g. the database is still waking up; try again next time
            logger.warning("Order sweep failed", exc_info=True)
        await asyncio.sleep(EVERY_SECONDS)
