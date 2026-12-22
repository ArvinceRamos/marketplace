-- Phase 18: safe to share as a public demo. SECURITY_PLAN T39–T40.
-- DEPLOY ORDER: apply this right before the matching API version goes live. The old
-- API can't upload photos once these policies exist, and the new API needs them.

-- ---------------------------------------------------------------------------
-- Uploads only through the API (T39)
-- ---------------------------------------------------------------------------
-- Before: any signed-in user could send any bytes straight to the public buckets,
-- skipping the photo checks, GPS removal, and rate limits. Now the API approves each
-- exact path (random name) just before it uploads, and Storage accepts nothing else.
-- Browsers can't approve paths: schema `app` is not exposed by the Data API.
create table app.upload_grants (
  bucket text not null check (bucket in ('listing-images', 'avatars')),
  path text not null check (char_length(path) between 1 and 300),
  user_id uuid not null,  -- no foreign key: it would wait on a profile row the API has locked
  created_at timestamptz not null default now(),
  primary key (bucket, path)
);
alter table app.upload_grants enable row level security;  -- no policies: functions only
revoke all on app.upload_grants from public, anon, authenticated;

create function app.approve_uploads(p_bucket text, p_paths text[]) returns void
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := (select auth.uid());
begin
  if me is null or exists (
    select 1 from unnest(p_paths) p where split_part(p, '/', 1) <> me::text
  ) then
    raise exception 'uploads are allowed in your own folder only' using errcode = '42501';
  end if;
  delete from app.upload_grants where created_at < now() - interval '2 minutes';
  insert into app.upload_grants (bucket, path, user_id)
  select p_bucket, p, me from unnest(p_paths) p;
end;
$$;

-- Called in the transaction that saves the photo, so a path that others can see
-- never still has an open approval.
create function app.finish_uploads(p_bucket text, p_paths text[]) returns void
language sql security definer set search_path = '' as $$
  delete from app.upload_grants
   where bucket = p_bucket and path = any (p_paths) and user_id = (select auth.uid());
$$;

-- Used by the Storage policy below.
create function app.upload_approved(p_bucket text, p_path text) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from app.upload_grants
     where bucket = p_bucket and path = p_path and user_id = (select auth.uid())
       and created_at > now() - interval '2 minutes'
  );
$$;

revoke all on function app.approve_uploads(text, text[]), app.finish_uploads(text, text[]),
  app.upload_approved(text, text) from public, anon, authenticated;
grant execute on function app.approve_uploads(text, text[]), app.finish_uploads(text, text[]),
  app.upload_approved(text, text) to authenticated;

drop policy "own folder: upload" on storage.objects;
create policy "own folder: approved upload" on storage.objects for insert to authenticated
  with check (bucket_id in ('listing-images', 'avatars')
              and (storage.foldername(name))[1] = (select auth.uid())::text
              and app.upload_approved(bucket_id, name));
-- Files never change after upload (new photo = new name), so nobody needs update.
drop policy "own folder: update" on storage.objects;

-- ---------------------------------------------------------------------------
-- Shared demo accounts (T40)
-- ---------------------------------------------------------------------------
-- Everyone can sign in to them, so a visitor must not be able to lock others out.
-- `app_metadata.demo` can't be edited by users. The reset script deletes and
-- recreates these accounts, so it never needs to update them.
create function app.demo_login_guard() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if old.raw_app_meta_data ->> 'demo' = 'true'
     and (new.email is distinct from old.email
          or new.email_change is distinct from old.email_change
          or new.phone is distinct from old.phone
          or new.phone_change is distinct from old.phone_change
          or new.encrypted_password is distinct from old.encrypted_password) then
    raise exception 'demo accounts keep their login' using errcode = '42501';
  end if;
  return new;
end;
$$;
revoke all on function app.demo_login_guard() from public, anon, authenticated;
create trigger demo_login_guard before update on auth.users
  for each row execute function app.demo_login_guard();
