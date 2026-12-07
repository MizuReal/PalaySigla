-- 013_multimodal_assessments.sql
-- Sample-level multimodal assessments: one image plus one hardware sensor
-- vector, with the image, sensor-only, and fusion results recorded together.
--
-- The table is append-only, like prediction logs: a new inference inserts a new
-- row and existing rows are never updated or deleted. Owners can read their own
-- rows; reviewers use the service role. Images stay in a private bucket and are
-- referenced by path, never embedded in the row.

create table if not exists public.multimodal_assessments (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  image_path text not null
    check (char_length(image_path) between 1 and 255),
  sensor_readings jsonb not null
    check (jsonb_typeof(sensor_readings) = 'object'),
  image_result jsonb,
  sensor_result jsonb,
  fusion_result jsonb,
  model_version text not null
    check (char_length(model_version) between 1 and 80),
  needs_review boolean not null default true,
  review_reasons text[] not null default '{}',
  created_at timestamptz not null default now()
);

create index if not exists multimodal_assessments_user_idx
  on public.multimodal_assessments (user_id, created_at desc);

alter table public.multimodal_assessments enable row level security;

create policy "multimodal_assessments_select_own"
  on public.multimodal_assessments
  for select
  using (auth.uid() = user_id);

create policy "multimodal_assessments_insert_own"
  on public.multimodal_assessments
  for insert
  with check (auth.uid() = user_id);

-- Append-only: no update or delete policy, and the grants are removed
-- explicitly so a future policy-by-default cannot reopen the rows.
revoke update, delete on public.multimodal_assessments from anon, authenticated;

insert into storage.buckets (id, name, public)
values ('multimodal', 'multimodal', false)
on conflict (id) do nothing;

create policy "multimodal_storage_select_own"
  on storage.objects
  for select
  using (
    bucket_id = 'multimodal'
    and (storage.foldername(name))[1] = auth.uid()::text
  );

create policy "multimodal_storage_insert_own"
  on storage.objects
  for insert
  with check (
    bucket_id = 'multimodal'
    and (storage.foldername(name))[1] = auth.uid()::text
  );
