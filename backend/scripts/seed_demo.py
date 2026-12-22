"""Load the demo: fake sellers, listings with photos, orders, and a moderator.

Run from the repo root:  npm run db:demo            (local stack)
                         npm run db:demo -- --hosted <project-ref>
Safe to re-run: it first removes the previous demo accounts (`…@demo.test`) and
everything they made. Other accounts are never touched.
"""

import argparse
import asyncio
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import asyncpg
import httpx2

from app.services.images import ProcessedImage, process_image
from scripts.demo_data import LISTINGS, SELLERS
from scripts.demo_drawings import draw
from scripts.demo_orders import seed_orders, settle_demo_money

REPO_ROOT = Path(__file__).resolve().parents[2]
ADMIN_DSN = os.environ.get(
    "DEMO_ADMIN_DSN", "postgresql://postgres:postgres@127.0.0.1:54422/postgres"
)
DEMO_DOMAIN = "demo.test"
BUCKET = "listing-images"
PHOTO_DIR = Path(__file__).with_name("demo_photos")


@dataclass(frozen=True)
class Target:
    api_url: str
    secret_key: str
    admin_dsn: str
    password: str


def _local_target() -> Target:
    status = _local_status()
    for url in (status["API_URL"], ADMIN_DSN):
        if urlparse(url).hostname not in {"127.0.0.1", "localhost"}:
            sys.exit(f"Refusing to seed non-local host {urlparse(url).hostname!r}.")
    password = os.environ.get("DEMO_PASSWORD") or secrets.token_urlsafe(10)
    return Target(status["API_URL"], status["SECRET_KEY"], ADMIN_DSN, password)


def _hosted_target(ref: str) -> Target:
    """Only with the project named on the command line and in both addresses, so a
    leftover environment variable can't send this to the wrong database."""
    names = ("DEMO_API_URL", "DEMO_SECRET_KEY", "DEMO_ADMIN_DSN", "DEMO_PASSWORD")
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        sys.exit(f"Set {', '.join(missing)} first (README, Demo data on the hosted site).")
    api_url, secret, dsn, password = (os.environ[n] for n in names)
    db = urlparse(dsn)
    if not re.fullmatch(r"[a-z]{20}", ref):
        sys.exit("The project ref is the 20 letters in https://<ref>.supabase.co.")
    if api_url.rstrip("/") != f"https://{ref}.supabase.co":
        sys.exit(f"DEMO_API_URL is not project {ref}.")
    if db.hostname != f"db.{ref}.supabase.co" and db.username != f"postgres.{ref}":
        sys.exit(f"DEMO_ADMIN_DSN is not project {ref}.")
    if len(password) < 8:
        sys.exit("DEMO_PASSWORD needs at least 8 characters.")
    return Target(api_url.rstrip("/"), secret, dsn, password)


