-- Phase 19: an order waits for the seller to accept (docs/TRANSACTIONS_DESIGN.md §4).
-- A new enum value cannot be used in the transaction that adds it, so it gets its
-- own migration; the next one uses it.
alter type app.order_status add value if not exists 'requested' after 'pending_payment';
