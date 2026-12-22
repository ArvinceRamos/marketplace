# Transactions Design (orders, simulated payments, fulfilment, disputes)

Last updated: 2026-12-23 · Status: built in Phases 10–12 (migrations `20261013000400`–`700`);
Phase 14 audit fixes in `20261014000100` (see `docs/AUDIT_2026-10-13.md`);
Phase 19 seller accept in `20261224000100`–`200`.
Differences from the first design: a dispute refund marks the item **sold** (the buyer keeps it;
no returns), and errors from the money functions use SQLSTATE `MKnnn` with a hint (mapped by the API).
Research behind it: `docs/research/TRANSACTIONS_RESEARCH.md`.

> **Test mode only.** Every payment, payout, shipping label, and tracking update in this app is
> simulated. No real money moves, no card or bank details are ever asked for, and no courier is
> contacted. Every page that shows money says so.

## 1. Decisions (approved 2026-10-13)
| # | Decision | Why |
|---|---|---|
| D1 | Built-in **mock provider** ("MockPay"), behind a provider interface | ₱0, works offline and in CI. A real PH provider (e.g. PayMongo test mode) can be added later without changing orders or the ledger |
| D2 | Include simulated **COD** | Common in PH; shows a second money path (courier remits to the seller) |
| D3 | Buyer fee **₱15 + 5%** of the item price on online payments; seller fee ₱0 | Mirrors Vinted's model; demo numbers only |
| D4 | Keep chat deals (Phases 5–7) unchanged; orders are an extra "Buy" path | Carousell PH style stays; the protected checkout is an add-on |
| D5 | Timers are **lazy** (checked when someone reads an order), like `expire_stale_offers`; since Phase 19 the API also sweeps due orders every 5 minutes while it is awake | No background workers on the free plan; an unanswered request must not stay open because nobody looks |
| D6 | Money rules live in **Postgres `security definer` functions**; users get no write grants on order/payment/ledger tables | One place enforces state, amounts, and locks; RLS still limits reads |
| D7 | Webhooks run as a new role **`app_integrations`** (execute-only on integration functions) | No user identity on a webhook; no BYPASSRLS; no secret key |
| D8 | Admin = `app_metadata.role = 'admin'` in the verified token; every admin action goes through a definer function that writes an audit row | Users can't edit `app_metadata`; actions are traceable |
| D9 | Out of scope: returns, partial refunds, KYC, real labels, lockers, BNPL, chat link-blocking | Keeps Phases 10–12 small; listed in KNOWN_LIMITATIONS |

## 2. Order types
An order is one buyer buying one listing. Price = the listing price, or the buyer's own
**accepted offer** on that listing (offer ID is passed; amount is read from the database).

| Fulfilment | Payment | Money held in app? | Completes when | Buyer protection |
|---|---|---|---|---|
| Meetup | Online (MockPay) | Yes (escrow) | Seller enters the buyer's **handover code** | Yes: the buyer gives the code only after inspecting |
| Meetup | Cash | No | Seller enters the handover code | No (records the deal; unlocks reviews) |
| Delivery | Online (MockPay) | Yes (escrow) | Buyer taps "Everything is OK", or 2 days after delivery | Yes: dispute window |
| Delivery | COD | No (courier collects) | Courier marks delivered → courier remits to seller | No |

Allowed options come from the listing: meetup/delivery flags; cash only if the listing accepts
`cash`; COD only if it accepts `cod`; online is always offered. A delivery order needs a courier;
if the listing names couriers, it must be one of them, otherwise any of the five.

## 3. Amounts (all integer centavos, computed by the database)
- `item_price` = listing price or accepted offer amount.
- `shipping_fee` (delivery only, demo flat rates): J&T ₱120, Flash ₱110, LBC ₱180, Lalamove ₱250,
  Grab ₱250. Meetup: ₱0.
- `buyer_fee` (online only) = 1,500 + round(item_price × 5 / 100), rounded half up to the centavo.
  Cash and COD: ₱0.
