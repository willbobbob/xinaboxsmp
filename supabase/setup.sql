-- xinabox SMP website: accounts for the site (Minecraft username + password).
-- Run this once in Supabase: SQL Editor > New query > paste everything > Run.

-- One row per account. "data" holds game streaks/scores (JSON), filled in by the website.
create table if not exists public.accounts (
  id uuid primary key references auth.users (id) on delete cascade,
  mc_name text not null,
  data jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);
create unique index if not exists accounts_mc_name_key on public.accounts (lower(mc_name));

alter table public.accounts enable row level security;

-- Anyone can read accounts (for leaderboards); only you can change your own row.
drop policy if exists "accounts are public" on public.accounts;
create policy "accounts are public" on public.accounts for select using (true);
drop policy if exists "edit own account" on public.accounts;
create policy "edit own account" on public.accounts for update using (auth.uid() = id) with check (auth.uid() = id);

-- Make the accounts row automatically when someone signs up (username comes from the sign-up form).
create or replace function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  insert into public.accounts (id, mc_name) values (new.id, coalesce(new.raw_user_meta_data->>'mc_name', split_part(new.email, '@', 1)));
  return new;
end $$;
drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users for each row execute function public.handle_new_user();

-- Stop people from renaming their account to someone else's username.
revoke insert, update, delete on public.accounts from anon, authenticated;
grant update (data) on public.accounts to authenticated;
grant select on public.accounts to anon, authenticated;
