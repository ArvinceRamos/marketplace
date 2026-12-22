-- Phase 19: no order goes ahead until the seller accepts. SECURITY_PLAN T41-T43.
-- TEST MODE ONLY: no real money moves.
-- DEPLOY ORDER: apply right before the matching API version goes live.
--
-- Cash and COD: Buy sends a request and the item stays listed. It is reserved when the
-- seller accepts one request; the others are cancelled ("unavailable").
-- Online: the item stays listed until the payment goes through, then it is reserved
-- and the seller has 24 hours to accept. Declining or not answering refunds in full.
--
-- LOCK ORDER everywhere below: listing first, then its orders, then payments and
-- disputes. Several orders can now be open on one listing, so mixing the order could
-- deadlock two buyers who pay at the same moment.

-- ---------------------------------------------------------------------------
-- Columns, reasons, indexes
-- ---------------------------------------------------------------------------
alter table app.orders
  add column accept_by timestamptz,    -- the seller answers by then
  add column accepted_at timestamptz;  -- the seller said yes

alter table app.orders drop constraint orders_cancel_reason_check;
alter table app.orders add constraint orders_cancel_reason_check check (cancel_reason in (
  'buyer', 'seller', 'payment_expired', 'not_shipped', 'not_met',
  'declined',     -- the seller said no
  'no_answer',    -- the seller didn't answer in 24 hours
  'unavailable',  -- someone else got the item, or the seller took it down
  'no_show'       -- cash meetup: the seller reported that the buyer didn't come
));

-- Orders made before this change were confirmed without a seller step.
update app.orders set accepted_at = coalesce(paid_at, created_at)
 where status not in ('pending_payment', 'cancelled');

-- Unpaid checkouts used to reserve the listing. They no longer do, so close the open ones.
with closed as (
  update app.orders set status = 'cancelled', cancel_reason = 'payment_expired',
         cancelled_at = now(), payment_due_at = null
   where status = 'pending_payment' returning id, listing_id
), failed as (
  update app.payments set status = 'failed', failure_reason = 'order_cancelled'
   where status = 'pending' and order_id in (select id from closed)
)
update app.listings set status = 'active'
 where status = 'reserved' and id in (select listing_id from closed);

create or replace function app.order_is_open(s app.order_status) returns boolean
language sql immutable set search_path = '' as $$
  select s in ('pending_payment', 'requested', 'confirmed', 'shipped', 'delivered', 'disputed');
$$;

-- Second wall behind the row locks: one order holds a listing...
drop index app.orders_one_open_per_listing;
create unique index orders_one_holder_per_listing on app.orders (listing_id)
  where status in ('confirmed', 'shipped', 'delivered', 'disputed')
     or (status = 'requested' and paid_at is not null);
-- ... and one buyer has at most one open order for it.
create unique index orders_one_open_per_buyer on app.orders (listing_id, buyer_id)
  where status in ('pending_payment', 'requested', 'confirmed', 'shipped', 'delivered', 'disputed');

-- ---------------------------------------------------------------------------
-- Internal helpers
-- ---------------------------------------------------------------------------

-- True while the order keeps the listing reserved.
create function app.order_holds_listing(o app.orders) returns boolean
language sql immutable set search_path = '' as $$
  select o.status in ('confirmed', 'shipped', 'delivered', 'disputed')
      or (o.status = 'requested' and o.paid_at is not null);
$$;