- `total` = item_price + shipping_fee + buyer_fee. Requests never carry amounts (unknown fields → 422).

## 4. Order state machine
```mermaid
stateDiagram-v2
  [*] --> pending_payment: Buy (online)
  [*] --> requested: Buy (cash or COD)
  pending_payment --> requested: payment succeeded (webhook), item reserved
  pending_payment --> cancelled: buyer cancels / 30 min pass / item gone
  requested --> confirmed: seller accepts (cash or COD: item reserved now)
  requested --> cancelled: seller declines / buyer cancels / 24 h pass / item gone
  confirmed --> shipped: seller ships (delivery)
  confirmed --> completed: seller enters handover code (meetup)
  confirmed --> cancelled: buyer or seller cancels / no-show / deadline passes
  shipped --> delivered: courier "delivered" (online)
  shipped --> completed: courier "delivered" (COD) / buyer confirms received
  shipped --> disputed: buyer: not received
  delivered --> completed: buyer "Everything is OK" / 2 days pass
  delivered --> disputed: buyer reports a problem (within 2 days)
  disputed --> refunded: seller refunds / admin decides for buyer
  disputed --> completed: buyer withdraws / admin decides for seller
  completed --> [*]
  cancelled --> [*]
  refunded --> [*]
```
### The seller accepts first (Phase 19)
Before, pressing Buy reserved the item at once and the seller was never asked, so anyone could take
items off the market for free. Now:

| | Cash or COD | Online |
|---|---|---|
| Buy | sends a request; the item stays listed, and others may ask too | goes to payment; the item stays listed until paid |
| Reserved when | the seller accepts one request; the others end as `unavailable` | the payment succeeds; the other requests end |
| Seller declines, or 24 h pass | request ends | full refund, item back on sale |

- **Why pay before the answer online:** the money shows the buyer is serious, as on Vinted. Carousell
  SG does the same with a 3-day answer time (`research/TRANSACTIONS_RESEARCH.md` §3).
- **Two payments at the same moment:** the first one locks the listing and wins. The second is
  captured and refunded in full, and its order ends as `unavailable`.
- **Lock order:** listing → its orders → payments and disputes, in every function, so parallel
  payments, accepts, and cancels can't deadlock.
- **Only a holder frees the item:** cancelling a request that never held it changes nothing.
- **A listing that stops being for sale** (paused, sold, deleted, hidden) ends its open requests and
  unpaid checkouts (trigger `listings_close_requests`). Paid requests go on: they hold the item.
- **Limits on buyers:** at most 3 open orders that cost nothing yet (unpaid, waiting, cash, COD).
  Backing out after acceptance (cancel, or a no-show the seller reports) on 3 *different* sellers in
  30 days pauses cash and COD for that buyer; paying online still works.
- **What the seller sees before answering:** the buyer's rating, completed purchases, and how often
  they backed out. The request opens the chat, so the unread badge shows it.

- **Listing effects:** a payment (online) or the seller's yes (cash, COD) sets the listing to
  **`reserved`** (no new
  chats, offers, or orders; pending offers expire as when it leaves `active`). `completed` → listing
  `sold`. `cancelled`/`refunded` → listing back to `active` (if still reserved).
  Only order functions move a listing into or out of `reserved`.
- **Cancel rules:** buyer may cancel in `pending_payment`, `requested`, or `confirmed`; seller
  declines in `requested` and may cancel in `confirmed`. Cancelling a paid order refunds it in full (item, shipping, fee).
  **Phase 14:** a paid meetup in `confirmed` can be cancelled by the seller only, so a buyer can't
  take the item, keep the code, and cancel for a refund.
- **Unpaid holds (Phase 14):** cash and COD orders reserve the listing for 3 days (meet-by or
  ship-by) instead of 7/5, counted from the seller's acceptance.
- **Snapshot (Phase 14):** the order keeps the listing's description and condition at purchase,
  for moderators deciding "not as described". Reserved listings can't be edited (fields or photos).
- **Late payment:** a payment that succeeds after its order was cancelled is captured and refunded
  at once (recorded in the ledger), never silently kept.
