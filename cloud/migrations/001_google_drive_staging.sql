-- Migration 001: Cloudflare R2 -> Supabase Storage staging + Google Drive output.
-- Idempotent: safe to run more than once. Apply via the Supabase SQL editor or MCP.
--
-- New input staging: private Storage bucket (default name "incoming"); the
-- worker/uploader create the bucket themselves, no SQL needed for it.
-- New columns track the staging object and the Drive output; the R2-specific
-- image_key/source_key columns are dropped (their unique constraint goes with
-- them automatically).

alter table public.cloud_jobs add column if not exists storage_key text;
alter table public.cloud_jobs add column if not exists sidecar_key text;
alter table public.cloud_jobs add column if not exists output_file_id text;
alter table public.cloud_jobs add column if not exists output_date text;

-- Dedupe key for ingest (the uploader timestamps keys, so re-uploads are new).
create unique index if not exists cloud_jobs_storage_key_key
  on public.cloud_jobs (storage_key);

alter table public.cloud_jobs drop column if exists image_key;
alter table public.cloud_jobs drop column if exists source_key;

comment on column public.cloud_jobs.storage_key is
  'object key in the Supabase staging bucket (deleted at done, moved under failed/ on failure)';
comment on column public.cloud_jobs.output_url is 'Drive webViewLink of the verified MP4';
comment on column public.cloud_jobs.output_file_id is 'Drive file id of the MP4';
comment on column public.cloud_jobs.output_date is 'Videos/<date>/ folder (Asia/Karachi day)';
