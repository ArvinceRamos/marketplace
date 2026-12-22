"""Phase 19: the seller accepts before an order goes ahead (SECURITY_PLAN T41-T43).

TEST MODE: all money here is simulated.
"""

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest

from app.core.db import create_engine
from app.services.sweeper import sweep

from .helpers import PERMISSION_DENIED, expect_error
from .test_api_orders import (
    API,
    FEE,
    PRICE,
    accept,
    auth,
    buy,
    code,
    ledger_sum,
    listing_with_options,
    orders_client,
    pay,
    place,
)

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture(scope="module")
def api(stack):
    yield from orders_client(stack)


def get(api, user, oid):
    return api.get(f"{API}/orders/{oid}", headers=auth(user)).json()


def post(api, user, path, body=None):
    return api.post(f"{API}{path}", headers=auth(user), json=body)


def listing_status(api, listing) -> str:
    return api.get(f"{API}/listings/{listing}").json()["status"]


def found(api, seller_name, listing) -> bool:
    res = api.get(f"{API}/profiles/{seller_name}/listings")
    assert res.status_code == 200, res.text
    return str(listing) in [i["id"] for i in res.json()["items"]]


def username(api, user) -> str:
    return api.get(f"{API}/me", headers=auth(user)).json()["username"]


def notes(api, user, conversation_id) -> list[dict]:
    res = api.get(f"{API}/conversations/{conversation_id}/messages", headers=auth(user))
    return [m for m in res.json()["items"] if m["kind"] == "system"]


# --- cash and COD: a request, not a sale ----------------------------------------------


async def test_cash_request_keeps_the_item_listed_until_one_is_accepted(api, db, users):
    seller, anna, ben = users.create("seller"), users.create("anna"), users.create("ben")
    listing = await listing_with_options(db, seller)
    name = username(api, seller)

    first = place(api, anna, listing, payment="cash").json()
    assert (first["status"], first["actions"]) == ("requested", ["cancel", "fast_forward"])
    assert first["handover_code"] is None and first["meet_by"] is None
    wait = datetime.fromisoformat(first["accept_by"]) - datetime.now(UTC)
    assert timedelta(hours=23) < wait <= timedelta(hours=24)
    assert listing_status(api, listing) == "active" and found(api, name, listing)

    second = place(api, ben, listing, payment="cash").json()  # others may still ask
    assert second["status"] == "requested"
    res = place(api, anna, listing, payment="cash")
    assert (res.status_code, code(res)) == (409, "already_ordered")
    res = api.get(f"{API}/listings/{listing}/checkout", headers=auth(anna))
    assert (res.status_code, code(res)) == (409, "already_ordered")

    # Only the seller answers.
    for action in ("accept", "decline", "no-show"):
        res = post(api, anna, f"/orders/{first['id']}/{action}")
        assert (res.status_code, code(res)) == (403, "not_seller"), action
    assert post(api, ben, f"/orders/{first['id']}/accept").status_code == 404

    view = get(api, seller, second["id"])
    assert view["actions"] == ["accept", "decline"]
    order = accept(api, seller, second["id"])
    assert (order["status"], order["actions"][:2]) == ("confirmed", ["handover", "no_show"])
    assert listing_status(api, listing) == "reserved" and not found(api, name, listing)
    assert get(api, ben, second["id"])["handover_code"]

    # The other buyer is told, and can't be accepted any more.
    lost = get(api, anna, first["id"])
    assert (lost["status"], lost["cancel_reason"]) == ("cancelled", "unavailable")
    res = post(api, seller, f"/orders/{first['id']}/accept")
    assert (res.status_code, code(res)) == (409, "not_waiting")
    # A closed request doesn't free the item reserved for someone else.
    assert listing_status(api, listing) == "reserved"


