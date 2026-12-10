-- Run once in the Supabase SQL Editor. The public browser key can only access the signed-in user's rows.
create table if not exists public.profiles (
  user_id uuid primary key references auth.users(id) on delete cascade,
  username text not null check (char_length(username) between 3 and 30 and username ~ '^[A-Za-z0-9_]+$'),
  daily_target integer not null default 25 check (daily_target between 5 and 100)
);
create table if not exists public.words (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  kindle_id text,
  word text not null,
  stem text,
  lang text not null check (lang in ('en','es')),
  meaning text not null default '',
  context text not null default '',
  book text not null default '',
  kindle_mastered boolean not null default false,
  looked_up_at timestamptz,
  created_at timestamptz not null default now(),
  due_at timestamptz not null default now(),
  repetitions integer not null default 0,
  fsrs_card jsonb,
  suspended boolean not null default false,
  retired boolean not null default false,
  last_reviewed_at timestamptz,
  unique (user_id, kindle_id)
);
create index if not exists words_user_due on public.words(user_id, retired, suspended, due_at);
create table if not exists public.reviews (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  word_id uuid not null references public.words(id) on delete cascade,
  rating text not null check (rating in ('again','hard','good','easy')),
  reviewed_at timestamptz not null default now()
);
create index if not exists reviews_user_day on public.reviews(user_id, reviewed_at);
alter table public.profiles enable row level security;
alter table public.words enable row level security;
alter table public.reviews enable row level security;
create policy "own profiles read" on public.profiles for select to authenticated using ((select auth.uid()) = user_id);
create policy "own profiles insert" on public.profiles for insert to authenticated with check ((select auth.uid()) = user_id);
create policy "own profiles update" on public.profiles for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy "own words read" on public.words for select to authenticated using ((select auth.uid()) = user_id);
create policy "own words insert" on public.words for insert to authenticated with check ((select auth.uid()) = user_id);
create policy "own words update" on public.words for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy "own words delete" on public.words for delete to authenticated using ((select auth.uid()) = user_id);
create policy "own reviews read" on public.reviews for select to authenticated using ((select auth.uid()) = user_id);
create policy "own reviews insert" on public.reviews for insert to authenticated with check ((select auth.uid()) = user_id and exists (select 1 from public.words w where w.id = word_id and w.user_id = (select auth.uid())));
-- API grants are explicit; anonymous visitors get no table access.
revoke all on public.profiles, public.words, public.reviews from anon;
grant usage on schema public to authenticated;
grant select, insert, update on public.profiles to authenticated;
grant select, insert, update, delete on public.words to authenticated;
grant select, insert on public.reviews to authenticated;