def _local_status() -> dict:
    npx = shutil.which("npx")
    if not npx:
        sys.exit("npx not found. Install Node.js.")
    out = subprocess.run(  # noqa: S603 - fixed local command
        [npx, "supabase", "status", "-o", "json"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout
    if "{" not in out:
        sys.exit("Local Supabase is not running. Start it with `npm run db:start`.")
    return json.loads(out[out.index("{") :])


# --- photos ---


def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def _own_photos(title: str) -> list[Path]:
    """Real photos for this listing, if any (see demo_photos/README.md)."""
    pattern = re.compile(rf"{re.escape(slug(title))}(-[2-8])?\.(jpe?g|png|webp)", re.IGNORECASE)
    return sorted(
        (f for f in PHOTO_DIR.iterdir() if pattern.fullmatch(f.name)), key=lambda f: f.stem
    )


def _photos(title: str, category: str, count: int) -> list[ProcessedImage]:
    """Real photos or drawings, through the API's photo pipeline (resized, no metadata)."""
    if own := _own_photos(title):
        return [process_image(f.read_bytes()) for f in own]
    out = []
    for variant in range(count):
        buf = io.BytesIO()
        draw(title, category, variant).save(buf, "PNG")
        out.append(process_image(buf.getvalue()))
    return out


# --- main ------------------------------------------------------------------------------


async def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--hosted", metavar="PROJECT_REF", help="seed the hosted project")
    args = parser.parse_args()
    target = _hosted_target(args.hosted) if args.hosted else _local_target()

    admin_headers = {"apikey": target.secret_key, "Authorization": f"Bearer {target.secret_key}"}
    # No prepared-statement cache: the hosted pooler may not support it.
    db = await asyncpg.connect(target.admin_dsn, statement_cache_size=0)
    http = httpx2.Client(base_url=target.api_url, headers=admin_headers, timeout=120)
    try:
        await _check_ready(db)  # before removing anything
        await _remove_previous(db, http)
        seller_ids = await _create_sellers(db, http, target.password)
        for n, row in enumerate(LISTINGS):
            await _create_listing(db, http, seller_ids, n, row)
        print(f"Created {len(seller_ids)} demo sellers and {len(LISTINGS)} listings.")
        await seed_orders(db, http, seller_ids, target.password)
        print(f"Demo accounts sign in as <username>@{DEMO_DOMAIN}.")
        if not args.hosted:
            print(f"Password (local only): {target.password}")
    finally:
        http.close()
        await db.close()


async def _check_ready(db: asyncpg.Connection) -> None:
    """Every category and city the demo uses must exist, and migrations must be current."""
    have = {r["slug"] for r in await db.fetch("select slug from app.categories")}
    cities = {r["slug"] for r in await db.fetch("select slug from app.locations")}
    missing = ({row[1] for row in LISTINGS} - have) | (
        ({row[5] for row in LISTINGS} | {s[2] for s in SELLERS}) - cities
    )
    if missing:
        sys.exit(f"Missing categories or cities: {', '.join(sorted(missing))}.")
    if not await db.fetchval("select to_regprocedure('app.order_accept(uuid)') is not null"):
        sys.exit("Apply the migrations first (20261224000200_seller_accept.sql is missing).")


async def _remove_previous(db: asyncpg.Connection, http: httpx2.Client) -> None:
    users = await db.fetch("select id from auth.users where email like $1", f"%@{DEMO_DOMAIN}")
    if not users:
        return
    ids = [u["id"] for u in users]
    await settle_demo_money(db, ids)
    files = await db.fetch(
        "select bucket_id, name from storage.objects "
        "where split_part(name, '/', 1) = any($1::text[]) order by bucket_id",
        [str(i) for i in ids],
    )
    for bucket in {f["bucket_id"] for f in files}:
        names = [f["name"] for f in files if f["bucket_id"] == bucket]
        for start in range(0, len(names), 20):  # small batches: Storage deletes are slow
            http.request(
                "DELETE",
                f"/storage/v1/object/{bucket}",
                json={"prefixes": names[start : start + 20]},
            ).raise_for_status()
    for uid in ids:
        http.delete(f"/auth/v1/admin/users/{uid}").raise_for_status()
    print(f"Removed {len(ids)} previous demo users.")


async def _create_sellers(
    db: asyncpg.Connection, http: httpx2.Client, password: str
) -> list[uuid.UUID]:
    ids = []
    for username, display_name, city, bio in SELLERS:
        res = http.post(
            "/auth/v1/admin/users",
            json={
                "email": f"{username}@{DEMO_DOMAIN}",
                "password": password,
                "email_confirm": True,
                "user_metadata": {"age_confirmed": True},
                "app_metadata": {"demo": True},  # shared: login and account can't change
            },
        )
        res.raise_for_status()
        uid = uuid.UUID(res.json()["id"])
        await db.execute(
            "update app.profiles set username = $2, display_name = $3, bio = $4, "
            "city_id = (select id from app.locations where slug = $5) where id = $1",
            uid,
            username,
            display_name,
            bio,
            city,
        )
        # Spread "joined" dates over the past year (guard triggers skipped).
        async with db.transaction():
            await db.execute("set local session_replication_role = replica")
            await db.execute(
                "update app.profiles set created_at = now() - make_interval(days => $2) "
                "where id = $1",
                uid,
                30 + len(ids) * 37,
            )
        ids.append(uid)
    return ids


def _size(category: str, title: str, n: int) -> str | None:
    """A size that matches the title when it names one (fake data, local only)."""
    if category in ("womens-fashion", "mens-fashion"):
        found = re.search(r"\bsize (XXS|XS|S|M|L|XL|XXL)\b", title)
        return found.group(1) if found else ("S", "M", "L")[n % 3]
    if category == "shoes":
        if found := re.search(r"\bEU (\d{2})\b", title):
            return f"EU {found.group(1)}"
        if found := re.search(r"\bUS (\d{1,2})\b", title):
            return f"EU {int(found.group(1)) + 33}"  # rough men's US -> EU
        return f"EU {37 + n % 6}"
    if category == "kids-clothing":
        return ("1-2 years", "3-4 years", "5-6 years")[n % 3]
    return None


def _deal_options(meetup: bool, delivery: bool, n: int) -> tuple[list[str], list[str]]:
    payments = ["gcash"] + (["maya"] if n % 2 == 0 else []) + (["cash"] if meetup else [])
    if delivery and n % 3 == 0:
        payments.append("cod")
    couriers = [["jnt"], ["jnt", "flash"], ["lalamove", "grab"], ["lbc"]][n % 4] if delivery else []
    return payments, couriers


async def _create_listing(db, http, seller_ids, n, row) -> None:
    (seller, category, title, pesos, condition, city, meetup, delivery, note, status, desc) = row
    seller_id = seller_ids[seller]
    payments, couriers = _deal_options(meetup, delivery, n)
    listing_id = await db.fetchval(
        """insert into app.listings (seller_id, category_id, city_id, title, description,
             price_centavos, condition, meetup, delivery, deal_note, size, payment_methods,
             couriers)
           values ($1, (select id from app.categories where slug = $2),
                   (select id from app.locations where slug = $3), $4, $5, $6, $7, $8, $9, $10,
                   $11, $12, $13)
           returning id""",
        seller_id,
        category,
        city,
        title,
        desc,
        pesos * 100,
        condition,
        meetup,
        delivery,
        note,
        _size(category, title, n),
        payments,
        couriers,
    )
    for pos, photo in enumerate(_photos(title, category, 1 + n % 3)):
        base = f"{seller_id}/{listing_id}/{uuid.uuid4().hex}"
        for suffix, data in (("full", photo.full), ("thumb", photo.thumb)):
            http.post(
                f"/storage/v1/object/{BUCKET}/{base}-{suffix}.webp",
                content=data,
                headers={
                    "Content-Type": "image/webp",
                    "Cache-Control": "max-age=31536000",
                    "x-upsert": "false",
                },
            ).raise_for_status()
        await db.execute(
            """insert into app.listing_images
                 (listing_id, position, full_path, thumb_path, width, height)
               values ($1, $2, $3, $4, $5, $6)""",
            listing_id,
            pos,
            f"{base}-full.webp",
            f"{base}-thumb.webp",
            photo.width,
            photo.height,
        )
    if status != "draft":
        await db.execute("update app.listings set status = 'active' where id = $1", listing_id)
    if status in ("paused", "sold"):
        await db.execute("update app.listings set status = $2 where id = $1", listing_id, status)
    # Backdate publish times so "newest" sorting looks natural. Guard triggers would
    # reset timestamps, so they are skipped for this one update.
    async with db.transaction():
        await db.execute("set local session_replication_role = replica")
        await db.execute(
            "update app.listings set published_at = now() - make_interval(hours => $2), "
            "created_at = now() - make_interval(hours => $2) where id = $1",
            listing_id,
            # Listings with real photos are the newest, so they lead the home page.
            3 + n if _own_photos(title) else 72 + n * 11,
        )


if __name__ == "__main__":
    asyncio.run(main())