async def test_declining_or_withdrawing_a_request_leaves_the_item_on_sale(api, db, users):
    seller, buyer = users.create("seller"), users.create("buyer")
    listing = await listing_with_options(db, seller)
    oid = place(api, buyer, listing, payment="cash").json()["id"]
    res = post(api, seller, f"/orders/{oid}/decline")
    assert (res.json()["status"], res.json()["cancel_reason"]) == ("cancelled", "declined")
    assert listing_status(api, listing) == "active"

    oid = place(api, buyer, listing, payment="cash").json()["id"]  # asking again is allowed
    res = post(api, buyer, f"/orders/{oid}/cancel")
    assert (res.json()["status"], res.json()["cancel_reason"]) == ("cancelled", "buyer")
    res = post(api, seller, f"/orders/{oid}/decline")
    assert (res.status_code, code(res)) == (409, "not_waiting")


async def test_withdrawn_request_does_not_free_an_item_reserved_for_another(api, db, users):
    """The old rule freed the listing on any cancel. Requests don't hold it, so the
    database must check who does. Set up by hand: the API never leaves both open."""
    seller, anna, ben = users.create("seller"), users.create("anna"), users.create("ben")
    listing = await listing_with_options(db, seller)
    waiting = place(api, anna, listing, payment="cash").json()["id"]
    winner = buy(api, seller, ben, listing, payment="cash")["id"]
    await db.admin(
        """update app.orders set status = 'requested', cancel_reason = null, cancelled_at = null,
                  accept_by = now() + interval '1 day' where id = $1""",
        uuid.UUID(waiting),
    )
    assert get(api, anna, waiting)["status"] == "requested"
    assert post(api, anna, f"/orders/{waiting}/cancel").status_code == 200
    assert listing_status(api, listing) == "reserved"
    assert get(api, ben, winner)["status"] == "confirmed"


@pytest.mark.parametrize("change", ["paused", "sold", "deleted", "hidden"])
async def test_requests_end_when_the_listing_goes_away(api, db, users, change):
    seller, buyer, payer = users.create("seller"), users.create("buyer"), users.create("payer")
    listing = await listing_with_options(db, seller)
    asked = place(api, buyer, listing, payment="cash").json()["id"]
    unpaid = place(api, payer, listing).json()["id"]
    if change == "hidden":
        await db.admin("update app.listings set moderation = 'hidden' where id = $1", listing)
    elif change == "deleted":
        assert api.delete(f"{API}/listings/{listing}", headers=auth(seller)).status_code == 204
    else:
        res = post(api, seller, f"/listings/{listing}/status", {"status": change})
        assert res.status_code == 200, res.text
    for user, oid in ((buyer, asked), (payer, unpaid)):
        order = get(api, user, oid)
        assert (order["status"], order["cancel_reason"]) == ("cancelled", "unavailable")


# --- online: reserved when paid, refunded when the seller says no ------------------------


async def test_paid_request_declined_or_unanswered_is_refunded(api, db, users):
    seller, buyer = users.create("seller"), users.create("buyer")
    listing = await listing_with_options(db, seller)

    def paid_order():
        oid = place(api, buyer, listing).json()["id"]
        assert pay(api, buyer, oid)[1] == "paid"
        assert listing_status(api, listing) == "reserved"
        return oid

    async def refunded(oid, reason):
        order = get(api, buyer, oid)
        assert (order["status"], order["cancel_reason"]) == ("cancelled", reason)
        assert order["refunded_at"] and order["payment_status"] == "refunded"
        assert await ledger_sum(db, uuid.UUID(oid), "escrow") == 0
        assert await ledger_sum(db, uuid.UUID(oid), "external") == 0
        assert listing_status(api, listing) == "active"

    oid = paid_order()
    assert await ledger_sum(db, uuid.UUID(oid), "escrow") == PRICE + FEE
    for path in ("ship", "handover"):  # nothing goes ahead before the answer
        body = {"code": "123456"} if path == "handover" else None
        assert post(api, seller, f"/orders/{oid}/{path}", body).status_code == 409
    assert post(api, seller, f"/orders/{oid}/cancel").status_code == 409  # decline instead
    assert post(api, seller, f"/orders/{oid}/decline").status_code == 200
    await refunded(oid, "declined")

    oid = paid_order()  # a paid meetup can be cancelled by the buyer until it is accepted
    assert post(api, buyer, f"/orders/{oid}/cancel").status_code == 200
    await refunded(oid, "buyer")

    oid = paid_order()
    res = post(api, seller, f"/demo/orders/{oid}/fast-forward")
    assert (res.status_code, code(res)) == (403, "cannot_skip")
    assert "fast_forward" not in get(api, seller, oid)["actions"]
    assert post(api, buyer, f"/demo/orders/{oid}/fast-forward").status_code == 200
    await refunded(oid, "no_answer")


