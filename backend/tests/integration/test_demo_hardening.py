"""Phase 18: files only reach Storage through the API, and shared demo accounts
can't be locked, renamed away, or deleted by a visitor."""

import io
import uuid

import httpx2
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.core.config import Settings
from app.main import create_app

API = "/api/v1"
WEBP = (
    b"RIFF\x1a\x00\x00\x00WEBPVP8L\x0d\x00\x00\x00/\x00\x00\x00"
    b"\x10\x07\x10\x11\x11\x88\x88\xfe\x07\x00"
)

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def auth(user) -> dict[str, str]:
    return {"Authorization": f"Bearer {user.token}"}


def direct_upload(stack, user, bucket: str, path: str, *, upsert: bool = False):
    """What a visitor could do from the browser console, skipping our API."""
    return httpx2.post(
        f"{stack.api_url}/storage/v1/object/{bucket}/{path}",
        headers={
            "apikey": stack.publishable_key,
            **auth(user),
            "Content-Type": "image/webp",
            "x-upsert": "true" if upsert else "false",
        },
        content=WEBP,
        timeout=10,
    )


@pytest.fixture(scope="module")
def api(stack):
    settings = Settings(
        _env_file=None,
        environment="test",
        supabase_url=stack.api_url,
        supabase_publishable_key=stack.publishable_key,
        supabase_secret_key=stack.secret_key,
        database_url=stack.app_dsn.replace("postgresql://", "postgresql+asyncpg://"),
    )
    with TestClient(create_app(settings)) as client:
        yield client


def put_avatar(api, user):
    buf = io.BytesIO()
    Image.new("RGB", (300, 300), "red").save(buf, "JPEG")
    return api.put(
        f"{API}/me/avatar", headers=auth(user), files={"file": ("a.jpg", buf.getvalue())}
    )


@pytest.mark.parametrize("bucket", ["listing-images", "avatars"])
def test_direct_upload_is_refused_even_in_own_folder(stack, users, bucket):
    alice = users.create("direct")
    res = direct_upload(stack, alice, bucket, f"{alice.id}/{uuid.uuid4()}.webp")
    assert not res.is_success


async def test_uploaded_photo_cannot_be_overwritten_or_replaced(api, db, stack, users):
    alice = users.create("replacer")
    assert put_avatar(api, alice).status_code == 200
    row = await db.admin("select avatar_path from app.profiles where id = $1", alice.id)
    path = row[0]["avatar_path"]
    assert not direct_upload(stack, alice, "avatars", path, upsert=True).is_success
    # Deleting your own file is allowed, but the approval for its path is used up.
    gone = httpx2.request(
        "DELETE",
        f"{stack.api_url}/storage/v1/object/avatars",
        headers={"apikey": stack.publishable_key, **auth(alice)},
        json={"prefixes": [path]},
        timeout=10,
    )
    assert gone.is_success
    assert not direct_upload(stack, alice, "avatars", path).is_success
    assert await db.admin("select 1 from app.upload_grants where path = $1", path) == []


async def test_upload_approval_is_only_for_own_folder_and_private(db, users):
    alice, bob = users.create("granter"), users.create("victim")
    with pytest.raises(Exception, match="own folder"):
        await db.as_user(
            alice, "select app.approve_uploads('avatars', $1::text[])", [f"{bob.id}/x.webp"]
        )
    with pytest.raises(Exception, match="permission denied"):
        await db.as_user(alice, "select * from app.upload_grants")
    with pytest.raises(Exception, match="permission denied"):
        await db.as_user(None, "select app.approve_uploads('avatars', '{x/y.webp}')")


async def test_expired_approval_does_not_work(db, stack, users):
    alice = users.create("late")
    path = f"{alice.id}/{uuid.uuid4()}.webp"
    await db.as_user(alice, "select app.approve_uploads('avatars', $1::text[])", [path])
    await db.admin(
        "update app.upload_grants set created_at = now() - interval '5 minutes' where path = $1",
        path,
    )
    assert not direct_upload(stack, alice, "avatars", path).is_success


async def test_demo_account_cannot_be_deleted_or_locked(api, db, stack, users):
    demo = users.create("demo", app_metadata={"demo": True})
    name = (await db.admin("select username::text u from app.profiles where id = $1", demo.id))[0]
    res = api.request(
        "DELETE", f"{API}/me", headers=auth(demo), json={"confirm_username": name["u"]}
    )
    assert (res.status_code, res.json()["error"]["code"]) == (403, "demo_account")
    for change in ({"password": "another-pass-123"}, {"email": "stolen@example.test"}):
        res = httpx2.put(
            f"{stack.api_url}/auth/v1/user",
            headers={"apikey": stack.publishable_key, **auth(demo)},
            json=change,
            timeout=10,
        )
        assert not res.is_success, change
    # Names and links stay stable: the demo buttons and README point at them.
    res = api.patch(f"{API}/me", headers=auth(demo), json={"username": "hijacked"})
    assert (res.status_code, res.json()["error"]["code"]) == (403, "demo_account")
    assert api.patch(f"{API}/me", headers=auth(demo), json={"bio": "ok"}).status_code == 200
    assert api.get(f"{API}/me", headers=auth(demo)).json()["is_demo"] is True


async def test_normal_account_can_still_change_password(stack, users):
    user = users.create("normal")
    res = httpx2.put(
        f"{stack.api_url}/auth/v1/user",
        headers={"apikey": stack.publishable_key, **auth(user)},
        json={"password": "another-pass-123"},
        timeout=10,
    )
    assert res.is_success, res.text