create function app.order_lock_listing(p_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
begin
  perform 1 from app.listings
   where id = (select listing_id from app.orders where id = p_id) for update;
end;
$$;

-- A deadline of this open order has passed.
create function app.order_due(o app.orders) returns boolean
language sql stable security definer set search_path = '' as $$
  select app.order_is_open(o.status)
     and (coalesce(least(o.payment_due_at, o.accept_by, o.ship_by, o.meet_by, o.confirm_by)
                   < now(), false)
          or exists (select 1 from app.disputes d where d.order_id = o.id
                      and ((d.status = 'open' and d.respond_by < now())
                           or (d.status = 'escalated' and d.decide_by < now()))));
$$;

-- The seller now has 24 hours to accept.
create function app.order_set_requested(p_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
begin
  update app.orders set
    status = 'requested',
    paid_at = case when payment_method = 'online' then now() end,
    payment_due_at = null,
    accept_by = now() + interval '24 hours'
  where id = p_id;
end;
$$;

create or replace function app.order_set_confirmed(p_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  hold interval;
begin
  select case when payment_method = 'online' then null else interval '3 days' end
    into hold from app.orders where id = p_id;
  update app.orders set
    status = 'confirmed',
    accepted_at = now(),
    accept_by = null,
    ship_by = case when fulfilment = 'delivery'
                   then now() + coalesce(hold, interval '5 days') end,
    meet_by = case when fulfilment = 'meetup'
                   then now() + coalesce(hold, interval '7 days') end
  where id = p_id;
end;
$$;

-- Cancel, refund if paid, and free the listing only if this order was holding it:
-- a losing request must not free an item reserved for someone else.
create or replace function app.order_set_cancelled(p_id uuid, reason text) returns void
language plpgsql security definer set search_path = '' as $$
declare
  o app.orders;
begin
  select * into o from app.orders where id = p_id;
  if o.payment_method = 'online' and o.paid_at is not null then
    perform app.ledger_refund(o, o.total_centavos, 'Refund: ' || o.title);
    update app.payments set status = 'refunded' where order_id = p_id and status = 'succeeded';
  end if;
  update app.orders set status = 'cancelled', cancel_reason = reason, cancelled_at = now(),
         refunded_at = case when o.paid_at is not null then now() end,
         payment_due_at = null, accept_by = null, ship_by = null, meet_by = null,
         confirm_by = null
   where id = p_id;
  update app.payments set status = 'failed', failure_reason = 'order_cancelled'
   where order_id = p_id and status = 'pending';
  if app.order_holds_listing(o) then
    perform app.listing_release(o.listing_id);
  end if;
end;
$$;

-- When a listing stops being for sale (reserved for someone, paused, sold, deleted, or
-- hidden by a moderator), the requests and unpaid checkouts still open on it end.
create function app.listings_close_requests() returns trigger
language plpgsql security definer set search_path = '' as $$
declare
  oid uuid;
begin
  if old.status = 'active' and old.moderation = 'ok'
     and (new.status <> 'active' or new.moderation <> 'ok') then
    for oid in select id from app.orders
                where listing_id = new.id and status in ('pending_payment', 'requested')
                  and paid_at is null
                order by id for update loop
      perform app.order_set_cancelled(oid, 'unavailable');
    end loop;
  end if;
  return null;
end;
$$;
create trigger listings_close_requests after update of status, moderation on app.listings
  for each row execute function app.listings_close_requests();

-- ---------------------------------------------------------------------------
-- Timers
-- ---------------------------------------------------------------------------
create or replace function app.order_apply_timers(p_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  o app.orders;
  d app.disputes;
begin
  perform app.order_lock_listing(p_id);
  select * into o from app.orders where id = p_id for update;
  if not found then
    return;
  end if;
  if o.status = 'pending_payment' and o.payment_due_at < now() then
    perform app.order_set_cancelled(p_id, 'payment_expired');
  elsif o.status = 'requested' and o.accept_by < now() then
    perform app.order_set_cancelled(p_id, 'no_answer');
  elsif o.status = 'confirmed' and o.ship_by < now() then
    perform app.order_set_cancelled(p_id, 'not_shipped');
  elsif o.status = 'confirmed' and o.meet_by < now() then
    perform app.order_set_cancelled(p_id, 'not_met');
  elsif o.status = 'delivered' and o.confirm_by < now() then
    perform app.order_set_completed(p_id);
  elsif o.status = 'disputed' then
    update app.disputes set status = 'escalated', respond_by = null
     where order_id = p_id and status = 'open' and respond_by < now();
    select * into d from app.disputes
     where order_id = p_id and status = 'escalated' and decide_by < now() for update;
    if found then
      update app.disputes set admin_note = 'No moderator decision within 14 days: refunded.'
       where id = d.id;
      perform app.dispute_resolve(d.id, 'refunded');
    end if;
  end if;
end;
$$;

create or replace function app.order_lock_for(me uuid, p_id uuid) returns app.orders
language plpgsql security definer set search_path = '' as $$
declare
  o app.orders;
begin
  if not exists (select 1 from app.orders where id = p_id and me in (buyer_id, seller_id)) then
    raise exception using errcode = 'MK404', message = 'order_not_found',
      hint = 'This order was not found.';
  end if;
  perform app.order_apply_timers(p_id);  -- locks the listing, then the order
  select * into o from app.orders where id = p_id for update;
  return o;
end;
$$;

-- Reads take no locks unless a deadline has passed.
create or replace function app.order_tick(p_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
begin
  if exists (select 1 from app.orders o
             where o.id = p_id and (select auth.uid()) in (o.buyer_id, o.seller_id)
               and app.order_due(o)) then
    perform app.order_apply_timers(p_id);
  end if;
end;
$$;

create or replace function app.orders_tick_mine() returns void
language plpgsql security definer set search_path = '' as $$
declare
  oid uuid;
begin
  for oid in select o.id from app.orders o
              where (select auth.uid()) in (o.buyer_id, o.seller_id) and app.order_due(o)
              order by o.listing_id, o.id loop
    perform app.order_apply_timers(oid);
  end loop;
end;
$$;

create or replace function app.listing_tick(p_listing uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  oid uuid;
begin
  for oid in select o.id from app.orders o
              where o.listing_id = p_listing and app.order_due(o) order by o.id loop
    perform app.order_apply_timers(oid);
  end loop;
end;
$$;

-- The API sweeps due orders every few minutes, so an unanswered order frees its item
-- (and refunds the buyer) even when nobody opens it. One order per transaction.
create function app.orders_due(p_limit integer) returns setof uuid
language sql volatile security definer set search_path = '' as $$
  -- Random order: one order that keeps failing can't block the rest.
  select o.id from app.orders o where app.order_due(o) order by random() limit p_limit;
$$;
create function app.order_sweep(p_id uuid) returns void
language sql security definer set search_path = '' as $$
  select app.order_apply_timers(p_id);
$$;

-- ---------------------------------------------------------------------------
-- Buyer limits (T42)
-- ---------------------------------------------------------------------------
-- Cash and COD pause for a buyer who backed out on 3 different sellers in 30 days, after
-- they had accepted. Counting sellers, not orders, means one seller can't do it alone.
create function app.cash_paused(p_buyer uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select count(distinct seller_id) >= 3 from app.orders
   where buyer_id = p_buyer and payment_method <> 'online' and status = 'cancelled'
     and accepted_at is not null and cancel_reason in ('buyer', 'no_show')
     and cancelled_at > now() - interval '30 days';
$$;
create function app.my_cash_paused() returns boolean
language sql stable security definer set search_path = '' as $$
  select app.cash_paused((select auth.uid()));
$$;

create or replace function app.order_create(
  p_listing uuid, p_offer uuid, p_fulfilment app.order_fulfilment,
  p_payment app.order_payment, p_courier text
) returns uuid
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := (select auth.uid());
  t record;
  new_id uuid;
begin
  -- Lock the listing so two buyers can't both pass the checks.
  perform 1 from app.listings where id = p_listing for update;
  perform app.listing_tick(p_listing);

  select * into t from app.order_terms(me, p_listing, p_offer, p_fulfilment, p_payment, p_courier);

  if exists (select 1 from app.orders where listing_id = p_listing and buyer_id = me
             and app.order_is_open(status)) then
    raise exception using errcode = 'MK409', message = 'already_ordered',
      hint = 'You already have an open order for this item.';
  end if;
  if p_payment <> 'online' and app.cash_paused(me) then
    raise exception using errcode = 'MK409', message = 'cash_paused',
      hint = 'Cash and COD are paused for you because several accepted orders fell through. '
             'You can still pay online.';
  end if;
  -- Orders that cost a buyer nothing yet: unpaid, waiting for the seller, or cash/COD.
  -- One order at a time per buyer; this lock keeps the count honest.
  perform pg_advisory_xact_lock(hashtextextended('unpaid_orders:' || me::text, 0));
  if (select count(*) from app.orders o
      where o.buyer_id = me and app.order_is_open(o.status) and not app.order_due(o)
        and (o.payment_method <> 'online' or o.status in ('pending_payment', 'requested'))) >= 3
  then
    raise exception using errcode = 'MK409', message = 'too_many_open_orders',
      hint = 'You have 3 open requests or unpaid orders. Finish or cancel one first.';
  end if;

  insert into app.orders (
    listing_id, buyer_id, seller_id, offer_id, title, cover_path, fulfilment, payment_method,
    courier, item_price_centavos, shipping_fee_centavos, buyer_fee_centavos, total_centavos,
    status, payment_due_at, description, condition
  ) select
    p_listing, me, t.seller_id, p_offer, t.title, t.cover_path, p_fulfilment, p_payment,
    p_courier, t.item, t.shipping, t.fee, t.total,
    'pending_payment', now() + interval '30 minutes', l.description, l.condition
  from app.listings l where l.id = p_listing
  returning id into new_id;

  if p_fulfilment = 'meetup' then
    insert into app.order_secrets (order_id, handover_code)
    values (new_id, app.new_handover_code());
  end if;
  if p_payment <> 'online' then
    perform app.order_set_requested(new_id);  -- cash and COD need no payment step
  end if;
  return new_id;  -- the listing stays active
end;
$$;

-- ---------------------------------------------------------------------------
-- The seller's answer (T41)
-- ---------------------------------------------------------------------------

-- Shared by the seller's button and the demo tool. The caller has locked the listing
-- and the order, and checked who asks.
create function app.order_do_accept(o app.orders) returns void
language plpgsql security definer set search_path = '' as $$
begin
  if o.status <> 'requested' then
    raise exception using errcode = 'MK409', message = 'not_waiting',
      hint = 'This order isn''t waiting for an answer anymore.';
  end if;
  if app.is_restricted(o.seller_id) then
    raise exception using errcode = 'MK403', message = 'restricted',
      hint = 'Your account is restricted by a moderator.';
  end if;
  if app.is_restricted(o.buyer_id) or app.is_blocked_between(o.buyer_id, o.seller_id) then
    raise exception using errcode = 'MK409', message = 'cannot_accept',
      hint = 'You can''t sell to this user now. Decline the request instead.';
  end if;
  if o.paid_at is null and not exists (
    select 1 from app.listings
     where id = o.listing_id and status = 'active' and moderation = 'ok'
  ) then
    raise exception using errcode = 'MK409', message = 'listing_unavailable',
      hint = 'This item is no longer for sale.';
  end if;
  perform app.order_set_confirmed(o.id);
  if o.paid_at is null then
    -- Ends every other request on this item (listings_close_requests).
    update app.listings set status = 'reserved' where id = o.listing_id;
  end if;
end;
$$;

create function app.order_accept(p_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := (select auth.uid());
  o app.orders;
begin
  o := app.order_lock_for(me, p_id);
  if me <> o.seller_id then
    raise exception using errcode = 'MK403', message = 'not_seller',
      hint = 'Only the seller can accept.';
  end if;
  perform app.order_do_accept(o);
end;
$$;

create function app.order_decline(p_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := (select auth.uid());
  o app.orders;
begin
  o := app.order_lock_for(me, p_id);
  if me <> o.seller_id then
    raise exception using errcode = 'MK403', message = 'not_seller',
      hint = 'Only the seller can decline.';
  end if;
  if o.status <> 'requested' then
    raise exception using errcode = 'MK409', message = 'not_waiting',
      hint = 'This order isn''t waiting for an answer anymore.';
  end if;
  perform app.order_set_cancelled(p_id, 'declined');
end;
$$;

-- Cash meetup: the buyer didn't come. Frees the item and counts against the buyer.
create function app.order_no_show(p_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := (select auth.uid());
  o app.orders;
begin
  o := app.order_lock_for(me, p_id);
  if me <> o.seller_id then
    raise exception using errcode = 'MK403', message = 'not_seller',
      hint = 'Only the seller can report this.';
  end if;
  if o.status <> 'confirmed' or o.payment_method <> 'cash' then
    raise exception using errcode = 'MK409', message = 'cannot_report',
      hint = 'You can report this only for a cash meetup that you accepted.';
  end if;
  perform app.order_set_cancelled(p_id, 'no_show');
end;
$$;

-- Buyers may also cancel while they wait, paid meetups included (full refund).
create or replace function app.order_cancel(p_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := (select auth.uid());
  o app.orders;
begin
  o := app.order_lock_for(me, p_id);
  if me = o.buyer_id and o.status = 'confirmed' and o.fulfilment = 'meetup'
     and o.payment_method = 'online' then
    raise exception using errcode = 'MK409', message = 'ask_seller_to_cancel',
      hint = 'You''ve paid for this meetup, so only the seller can cancel it. Ask them in chat.';
  end if;
  if (me = o.buyer_id and o.status in ('pending_payment', 'requested', 'confirmed'))
     or (me = o.seller_id and o.status = 'confirmed') then
    perform app.order_set_cancelled(p_id, case when me = o.buyer_id then 'buyer' else 'seller' end);
  else
    raise exception using errcode = 'MK409', message = 'cannot_cancel',
      hint = 'This order can''t be cancelled now.';
  end if;
end;
$$;

-- What the seller sees about a buyer who asks. Only for that order's seller.
create function app.order_buyer_record(p_id uuid)
returns table (average numeric, reviews bigint, completed bigint, backed_out bigint,
               member_since timestamptz)
language sql stable security definer set search_path = '' as $$
  select rs.average, rs.total,
         (select count(*) from app.orders b
           where b.buyer_id = p.id and b.status = 'completed'),
         (select count(*) from app.orders b
           where b.buyer_id = p.id and b.status = 'cancelled' and b.accepted_at is not null
             and b.cancel_reason in ('buyer', 'no_show')),
         p.created_at
  from app.orders o
  join app.profiles p on p.id = o.buyer_id
  cross join lateral app.rating_summary(p.id) rs
  where o.id = p_id and o.seller_id = (select auth.uid());
$$;

-- ---------------------------------------------------------------------------
-- Payments
-- ---------------------------------------------------------------------------
create or replace function app.payment_succeeded(
  p_provider text, p_event text, p_ref text, p_amount bigint
) returns text
language plpgsql security definer set search_path = '' as $$
declare
  p app.payments;
  o app.orders;
  l app.listings;
begin
  insert into app.provider_events (provider, event_id, kind)
  values (p_provider, p_event, 'payment.succeeded') on conflict do nothing;
  if not found then
    return 'duplicate';
  end if;
  select * into p from app.payments where provider = p_provider and provider_ref = p_ref;
  if not found then
    return 'ignored';
  end if;
  perform app.order_lock_listing(p.order_id);
  perform 1 from app.orders where id = p.order_id for update;
  select * into p from app.payments where id = p.id for update;
  -- A session closed because its order ended can still be paid at the provider: that
  -- money must come back (below). Any other finished session is ignored.
  if p.status <> 'pending'
     and not (p.status = 'failed' and p.failure_reason = 'order_cancelled') then
    return 'ignored';
  end if;
  if p_amount <> p.amount_centavos then
    update app.payments set status = 'failed', failure_reason = 'amount_mismatch'
     where id = p.id;
    return 'amount_mismatch';
  end if;

  perform app.order_apply_timers(p.order_id);
  select * into o from app.orders where id = p.order_id;
  if o.status = 'pending_payment' then
    select * into l from app.listings where id = o.listing_id;
    if l.status is distinct from 'active' or l.moderation <> 'ok'
       or app.is_blocked_between(o.buyer_id, o.seller_id) then
      perform app.order_set_cancelled(o.id, 'unavailable');
      select * into o from app.orders where id = o.id;
    end if;
  end if;

  perform app.ledger_capture(o, p.amount_centavos, 'Payment: ' || o.title);
  if o.status = 'pending_payment' then
    update app.payments set status = 'succeeded' where id = p.id;
    perform app.order_set_requested(o.id);
    -- First payment wins: ends every other request on this item.
    update app.listings set status = 'reserved' where id = o.listing_id;
    return 'paid';
  end if;
  -- Too late (order ended, item gone, or already paid): refund at once.
  perform app.ledger_refund(o, p.amount_centavos, 'Refund (late payment): ' || o.title);
  update app.payments set status = 'refunded', failure_reason = 'late_payment' where id = p.id;
  update app.orders set refunded_at = now() where id = o.id and status = 'cancelled';
  return 'refunded';
end;
$$;

-- Same as Phase 14, but locks in the shared order: listing, order, dispute.
create or replace function app.admin_resolve_dispute(p_dispute uuid, p_outcome text, p_note text)
returns void
language plpgsql security definer set search_path = '' as $$
declare
  d app.disputes;
  oid uuid;
begin
  perform app.require_admin();
  if p_outcome not in ('refund_buyer', 'release_seller') then
    raise exception using errcode = 'MK422', message = 'invalid_outcome',
      hint = 'Choose refund buyer or release to seller.';
  end if;
  if coalesce(btrim(p_note), '') = '' then
    raise exception using errcode = 'MK422', message = 'note_required',
      hint = 'Add a short note explaining the decision.';
  end if;
  select order_id into oid from app.disputes where id = p_dispute;
  perform app.order_lock_listing(oid);
  perform 1 from app.orders where id = oid for update;
  select * into d from app.disputes where id = p_dispute for update;
  if not found then
    raise exception using errcode = 'MK404', message = 'dispute_not_found',
      hint = 'This dispute was not found.';
  end if;
  if exists (select 1 from app.orders where id = d.order_id
             and (select auth.uid()) in (buyer_id, seller_id)) then
    raise exception using errcode = 'MK403', message = 'own_dispute',
      hint = 'Another moderator must decide a dispute you take part in.';
  end if;
  if d.status = 'resolved' then
    raise exception using errcode = 'MK409', message = 'dispute_resolved',
      hint = 'This dispute is already resolved.';
  end if;
  update app.disputes set admin_note = btrim(p_note) where id = p_dispute;
  perform app.dispute_resolve(
    p_dispute, case when p_outcome = 'refund_buyer' then 'refunded' else 'released' end);
  perform app.admin_log('dispute_' || p_outcome, 'dispute', p_dispute, p_note);
end;
$$;

-- ---------------------------------------------------------------------------
-- Chat notes: both sides see each step, and the seller gets an unread badge
-- ---------------------------------------------------------------------------
-- Users can't set this column (they may insert text messages only, column by column).
alter table app.messages add column order_id uuid references app.orders (id) on delete set null;
create index messages_order_idx on app.messages (order_id) where order_id is not null;

create function app.orders_announce() returns trigger
language plpgsql security definer set search_path = '' as $$
declare
  conv uuid;
  note text;
  sender uuid;
begin
  if new.status = old.status then
    return null;
  end if;
  if new.status = 'requested' then
    note := case when new.paid_at is null then 'Request to buy sent'
                 else 'Paid request to buy sent' end;
    sender := new.buyer_id;
  elsif old.status = 'requested' and new.status = 'confirmed' then
    note := 'Order accepted by the seller';
    sender := new.seller_id;
  elsif new.status = 'cancelled' and old.status in ('requested', 'confirmed') then
    note := case new.cancel_reason
      when 'buyer' then case when old.status = 'requested' then 'Request cancelled by the buyer'
                             else 'Order cancelled by the buyer' end
      when 'seller' then 'Order cancelled by the seller'
      when 'declined' then 'Request declined by the seller'
      when 'no_show' then 'Order cancelled: the seller reported that the buyer didn''t come'
      when 'no_answer' then 'Request expired: the seller didn''t answer in 24 hours'
      when 'unavailable' then 'Request closed: the item is no longer for sale'
      else 'Order cancelled: the deadline passed' end;
    sender := case when new.cancel_reason = 'buyer' then new.buyer_id
                   when new.cancel_reason in ('seller', 'declined', 'no_show')
                     then new.seller_id end;
  else
    return null;
  end if;

  select id into conv from app.conversations
   where listing_id = new.listing_id and buyer_id = new.buyer_id;
  if conv is null then
    if new.status <> 'requested' then
      return null;  -- orders from before Phase 19 may have no chat
    end if;
    -- The listing is still active and locked here (conversations_guard checks it).
    insert into app.conversations (listing_id, buyer_id)
    values (new.listing_id, new.buyer_id) returning id into conv;
  end if;
  insert into app.messages (conversation_id, sender_id, kind, body, order_id)
  values (conv, sender, 'system', note, new.id);
  return null;
end;
$$;
create trigger orders_announce after update of status on app.orders
  for each row execute function app.orders_announce();

-- ---------------------------------------------------------------------------
-- Demo tools (role app_integrations, with the caller's verified claims)
-- ---------------------------------------------------------------------------
-- A visitor testing alone can answer for a shared demo seller. Never for a real
-- account: that would defeat the seller's consent (T43).
create function app.is_demo_account(p_user uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from auth.users
                  where id = p_user and raw_app_meta_data ->> 'demo' = 'true');
$$;

-- For the buyer's own order: is the seller a shared demo account?
create function app.order_seller_is_demo(p_id uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from app.orders o
                  where o.id = p_id and o.buyer_id = (select auth.uid())
                    and app.is_demo_account(o.seller_id));
$$;

create function app.demo_accept(p_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := (select auth.uid());
  o app.orders;
begin
  o := app.order_lock_for(me, p_id);
  if me <> o.buyer_id or not app.is_demo_account(o.seller_id) then
    raise exception using errcode = 'MK403', message = 'cannot_accept_for_seller',
      hint = 'You can accept only for a demo seller, on your own order.';
  end if;
  perform app.order_do_accept(o);
end;
$$;

create or replace function app.demo_fast_forward(p_id uuid) returns text
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := (select auth.uid());
  o app.orders;
  past timestamptz := now() - interval '1 second';
begin
  o := app.order_lock_for(me, p_id);
  if o.status = 'pending_payment' then
    update app.orders set payment_due_at = past where id = p_id;
    return 'payment_due_at';
  elsif o.status = 'requested' then
    -- Skipping ends the request (and refunds it); the seller still has their 24 hours.
    if me <> o.buyer_id then
      raise exception using errcode = 'MK403', message = 'cannot_skip',
        hint = 'In the demo, only the buyer can skip the seller''s 24 hours.';
    end if;
    update app.orders set accept_by = past where id = p_id;
    return 'accept_by';
  elsif o.status = 'confirmed' and o.ship_by is not null then
    update app.orders set ship_by = past where id = p_id;
    return 'ship_by';
  elsif o.status = 'confirmed' and o.meet_by is not null then
    -- A paid meetup ends in a refund; the buyer must not skip the seller's chance to report.
    if o.payment_method = 'online' and me <> o.seller_id then
      raise exception using errcode = 'MK403', message = 'cannot_skip',
        hint = 'In the demo, only the seller can skip the meetup deadline of a paid order.';
    end if;
    update app.orders set meet_by = past where id = p_id;
    return 'meet_by';
  elsif o.status = 'delivered' then
    -- Skipping releases the money; only the buyer may give up their 2 days.
    if me <> o.buyer_id then
      raise exception using errcode = 'MK403', message = 'cannot_skip',
        hint = 'In the demo, only the buyer can skip the 2-day check.';
    end if;
    update app.orders set confirm_by = past where id = p_id;
    return 'confirm_by';
  elsif o.status = 'disputed' then
    update app.disputes set respond_by = past where order_id = p_id and status = 'open';
    if found then
      return 'respond_by';
    end if;
    -- The 14-day fallback refunds the buyer, so only the seller may skip it.
    if me = o.seller_id then
      update app.disputes set decide_by = past where order_id = p_id and status = 'escalated';
      if found then
        return 'decide_by';
      end if;
    end if;
  end if;
  return 'none';
end;
$$;

-- ---------------------------------------------------------------------------
-- Grants
-- ---------------------------------------------------------------------------
revoke all on function
  app.order_holds_listing(app.orders), app.order_lock_listing(uuid), app.order_due(app.orders),
  app.order_set_requested(uuid), app.listings_close_requests(), app.orders_due(integer),
  app.order_sweep(uuid), app.cash_paused(uuid), app.my_cash_paused(),
  app.order_do_accept(app.orders), app.order_accept(uuid), app.order_decline(uuid),
  app.order_no_show(uuid), app.order_buyer_record(uuid), app.orders_announce(),
  app.is_demo_account(uuid), app.order_seller_is_demo(uuid), app.demo_accept(uuid)
  from public, anon, authenticated, app_integrations;
grant execute on function
  app.my_cash_paused(), app.order_accept(uuid), app.order_decline(uuid), app.order_no_show(uuid),
  app.order_buyer_record(uuid), app.order_seller_is_demo(uuid)
  to authenticated;
grant execute on function
  app.orders_due(integer), app.order_sweep(uuid), app.demo_accept(uuid)
  to app_integrations;