async def test_second_payment_is_refunded(api, db, users):
    seller, fast, slow = users.create("seller"), users.create("fast"), users.create("slow")
    listing = await listing_with_options(db, seller)
    first = place(api, fast, listing).json()["id"]
    second = place(api, slow, listing).json()["id"]
    url = post(api, slow, f"/orders/{second}/pay").json()["checkout_url"]
    pay(api, fast, first)

    done = post(
        api,
        slow,
        f"/mock-pay/sessions/{url.rsplit('/', 1)[-1]}/complete",
        {"outcome": "success"},
    )
    assert done.json()["result"] == "refunded"
    lost = get(api, slow, second)
    assert (lost["status"], lost["cancel_reason"]) == ("cancelled", "unavailable")
    assert lost["payment_status"] == "refunded" and lost["refunded_at"]
    assert await ledger_sum(db, uuid.UUID(second), "external") == 0
    kinds = [e["kind"] for e in api.get(f"{API}/me/wallet", headers=auth(slow)).json()["entries"]]
    assert kinds == ["refund", "payment"]
    assert get(api, fast, first)["status"] == "requested"
    assert listing_status(api, listing) == "reserved"


async def test_two_payments_in_flight_at_once(api, db, stack, users):
    """The second payment starts before the first commits: it waits, then is refunded."""
    seller, a, b = users.create("seller"), users.create("a"), users.create("b")
    listing = await listing_with_options(db, seller)
    orders = [place(api, u, listing).json()["id"] for u in (a, b)]
    refs = [
        post(api, u, f"/orders/{oid}/pay").json()["checkout_url"].rsplit("/", 1)[-1]
        for u, oid in zip((a, b), orders, strict=True)
    ]
    sql = "select app.payment_succeeded('mock', $1, $2, $3)"
    one, two = [await asyncpg.connect(stack.admin_dsn) for _ in range(2)]
    try:
        tx = one.transaction()
        await tx.start()
        won = await one.fetchval(sql, f"evt_{uuid.uuid4().hex}", refs[0], PRICE + FEE)
        waiting = asyncio.create_task(
            two.fetchval(sql, f"evt_{uuid.uuid4().hex}", refs[1], PRICE + FEE)
        )
        await asyncio.sleep(0.5)
        assert not waiting.done()  # blocked on the listing lock
        await tx.commit()
        lost = await asyncio.wait_for(waiting, 10)
    finally:
        await one.close()
        await two.close()
    assert (won, lost) == ("paid", "refunded")
    assert await ledger_sum(db, uuid.UUID(orders[0]), "escrow") == PRICE + FEE
    assert await ledger_sum(db, uuid.UUID(orders[1]), "escrow") == 0


