# Marketplace

A full-stack demo of a secondhand marketplace for the Philippines: listings, search, chat, offers,
and a complete order flow with simulated payments, delivery, disputes, and moderation.

**[Open the live demo](https://marketplace-rust-six.vercel.app)** · choose "Try a demo account" to
enter as a buyer, seller, or moderator, with no sign-up.

> This is a portfolio project, not a business. Nothing is for sale, the people and items are
> fictional, and no real money moves. It is inspired by the public features of Carousell PH, but
> uses none of its code, branding, or content.

| Home | An order waiting for the buyer |
|---|---|
| ![Home page with the demo banner and recent listings](docs/screenshots/home.jpg) | ![Order page with delivery tracking and the option to report a problem](docs/screenshots/order.jpg) |

## What to look at
- **Money that can't go missing.** Payments, refunds, and payouts are written to an append-only
  ledger where every transaction must add up to zero. The database enforces it, not just the API
  ([migration](supabase/migrations/20261013000500_orders_payments.sql)).
- **The seller decides.** Buy sends a request; the item leaves the listings only when the seller accepts
  or a payment goes through. No answer in 24 hours means a full refund
  ([migration](supabase/migrations/20261224000200_seller_accept.sql)).
- **One item, one buyer.** Two people paying at the same moment: row locks and a unique index let
  exactly one through, and the other is refunded.
- **Payment events like a real provider's.** MockPay and MockCourier send signed webhooks; forged,
  late, and repeated events are refused or ignored ([code](backend/app/integrations/)).
- **Tested like a visitor.** On every change, a real browser buys, pays, accepts, and declines as two
  people at once ([tests](frontend/e2e/)).
- **Two walls for access.** The API checks permissions, and Postgres row-level security checks them
  again. The API's own database role can't bypass it ([how](backend/app/core/db.py)).
- **Photos are never trusted.** Each one is re-encoded without GPS data, and Storage accepts only
  files the API approved moments before ([rule](supabase/migrations/20261223000100_demo_hardening.sql)).

## How it fits together
```mermaid
flowchart LR
  B[Browser] --> N[Next.js on Vercel]
  B --> A[FastAPI on Render]
  N --> A
  B -- sign-in --> S[Supabase Auth]
  A -- as the signed-in user, RLS on --> P[(Supabase Postgres)]
  A -- checked photos --> F[Supabase Storage]
```

Stack: Next.js 16 (App Router, TypeScript, Tailwind) · FastAPI (Python 3.13, Pydantic) ·
Supabase (Postgres, Auth, Storage, RLS) · Docker (API only) · GitHub Actions.

Docs: [Product](docs/PRODUCT_REQUIREMENTS.md) · [Architecture](docs/ARCHITECTURE.md) ·
[Database](docs/DATABASE_SCHEMA.md) · [API](docs/API_SPECIFICATION.md) ·
[Security](docs/SECURITY_PLAN.md) · [Free tiers](docs/FREE_TIER_LIMITATIONS.md) ·
[Roadmap](docs/IMPLEMENTATION_ROADMAP.md) · [Known limitations](docs/KNOWN_LIMITATIONS.md)

## Layout
```
frontend/   Next.js app            (port 3100)
backend/    FastAPI app            (port 8000)
supabase/   local Supabase config  (ports 54420–54429)
docs/       planning docs
```
Ports differ from the defaults (3000, 543xx) so this can run next to other local projects.

## Prerequisites (Windows)
| Tool | Version | Install |
|---|---|---|
| Node.js | ≥ 20.9 | https://nodejs.org |
| uv | 0.12+ | `winget install --id astral-sh.uv --source winget` |
| Python | 3.13 | `uv python install 3.13` (uv manages it) |
| Docker Desktop | with WSL 2 | https://docs.docker.com/desktop/setup/install/windows-install/ |
| Git | any recent | https://git-scm.com |

## First-time setup
```bash
npm install
```
```bash
npm --prefix frontend install
```
```bash
uv sync --directory backend
```
Create the local JWT signing key (git-ignored; local only):
```bash
npm run db:keys
```
Copy the example env files (they contain placeholders only):
```bash
cp frontend/.env.example frontend/.env.local
```
```bash
cp backend/.env.example backend/.env
```
In `backend/.env`, set the `DATABASE_URL` password to the local-only value in `supabase/seed.sql`.
In `frontend/.env.local`, set `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` from `npm run db:status`.
Put the same publishable key in `backend/.env` as `SUPABASE_PUBLISHABLE_KEY` (needed for photo uploads).

## Run locally
Start Docker Desktop first, then the local Supabase stack (first run downloads images, ~several minutes):
```bash
npm run db:start
```
`npm run db:status` prints local URLs and keys. Studio (database UI): http://127.0.0.1:54423.
Local auth emails are caught at http://127.0.0.1:54424.

API (http://localhost:8000, docs at http://localhost:8000/docs):
```bash
uv run --directory backend uvicorn app.main:app --reload --port 8000
```
Frontend (http://localhost:3100):
```bash
npm --prefix frontend run dev
```
Stop Supabase when done (data is kept):
```bash
npm run db:stop
```

## Checks
Backend:
```bash
uv run --directory backend ruff format --check .
```
```bash
uv run --directory backend ruff check .
```
```bash
uv run --directory backend pytest
```
With the local stack running, this includes 120+ integration tests (real users, real tokens, RLS).
They skip if Supabase is not running; set `REQUIRE_INTEGRATION=1` to make that a failure (CI does).
They refuse to run against anything but localhost.
Frontend:
```bash
npm --prefix frontend run lint
```
```bash
npm --prefix frontend run typecheck
```
```bash
npm --prefix frontend test
```
```bash
npm --prefix frontend run build
```
API Docker image:
```bash
docker build -t marketplace-api:dev backend
```
```bash
docker run --rm -p 8001:8000 marketplace-api:dev
```
Then open http://localhost:8001/api/v1/health. The image runs in production mode, so `/docs` is hidden.

CI (`.github/workflows/ci.yml`) runs the same checks on every push and pull request. It needs no secrets.

### Browser tests
A real browser clicks through buying, accepting, declining, and refunds, with the buyer and the
seller in separate windows ([tests](frontend/e2e/)). They start the site and the API themselves, so
stop your own first (ports 3100 and 8000). They only ever use this computer, never the live site.
```powershell
$env:DEMO_PASSWORD = "try-the-demo"; npm run db:demo
npx --prefix frontend playwright install --only-shell chromium
npm run test:e2e --prefix frontend
```
Each test puts its item back on sale. If one stops halfway, load the demo data again.

## Database migrations and seed
SQL migrations live in `supabase/migrations/` (tables, RLS, storage). `supabase/seed.sql` holds local-only data.
Re-create the local database from scratch (deletes local data):
```bash
npm run db:reset
```
New migration: add a timestamped `.sql` file to `supabase/migrations/`, then reset. Never edit a migration that has been applied to a hosted project.

### Demo data
`seed.sql` loads categories and PH cities. For sample sellers, about 50 listings, and generated
placeholder photos (simple drawn shapes, no real product photos), run after a reset:
```bash
npm run db:demo
```
It can be re-run: it replaces the previous `@demo.test` accounts and everything they made, and
touches no other account. Demo users log in as `<username>@demo.test`; the script prints the
password. To use your own photos, see [demo_photos](backend/scripts/demo_photos/README.md). It also creates
17 demo orders in every state (unpaid, waiting for the seller, paid, shipped, delivered, completed with reviews, cancelled,
disputed, refunded, COD, a seller report on a paid meetup), 2 open reports, and a moderator: `demo_moderator@demo.test` (same password).

For the one-click demo buttons on the login page, pick the password yourself and give the frontend
the same one (`frontend/.env.local`, then restart it):
```powershell
$env:DEMO_PASSWORD = "try-the-demo"; npm run db:demo
```
```
NEXT_PUBLIC_DEMO_PASSWORD=try-the-demo
```

### Demo data on the hosted site
The demo accounts are shared, so visitors change things. Run this to reset them (about 2 minutes,
during which the demo accounts are missing). It needs the project named on the command line and
refuses if the addresses don't match it. Set the values in the terminal only; never save them in a file
in this repo.
```powershell
$env:DEMO_API_URL = "https://<ref>.supabase.co"
$env:DEMO_SECRET_KEY = "<secret key>"
$env:DEMO_ADMIN_DSN = "<session pooler connection string for the postgres user>"
$env:DEMO_PASSWORD = "<same as NEXT_PUBLIC_DEMO_PASSWORD on Vercel>"
npm run db:demo -- --hosted <ref>
```

### Release checklist for Phase 19 (done 2026-12-23)
The old API doesn't know the new order status, and the new API needs the migration, so do the steps
one right after the other.
1. Back up, then apply `requested_status` and `seller_accept` to the hosted database. Unpaid
   checkouts open at that moment are cancelled.
2. Merge to `main` (Vercel and Render deploy from it).
3. Reset the demo data (above), then try a request, "Accept as seller (demo)", and a decline.

### Release checklist for Phase 18 (done 2026-12-23)
Order matters: the old API can't upload photos once the migration is in, and the new API needs it.
1. Apply the missing migrations to the hosted database (`fk_indexes`, `demo_hardening`).
2. Render: keep `DEMO_TOOLS_ENABLED=true`. Vercel: set `NEXT_PUBLIC_DEMO_PASSWORD`,
   `NEXT_PUBLIC_SIGNUPS=closed`, and optionally `NEXT_PUBLIC_CONTACT_EMAIL`.
3. Merge to `main` (Vercel and Render deploy from it).
4. Supabase dashboard → Authentication → turn off new sign-ups. The hidden button alone isn't a lock.
5. Load the demo data (above), then try the three demo buttons on the live site.

## Test-mode checkout (simulated payments)
Design: [Transactions design](docs/TRANSACTIONS_DESIGN.md) · research:
[Vinted and Carousell](docs/research/TRANSACTIONS_RESEARCH.md).

**Everything is simulated.** MockPay stands in for a payment provider and never asks for card or
bank details; MockCourier stands in for a courier; "Demo bank" withdrawals pay nothing out. Real
escrow in the Philippines needs a licensed payment partner (BSP rules), which is out of scope.

Try it (after `npm run db:demo`, signed in as a demo seller):
1. Open any listing → **Buy** → choose meetup or delivery, and protected payment (MockPay), cash, or
   COD. The server prices everything: item, shipping (demo flat rates), and the buyer fee (₱15 + 5%,
   online only). Sellers pay nothing. Cash and COD send the seller a request; the item stays listed.
2. MockPay: press **Simulate successful payment** (or failure). It sends a signed webhook to the API,
   exactly like a real provider would. The item is now reserved.
3. Seller, in **Account → Orders → Selling**: **Accept** or **Decline** within 24 hours (the page shows
   the buyer's record; declining refunds a paid order). Testing alone as the buyer? Press **Accept as
   seller (demo)**.
   Then **Mark as shipped** (fake `DEMO-…` waybill). Use
   **Test-mode tools → Advance tracking** to move the parcel, and **Skip ahead** to make a deadline
   pass now (auto-cancel, auto-release, dispute escalation) instead of waiting days. Only the side
   that is waiting may skip: the buyer marks the parcel delivered and skips their own 2-day check;
   the seller can't skip a paid meetup's deadline for the buyer, and so on.
4. Buyer: **Everything is OK** releases the money, or **Report a problem** holds it (dispute).
   Meetups: the buyer shows a 6-digit **handover code**; the seller enters it to complete. A paid
   meetup can only be cancelled by the seller; if the buyer leaves with the item without the code,
   the seller presses **Buyer took the item** and a moderator decides. Escalated disputes with no
   decision in 14 days refund the buyer.
5. Both sides review (hidden until both review or 14 days pass). Money lands in **Account →
   Wallet**; withdraw to "Demo bank".
6. Moderator (`demo_moderator@demo.test`): **Account → Moderation** for reports (hide a listing,
   restrict an account), disputes (refund the buyer or release to the seller, with a note), users,
   and the audit log. Give another local account the role with
   `npm run db:admin -- someone@demo.test` (`--remove` to take it away), then sign in again.

Settings (`backend/.env`): `DEMO_TOOLS_ENABLED` (default on locally, off in production unless set
to `true`), `MOCKPAY_WEBHOOK_SECRET`, `MOCKCOURIER_WEBHOOK_SECRET` (dev defaults locally;
`ENVIRONMENT=production` refuses to start without real random values).

## Keep the hosted demo awake
The free hosts sleep: Render after 15 minutes without traffic (about a minute to wake), Supabase
after 7 days without activity (down until restored in the dashboard). For a portfolio link,
point a free uptime monitor at the API so both stay awake:

1. Create a free account at an uptime monitor (for example UptimeRobot or cron-job.org).
2. Add an HTTP monitor for `https://<your-render-service>.onrender.com/api/v1/health/ready`
   every 5 minutes (anything under 15 works). This endpoint runs `select 1`, so it also keeps
   Supabase active. It answers both `GET` and `HEAD` (UptimeRobot's default); before
   Phase 17 a `HEAD` got 405, which a monitor reports as down.
3. Turn on email alerts: you hear about downtime before a recruiter does.

A GitHub Actions schedule is not used: GitHub turns scheduled workflows off after 60 days
without repo activity, and on a private repo it would use more than the free minutes.
If the API is asleep anyway, the site shows "Waking up the server…" and loads by itself.

## Troubleshooting
| Problem | Fix |
|---|---|
| `uv` not found right after install | Open a new terminal (winget updates PATH for new shells) |
| `ports are not available … forbidden by its access permissions` on `db:start` | Windows reserves some port ranges. Check with `netsh int ipv4 show excludedportrange protocol=tcp` and pick free ports in `supabase/config.toml` |
| `db:start` hangs or fails | Make sure Docker Desktop is running; `docker info` should print a server version |
| Port 3100 or 8000 in use | Stop the other process, or change the port in `frontend/package.json` / the uvicorn command (update `CORS_ORIGINS` too) |
| Browser shows CORS error calling the API | `CORS_ORIGINS` in `backend/.env` must exactly match the frontend origin, e.g. `http://localhost:3100` |
| First Vitest run times out | Run it again; the first run warms up a cache. If workers keep timing out (busy PC), use `npx vitest run --maxWorkers=2` in `frontend/` |
| `Cannot find name 'PageProps'` from `tsc` | Run `npm --prefix frontend run typecheck` (it runs `next typegen` first); plain `tsc` needs the generated route types |
| A page hangs on "Compiling …" in `npm run dev` | Stop the dev server, delete `frontend/.next`, start it again. (`npm run build` can run while the dev server runs: Next.js 16 keeps dev output in `.next/dev`; checked in Phase 13) |
| `failed to decode signing keys` | Run `npm run db:keys -- --force`, then `npm run db:start` |
| API container exits at start with "Set MOCKPAY_WEBHOOK_SECRET…" | `ENVIRONMENT=production` needs both webhook secrets (random, e.g. `openssl rand -hex 32`) |
| An order page stays on its loading skeleton | Order and chat pages only poll while the browser tab is visible; switch to the tab |
| `npm run db:demo` fails removing old demo users | Run `npm run db:reset` first, then `npm run db:demo` |
| Live site shows "Waking up the server…" for minutes, or API calls return 500 after ~5 s | Open the Supabase dashboard: a paused project must be restored (its URL stops resolving while paused). Then check the uptime monitor |
| `/me` returns 503 `db_unavailable` | `DATABASE_URL` is missing in `backend/.env`, or Supabase is not running |
| Pages show "Missing NEXT_PUBLIC_…" | Create `frontend/.env.local` from `.env.example`, then restart `npm run dev` |
