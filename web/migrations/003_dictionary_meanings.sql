-- Apply after 002_import_batch.sql. Suggested meanings are only added to empty rows.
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