async def test_parallel_payments_and_accepts_never_deadlock(api, db, users):
    """Real parallel requests: exactly one order wins each round, and nothing errors."""
    seller = users.create("seller")
    buyers = [users.create(f"p{i}") for i in range(4)]
    with ThreadPoolExecutor(8) as pool:
        for _ in range(5):
            listing = await listing_with_options(db, seller)
            paying, asking = buyers[:2], buyers[2:]
            paid = [place(api, u, listing).json()["id"] for u in paying]
            asked = [place(api, u, listing, payment="cash").json()["id"] for u in asking]
            refs = [
                post(api, u, f"/orders/{o}/pay").json()["checkout_url"].rsplit("/", 1)[-1]
                for u, o in zip(paying, paid, strict=True)
            ]
            jobs = [
                pool.submit(
                    post, api, u, f"/mock-pay/sessions/{r}/complete", {"outcome": "success"}
                )
                for u, r in zip(paying, refs, strict=True)
            ]
            jobs += [pool.submit(post, api, seller, f"/orders/{o}/accept") for o in asked]
            jobs += [pool.submit(post, api, asking[0], f"/orders/{asked[0]}/cancel")]
            codes = [j.result(30).status_code for j in jobs]
            assert set(codes) <= {200, 409}, codes  # never a 500 (deadlock)

            views = [get(api, seller, o) for o in paid + asked]
            holding = [v for v in views if v["status"] in ("requested", "confirmed")]
            if len(holding) == 0:  # the accepted buyer cancelled at the same moment
                assert listing_status(api, listing) == "active"
                continue
            assert len(holding) == 1
            assert listing_status(api, listing) == "reserved"
            held = [await ledger_sum(db, uuid.UUID(o), "escrow") for o in paid]
            assert sum(h > 0 for h in held) == (holding[0]["payment_method"] == "online")
            for u, o in zip(paying + asking, paid + asked, strict=True):  # free their slots
                if get(api, u, o)["status"] in ("requested", "confirmed"):
                    who = seller if get(api, u, o)["status"] == "confirmed" else u
                    post(api, who, f"/orders/{o}/cancel")


# --- limits on buyers (T42) ---------------------------------------------------------------


async def test_three_open_requests_at_most(api, db, users):
    seller, buyer = users.create("seller"), users.create("buyer")
    listings = [await listing_with_options(db, seller) for _ in range(4)]
    first = place(api, buyer, listings[0]).json()["id"]
    pay(api, buyer, first)  # paid with test money, still waiting: counts
    place(api, buyer, listings[1])  # unpaid checkout: counts
    place(api, buyer, listings[2], payment="cash")
    res = place(api, buyer, listings[3], payment="cash")
    assert (res.status_code, code(res)) == (409, "too_many_open_orders")
    accept(api, seller, first)  # accepted and paid: a real order, no longer counted
    assert place(api, buyer, listings[3], payment="cash").status_code == 201


async def test_backing_out_on_three_sellers_pauses_cash_and_cod(api, db, users):
    buyer = users.create("flaky")
    sellers = [users.create(f"s{i}") for i in range(3)]

    async def accepted(seller):
        listing = await listing_with_options(db, seller)
        return buy(api, seller, buyer, listing, payment="cash")["id"]

    # The same seller twice counts once, so one seller can't pause a buyer alone.
    for _ in range(3):
        oid = await accepted(sellers[0])
        res = post(api, sellers[0], f"/orders/{oid}/no-show")
        assert (res.json()["status"], res.json()["cancel_reason"]) == ("cancelled", "no_show")
    oid = await accepted(sellers[1])
    post(api, buyer, f"/orders/{oid}/cancel")

    # The next seller sees the record before deciding.
    listing = await listing_with_options(db, sellers[2])
    oid = place(api, buyer, listing, payment="cash").json()["id"]
    record = get(api, sellers[2], oid)["buyer_record"]
    assert (record["backed_out"], record["completed_orders"], record["rating_count"]) == (4, 0, 0)
    assert get(api, buyer, oid)["buyer_record"] is None
    accept(api, sellers[2], oid)
    assert get(api, sellers[2], oid)["buyer_record"] is None  # only while deciding
    post(api, buyer, f"/orders/{oid}/cancel")

    fresh = await listing_with_options(db, sellers[2])
    res = place(api, buyer, fresh, payment="cash")
    assert (res.status_code, code(res)) == (409, "cash_paused")
    options = api.get(f"{API}/listings/{fresh}/checkout", headers=auth(buyer)).json()
    assert options["cash_paused"] is True
    assert options["payment_methods"] == {"meetup": ["online"], "delivery": ["online"]}
    assert place(api, buyer, fresh).status_code == 201  # paying online still works
    # It wears off after 30 days.
    await db.admin(
        "update app.orders set cancelled_at = now() - interval '31 days' where buyer_id = $1",
        buyer.id,
    )
    other = await listing_with_options(db, sellers[2])
    assert place(api, buyer, other, payment="cash").status_code == 201


