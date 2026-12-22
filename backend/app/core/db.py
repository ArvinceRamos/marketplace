"""Database access that keeps Postgres row-level security in force.

FastAPI connects as `api_app`, which has no table privileges of its own. Every
request runs in one transaction that first switches to `anon` or `authenticated`
and stores the verified JWT claims, so RLS policies (via auth.uid()) apply exactly
as they would for that user. Local settings end with the transaction, so pooled
connections never carry one user's identity into another request.
"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from app.core.errors import AppError
from app.core.security import Claims, optional_claims, require_claims


# Switch role and store claims in one round trip. set_config('role', x, true) is
# SET LOCAL ROLE x (same membership check), as PostgREST does it.
# Role names are fixed literals only; never built from input.
def _setup(role: str):
    return text(
        f"select set_config('role', '{role}', true), "
        "set_config('request.jwt.claims', :claims, true)"
    )


_SETUP = {
    "anon": _setup("anon"),
    "authenticated": _setup("authenticated"),
    # Webhooks and demo tools: may only execute the integration functions.
    "app_integrations": _setup("app_integrations"),
}


def create_engine(database_url: str) -> AsyncEngine:
    return create_async_engine(database_url, pool_size=5, max_overflow=5, pool_pre_ping=True)


async def _transaction(request: Request, claims: Claims | None) -> AsyncIterator[AsyncConnection]:
    async with user_transaction(request.app.state.engine, claims) as conn:
        yield conn


@asynccontextmanager
async def user_transaction(
    engine: AsyncEngine | None, claims: Claims | None
) -> AsyncIterator[AsyncConnection]:
    """One transaction as the caller (RLS applies). Request handlers get theirs from
    `Db`/`UserDb`; use this directly only when a step must commit on its own first."""
    if engine is None:
        raise AppError(503, "db_unavailable", "The service is starting up. Try again shortly.")
    role = "authenticated" if claims else "anon"
    async with engine.begin() as conn:  # commits on success, rolls back on error
        await conn.execute(_SETUP[role], {"claims": json.dumps(claims or {"role": "anon"})})
        yield conn


@asynccontextmanager
async def integration_transaction(
    engine: AsyncEngine | None, claims: Claims | None = None
) -> AsyncIterator[AsyncConnection]:
    """A transaction as `app_integrations` (ARCHITECTURE §4). Webhooks pass no claims;
    demo tools pass the verified caller's, so the functions can check who asks."""
    if engine is None:
        raise AppError(503, "db_unavailable", "The service is starting up. Try again shortly.")
    async with engine.begin() as conn:
        await conn.execute(_SETUP["app_integrations"], {"claims": json.dumps(claims or {})})
        yield conn


async def as_caller(request: Request, claims: Claims, step) -> None:
    """Run `step(conn)` in its own transaction that commits before we go on."""
    async with user_transaction(request.app.state.engine, claims) as conn:
        await step(conn)


async def _db(
    request: Request, claims: Annotated[Claims | None, Depends(optional_claims)]
) -> AsyncIterator[AsyncConnection]:
    async for conn in _transaction(request, claims):
        yield conn


async def _user_db(
    request: Request, claims: Annotated[Claims, Depends(require_claims)]
) -> AsyncIterator[AsyncConnection]:
    async for conn in _transaction(request, claims):
        yield conn


# scope="function": commit happens before the response is sent, so a failed
# commit becomes an error response instead of a silent loss.
Db = Annotated[AsyncConnection, Depends(_db, scope="function")]
UserDb = Annotated[AsyncConnection, Depends(_user_db, scope="function")]