- One order holds a listing (partial unique index + listing row lock); one open order per buyer
  and listing (second partial unique index).

### Timers (lazy, D5)
| Timer | Length | On expiry |
|---|---|---|
| `payment_due_at` | 30 min after order | cancelled (`payment_expired`) |
| `accept_by` | 24 h after the request or payment | cancelled (`no_answer`) + refund if paid |
| `ship_by` | 5 days after confirmed (delivery) | cancelled (`not_shipped`) + refund |
| `meet_by` | 7 days after confirmed (meetup) | cancelled (`not_met`) + refund |
| `confirm_by` | 2 days after delivered (online delivery) | completed + release |
| dispute `respond_by` | 48 h after a dispute opens | escalated to admin |
| review window | 30 days after completed | no new reviews |
| review blind period | until both review, or 14 days after completed | reviews become public |

`app.order_tick(order)` applies due timers; the API calls it before every order read or action,
and `app.orders_tick_mine()` before lists. `services/sweeper.py` applies the rest every 5 minutes
(`app.orders_due`, `app.order_sweep`, one order per transaction), and once when the API wakes up.

## 5. Payments (MockPay) and webhooks
```mermaid
sequenceDiagram
  actor Buyer
  participant Web as Next.js
  participant API as FastAPI
  participant Mock as MockPay (app/integrations)
  participant DB as Postgres
  Buyer->>API: POST /orders/{id}/pay
  API->>Mock: create session(order, total)
  API->>DB: app.payment_start(order, 'mock', ref) — amount = order total
  API-->>Web: checkout_url = /pay/mock/{ref}
  Buyer->>Web: MockPay page: "Simulate success" / "Simulate failure"
  Web->>API: POST /mock-pay/sessions/{ref}/complete {outcome}
  API->>Mock: build event {id, type, ref, amount}; sign HMAC-SHA256(t.body)
  Mock->>API: deliver to webhook handler (same code as POST /payments/webhooks/mock)
  API->>API: verify signature, 5-min timestamp tolerance
  API->>DB: SET LOCAL ROLE app_integrations; app.payment_succeeded(event_id, ref, amount)
  DB-->>DB: idempotent (provider_events), amount check, order → requested, listing → reserved, ledger capture
```
- Signature header: `MockPay-Signature: t=<unix>,v1=<hex HMAC-SHA256 of "t.body">` with
  `MOCKPAY_WEBHOOK_SECRET`. Compared in constant time. Same scheme for the mock courier
  (`MockCourier-Signature`, `MOCKCOURIER_WEBHOOK_SECRET`).
- A duplicate event ID returns 200 and changes nothing. A wrong amount marks the payment `failed`.
- The MockPay page never shows card or bank fields; it says "Test mode — no real money".

## 6. Ledger and wallet (double entry, append-only)
`ledger_entries` rows belong to a transaction (`txn_id`); each transaction sums to **zero**
(deferred constraint trigger). No user can insert, update, or delete rows (no grants + a trigger).

| Event | Entries |
|---|---|
| Online payment captured | external(buyer) −total · escrow +total |
| Release (online order completed) | escrow −total · seller(seller) +item · courier +shipping · platform +fee |
| Refund (cancel paid order, dispute for buyer) | escrow −total · external(buyer) +total |
| COD delivered (courier remits) | external(buyer) −(item+shipping) · courier +shipping · seller(seller) +item |
| Withdrawal | seller(user) −amount · external(user) +amount |

- **Available balance** = sum of the user's `seller` entries. **Pending** = item prices of the
  user's accepted open online sales (money in escrow).
- Withdrawal: ₱100 minimum, at most the available balance, to "Demo bank" (no account details).
  Locked per user so two withdrawals can't overdraw.
- Cash meetups write no ledger rows (money is outside the app).

