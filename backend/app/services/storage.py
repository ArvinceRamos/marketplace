"""Supabase Storage calls made with the caller's own access token.

No secret key is used here. Storage policies only allow writes into a folder
named after the token's user ID, so even a bug in our path building cannot write
into another user's folder.
"""

import logging
import uuid
from collections.abc import Awaitable, Callable

import httpx2
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.errors import AppError

logger = logging.getLogger("app.storage")

# Approves exact paths for upload (SECURITY_PLAN T39). Must commit before the upload
# starts, because Storage checks the approval on its own connection.
Approve = Callable[[str, list[str]], Awaitable[None]]

LISTING_BUCKET = "listing-images"
AVATAR_BUCKET = "avatars"
# Paths contain a random ID and files never change, so caches may keep them.
_CACHE_SECONDS = "31536000"


async def approve_uploads(conn: AsyncConnection, bucket: str, paths: list[str]) -> None:
    await conn.execute(
        text("select app.approve_uploads(:bucket, cast(:paths as text[]))"),
        {"bucket": bucket, "paths": paths},
    )


async def finish_uploads(conn: AsyncConnection, bucket: str, paths: list[str]) -> None:
    """Use up the approvals, in the same transaction that saves the photo."""
    await conn.execute(
        text("select app.finish_uploads(:bucket, cast(:paths as text[]))"),
        {"bucket": bucket, "paths": paths},
    )


def new_name(folder: str | uuid.UUID, prefix: str = "") -> str:
    return f"{folder}/{prefix}{uuid.uuid4().hex}"


class Storage:
    def __init__(self, api_url: str, publishable_key: str, client: httpx2.AsyncClient) -> None:
        self.api_url = api_url.rstrip("/")
        self.publishable_key = publishable_key
        self.client = client

    def _headers(self, token: str) -> dict[str, str]:
        return {"apikey": self.publishable_key, "Authorization": f"Bearer {token}"}

    async def upload(self, token: str, bucket: str, path: str, data: bytes) -> None:
        headers = {
            **self._headers(token),
            "Content-Type": "image/webp",
            "Cache-Control": f"max-age={_CACHE_SECONDS}",
            "x-upsert": "false",
        }
        try:
            res = await self.client.post(
                f"{self.api_url}/object/{bucket}/{path}", content=data, headers=headers
            )
        except httpx2.HTTPError as exc:
            logger.warning("Storage upload failed: %s", type(exc).__name__)
            raise _unavailable() from exc
        if not res.is_success:
            # Body may describe a policy failure; log status only.
            logger.warning("Storage upload rejected with HTTP %s", res.status_code)
            raise _unavailable()

    async def remove(self, token: str, bucket: str, paths: list[str]) -> None:
        """Best effort: a leftover file is harmless; a failed request must not undo the DB."""
        if not paths:
            return
        try:
            res = await self.client.request(
                "DELETE",
                f"{self.api_url}/object/{bucket}",
                json={"prefixes": paths},
                headers=self._headers(token),
            )
            if not res.is_success:
                logger.warning("Storage delete rejected with HTTP %s", res.status_code)
        except httpx2.HTTPError as exc:
            logger.warning("Storage delete failed: %s", type(exc).__name__)

    async def list_files(self, token: str, bucket: str, folder: str, depth: int = 3) -> list[str]:
        """Every file path under `folder` (recursive, up to `depth` levels).
        Storage policies only show the caller's own folder."""
        files: list[str] = []
        offset = 0
        while True:
            try:
                res = await self.client.post(
                    f"{self.api_url}/object/list/{bucket}",
                    json={"prefix": folder, "limit": _LIST_PAGE, "offset": offset},
                    headers=self._headers(token),
                )
            except httpx2.HTTPError as exc:
                logger.warning("Storage list failed: %s", type(exc).__name__)
                raise _cleanup_failed() from exc
            if not res.is_success:
                logger.warning("Storage list rejected with HTTP %s", res.status_code)
                raise _cleanup_failed()
            entries = res.json()
            for entry in entries:
                path = f"{folder}/{entry['name']}"
                if entry.get("id") is not None:
                    files.append(path)
                elif depth > 1:  # a folder
                    files.extend(await self.list_files(token, bucket, path, depth - 1))
            if len(entries) < _LIST_PAGE:
                return files
            offset += _LIST_PAGE

    async def remove_all(self, token: str, bucket: str, paths: list[str]) -> None:
        """Strict delete: any failure raises, so the caller can stop before going on."""
        for start in range(0, len(paths), _LIST_PAGE):
            try:
                res = await self.client.request(
                    "DELETE",
                    f"{self.api_url}/object/{bucket}",
                    json={"prefixes": paths[start : start + _LIST_PAGE]},
                    headers=self._headers(token),
                )
            except httpx2.HTTPError as exc:
                logger.warning("Storage delete failed: %s", type(exc).__name__)
                raise _cleanup_failed() from exc
            if not res.is_success:
                logger.warning("Storage delete rejected with HTTP %s", res.status_code)
                raise _cleanup_failed()


_LIST_PAGE = 1000


def _cleanup_failed() -> AppError:
    return AppError(
        502,
        "storage_unavailable",
        "Could not remove your photos, so your account was not deleted. Please try again.",
    )


def _unavailable() -> AppError:
    return AppError(502, "storage_unavailable", "Could not save the photo. Please try again.")