async def test_no_show_is_for_accepted_cash_meetups(api, db, users):
    seller, buyer = users.create("seller"), users.create("buyer")
    listing = await listing_with_options(db, seller)
    oid = place(api, buyer, listing, payment="cash").json()["id"]
    res = post(api, seller, f"/orders/{oid}/no-show")
    assert (res.status_code, code(res)) == (409, "cannot_report")  # not accepted yet
    accept(api, seller, oid)
    assert post(api, seller, f"/orders/{oid}/no-show").status_code == 200
    assert listing_status(api, listing) == "active"

    paid = buy(api, seller, buyer, listing)
    res = post(api, seller, f"/orders/{paid['id']}/no-show")
    assert (res.status_code, code(res)) == (409, "cannot_report")  # paid: cancel or report


async def test_blocked_or_restricted_users_cannot_be_accepted(api, db, users):
    seller, buyer = users.create("seller"), users.create("buyer")
    listing = await listing_with_options(db, seller)
    oid = place(api, buyer, listing, payment="cash").json()["id"]
    await db.admin("update app.profiles set restricted_at = now() where id = $1", buyer.id)
    res = post(api, seller, f"/orders/{oid}/accept")
    assert (res.status_code, code(res)) == (409, "cannot_accept")
    await db.admin("update app.profiles set restricted_at = null where id = $1", buyer.id)
    await db.admin("update app.profiles set restricted_at = now() where id = $1", seller.id)
    res = post(api, seller, f"/orders/{oid}/accept")
    assert (res.status_code, code(res)) == (403, "restricted")
    await db.admin("update app.profiles set restricted_at = null where id = $1", seller.id)

    # Blocked while a payment is on its way: no order, money back.
    payer = users.create("payer")
    unpaid = place(api, payer, listing).json()["id"]
    await db.admin(
        "insert into app.blocked_users (blocker_id, blocked_id) values ($1, $2)",
        seller.id,
        payer.id,
    )
    assert pay(api, payer, unpaid)[1] == "refunded"
    assert get(api, payer, unpaid)["status"] == "cancelled"
    assert listing_status(api, listing) == "active"


# --- the seller hears about it ------------------------------------------------------------


async def test_a_request_opens_a_chat_with_an_unread_note(api, db, users):
    seller, buyer = users.create("seller"), users.create("buyer")
    listing = await listing_with_options(db, seller)

    def unread(user):
        return api.get(f"{API}/me/unread-count", headers=auth(user)).json()["unread"]

    unpaid = place(api, buyer, listing).json()
    assert unread(seller) == 0  # an unpaid checkout is not the seller's business
    pay(api, buyer, unpaid["id"])
    assert unread(seller) == 1
    order = get(api, seller, unpaid["id"])
    conv = order["conversation_id"]
    assert conv and conv == get(api, buyer, unpaid["id"])["conversation_id"]
    assert post(api, seller, f"/conversations/{conv}/messages", {"body": "Hi!"}).status_code == 201

    accept(api, seller, unpaid["id"])
    post(api, seller, f"/orders/{unpaid['id']}/cancel")
    seen = notes(api, buyer, conv)
    assert [m["body"] for m in seen] == [
        "Paid request to buy sent",
        "Order accepted by the seller",
        "Order cancelled by the seller",
    ]
    assert {m["order_id"] for m in seen} == {unpaid["id"]}
    assert unread(buyer) == 3  # "Hi!" and the seller's two steps
    # Users can't write order notes themselves.
    await expect_error(
        db.as_user(
            buyer,
            """insert into app.messages (conversation_id, sender_id, kind, body, order_id)
               values ($1, $2, 'text', 'x', $3)""",
            uuid.UUID(conv),
            buyer.id,
            uuid.UUID(unpaid["id"]),
        ),
        PERMISSION_DENIED,
    )


# --- deadlines without a visitor ------------------------------------------------------------


