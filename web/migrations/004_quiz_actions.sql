-- Skip cards until the learner's next local midnight; remember deletions across Kindle reimports.
alter table public.words add column if not exists skip_until timestamptz;

create table if not exists public.deleted_kindle_words (
  user_id uuid not null references auth.users(id) on delete cascade,
  kindle_id text not null,
  primary key (user_id, kindle_id)
);
alter table public.deleted_kindle_words enable row level security;
create policy "own deleted words read" on public.deleted_kindle_words
  for select to authenticated using ((select auth.uid()) = user_id);
create policy "own deleted words insert" on public.deleted_kindle_words
  for insert to authenticated with check ((select auth.uid()) = user_id);
revoke all on public.deleted_kindle_words from anon;
grant select, insert on public.deleted_kindle_words to authenticated;

create or replace function public.delete_kindle_word(word_id uuid)
returns void
language plpgsql
security invoker
set search_path = public, auth
as $$
declare source_id text;
begin
  select w.kindle_id into source_id from public.words w
    where w.id = word_id and w.user_id = (select auth.uid());
  if not found then raise exception 'Word not found'; end if;
  if source_id is not null then
    insert into public.deleted_kindle_words(user_id, kindle_id)
      values ((select auth.uid()), source_id) on conflict do nothing;
  end if;
  delete from public.words w where w.id = word_id and w.user_id = (select auth.uid());
end;
$$;
revoke all on function public.delete_kindle_word(uuid) from public, anon;
grant execute on function public.delete_kindle_word(uuid) to authenticated;

create or replace function public.import_kindle_batch(items jsonb)
returns void
language plpgsql
security invoker
set search_path = public, auth
as $$
begin
  if (select auth.uid()) is null then
    raise exception 'Sign in before importing words';
  end if;
  if jsonb_typeof(items) <> 'array' or jsonb_array_length(items) > 100 then
    raise exception 'Import batches must contain at most 100 words';
  end if;
  insert into public.words (
    user_id, kindle_id, word, stem, lang, meaning, context, book, kindle_mastered, looked_up_at
  )
  select (select auth.uid()), x.kindle_id, x.word, x.stem, x.lang,
         coalesce(x.meaning,''), coalesce(x.context,''), coalesce(x.book,''),
         coalesce(x.kindle_mastered,false), x.looked_up_at
  from jsonb_to_recordset(items) as x (
    kindle_id text, word text, stem text, lang text, meaning text,
    context text, book text, kindle_mastered boolean, looked_up_at timestamptz
  )
  where nullif(btrim(x.word),'') is not null and x.lang in ('en','es')
    and not exists (
      select 1 from public.deleted_kindle_words d
      where d.user_id = (select auth.uid()) and d.kindle_id = x.kindle_id
    )
  on conflict (user_id, kindle_id) do update set
    word = excluded.word,
    stem = excluded.stem,
    lang = excluded.lang,
    meaning = coalesce(nullif(public.words.meaning,''), excluded.meaning),
    context = coalesce(nullif(excluded.context,''), public.words.context),
    book = coalesce(nullif(excluded.book,''), public.words.book),
    kindle_mastered = excluded.kindle_mastered,
    looked_up_at = excluded.looked_up_at;
end;
$$;
revoke all on function public.import_kindle_batch(jsonb) from public, anon;
grant execute on function public.import_kindle_batch(jsonb) to authenticated;