## 7. Fulfilment
- **Delivery:** seller taps "Ship" in `confirmed` → a shipment with a fake waybill
  (`DEMO-JNT-1234567890`) → order `shipped`. Courier steps: `label_created → picked_up →
  in_transit → out_for_delivery → delivered`, only forward. In test mode a participant can press
  "Advance tracking (demo)", which sends a signed MockCourier event to the shipping webhook.
  Only the buyer may send the last step (`delivered`), so a seller can't start the payout clock.
- **Meetup handover code:** 6 random digits, stored in `order_secrets`, readable only by the
  buyer. The seller enters it; 5 wrong tries lock it until the buyer makes a new code.
- **Demo accept (Phase 19):** a buyer testing alone can press "Accept as seller (demo)". It works
  only when the seller is a shared demo account (`app_metadata.demo`), never for a real one.
- **Demo fast-forward:** in test mode a participant can "Skip ahead" on an order, which moves its
  current deadline to now so the next read applies the timer. Lets a reviewer see auto-release,
  auto-cancel, and escalation without waiting days. **Phase 14:** only the side that is waiting may
  skip: the buyer skips the seller's 24 hours (`accept_by`) and their own 2-day check (`confirm_by`); the seller skips a paid meetup's
  `meet_by` (it ends in a refund) and an escalated dispute's 14 days (it ends in a refund).

## 8. Disputes (online orders only)
1. Buyer opens: `not_received` (while `shipped`), `not_as_described` or `incomplete` (while
   `delivered`, before `confirm_by`). Order → `disputed`; seller has 48 h.
2. Seller: **Refund** (→ order `refunded`, money back to the buyer) or **Contest** (→ escalated).
3. Buyer may **withdraw** (→ order `completed`, money released) or **escalate** at any time.
4. No seller answer in 48 h → escalated (lazy timer).
5. Admin decides **refund buyer** or **release to seller**, with a note. Final. An admin can't
   decide a dispute on their own order (Phase 14).
6. **No decision 14 days after escalation → buyer refunded** (lazy timer, Phase 14), so money is
   never held forever and both accounts can be deleted again.
7. **Seller report (Phase 14):** on a paid meetup in `confirmed`, the seller can report "the buyer
   left with the item without giving the code". The dispute starts `escalated`
   (`opened_by = seller`). The buyer can confirm they have the item (withdraw → money released);
   otherwise a moderator decides, with the same 14-day fallback.

No returns or partial refunds (D9). No disputes after a meetup handover: the code completes the
order, so the buyer gives it only when happy.

## 9. Reviews
One review per side per **completed** order (any payment type), 1–5 stars + optional comment
≤ 1,000 chars, within 30 days. Double-blind: hidden from the other side and the public until both
have reviewed or 14 days passed. The reviewer always sees their own. Seller pages show the average
and count of public reviews. **Phase 14:** only the latest review per reviewer–reviewee pair
counts, so repeat (free) orders between the same two accounts can't pile up stars.

## 10. Admin moderation (Phase 12)
- Admin = `app_metadata.role = 'admin'` in the verified token (`app.is_admin()` reads
  `auth.jwt()`); set locally by `npm run db:admin -- <email>`; the user signs in again to get it.
- Screens: summary counts; reports queue (dismiss / action, hide listing, restrict user);
  disputes queue (refund buyer / release seller); users (restrict / unrestrict); audit log.
- **Restricted users** can still read and finish existing orders, but cannot create listings,
  chats, messages, offers, or orders. Chat shows "This account is restricted" to the other side.
- Every admin action runs in a definer function that checks `app.is_admin()` and inserts an
  `admin_actions` row in the same transaction.

## 11. Test-mode tools
`DEMO_TOOLS_ENABLED` (default `true` locally and in tests; must be set explicitly in production)
mounts the MockPay complete route, "Advance tracking", and "Skip ahead". With it off, those routes
don't exist (404). The "Test mode" banner shows whenever the payment provider is MockPay.

## 12. Account deletion
Refused (409) while the user has an open order (buyer or seller) or a wallet balance above ₱0
("withdraw first"). A database trigger is the second wall. Finished orders keep their history with
the deleted side shown as "Deleted user".