async def test_sweep_refunds_unanswered_orders_nobody_opens(api, db, users):
    seller, buyer = users.create("seller"), users.create("buyer")
    listing = await listing_with_options(db, seller)
    name = username(api, seller)
    oid = place(api, buyer, listing).json()["id"]
    pay(api, buyer, oid)
    await db.admin(
        "update app.orders set accept_by = now() - interval '1 minute' where id = $1",
        uuid.UUID(oid),
    )
    assert not found(api, name, listing)  # search alone applies no timers

    engine = create_engine(api.app.state.settings.database_url)
    try:
        assert await sweep(engine) >= 1
    finally:
        await engine.dispose()
    rows = await db.admin(
        "select status::text as s, cancel_reason as r from app.orders where id = $1", uuid.UUID(oid)
    )
    assert (rows[0]["s"], rows[0]["r"]) == ("cancelled", "no_answer")
    assert await ledger_sum(db, uuid.UUID(oid), "escrow") == 0
    assert found(api, name, listing)


# --- who may call what (T41, T43) -------------------------------------------------------------


async def test_internal_functions_are_not_callable(db, users):
    user = users.create("curious")
    some = uuid.uuid4()
    for sql in (
        "select app.order_set_confirmed($1)",
        "select app.order_set_requested($1)",
        "select app.order_set_cancelled($1, 'buyer')",
        "select app.order_sweep($1)",
        "select app.demo_accept($1)",
        "select app.cash_paused($1)",
        "select app.is_demo_account($1)",
    ):
        await expect_error(db.as_user(user, sql, some), PERMISSION_DENIED)
    await expect_error(db.as_user(user, "select app.orders_due(5)"), PERMISSION_DENIED)
    await expect_error(db.as_user(None, "select app.order_accept($1)", some), PERMISSION_DENIED)
    # Someone else's order shows no buyer record.
    assert await db.as_user(user, "select * from app.order_buyer_record($1)", some) == []


async def test_demo_accept_works_only_for_demo_sellers(api, db, users):
    real, buyer = users.create("real"), users.create("buyer")
    demo = users.create("demo", app_metadata={"demo": True})
    listing = await listing_with_options(db, real)
    oid = place(api, buyer, listing, payment="cash").json()["id"]
    assert "demo_accept" not in get(api, buyer, oid)["actions"]
    res = post(api, buyer, f"/demo/orders/{oid}/accept")
    assert (res.status_code, code(res)) == (403, "cannot_accept_for_seller")
    assert get(api, buyer, oid)["status"] == "requested"

    listing = await listing_with_options(db, demo)
    oid = place(api, buyer, listing, payment="cash").json()["id"]
    assert "demo_accept" in get(api, buyer, oid)["actions"]
    stranger = users.create("stranger")
    assert post(api, stranger, f"/demo/orders/{oid}/accept").status_code == 404
    res = post(api, buyer, f"/demo/orders/{oid}/accept")
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "confirmed"


async def test_requests_from_buyers_do_not_block_closing_the_account(api, db, users):
    seller, buyer = users.create("seller"), users.create("buyer")
    listing = await listing_with_options(db, seller)
    oid = place(api, buyer, listing, payment="cash").json()["id"]
    res = api.request(
        "DELETE",
        f"{API}/me",
        headers=auth(seller),
        json={"confirm_username": username(api, seller)},
    )
    assert res.status_code == 204, res.text
    order = get(api, buyer, oid)
    assert (order["status"], order["cancel_reason"]) == ("cancelled", "unavailable")


async def test_one_holder_per_listing_even_by_hand(db, api, users):
    """Second wall: the index refuses a second holder, whatever the code does."""
    seller, a, b = users.create("seller"), users.create("a"), users.create("b")
    listing = await listing_with_options(db, seller)
    first = buy(api, seller, a, listing, payment="cash")
    other = await listing_with_options(db, seller)
    second = buy(api, seller, b, other, payment="cash")
    await expect_error(
        db.admin(
            "update app.orders set listing_id = $1 where id = $2", listing, uuid.UUID(second["id"])
        ),
        "23505",
    )
    assert first["status"] == "confirmed"
