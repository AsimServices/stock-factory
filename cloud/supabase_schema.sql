-- Stock Factory cloud lane ledger.
-- Paste this whole file into the Supabase SQL editor and run it once.
-- The table doubles as the live dashboard: watch it in the Table editor.

create table if not exists public.cloud_jobs (
  id text primary key,                      -- C<acct>-<slug>-<hash6>; becomes the MP4 name
  account text not null,                    -- Account_<n>
  storage_key text not null unique,         -- object key in the Supabase staging bucket
  sidecar_key text,                         -- optional .txt prompt override object key
  source_name text not null,                -- original file name, for humans
  prompt_override text,                     -- optional per-image .txt sidecar content
  status text not null default 'ingested',
  component_name text,                      -- PascalCase Remotion composition id
  width integer, height integer, fps integer, frames integer,
  spec text,                                -- planner (Sonnet vision) output
  tsx_code text,                            -- latest generated TSX (rehydration + audit)
  codegen_attempts integer not null default 0,
  fix_attempts integer not null default 0,                  -- Claude repair sessions
  render_attempts integer not null default 0,
  job_retries integer not null default 0,                   -- automatic retries of a failed job
  retry_tokens_base integer not null default 0,             -- tokens_used at the last retry
  tokens_used integer not null default 0,
  last_error text,
  output_url text,                          -- Drive webViewLink of the verified MP4
  output_file_id text,                      -- Drive file id of the MP4
  output_date text,                         -- Videos/<date>/ folder (Asia/Karachi day)
  worker text,                              -- id of the worker holding the claim
  claimed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint cloud_jobs_status_check check (status in (
    'ingested', 'planning', 'spec_ready', 'coding', 'gates_passed',
    'rendering', 'rendered', 'publishing', 'done', 'failed'
  )),
  constraint cloud_jobs_account_check check (account ~ '^Account_[1-9][0-9]*$'),
  constraint cloud_jobs_id_check check (id ~ '^[A-Za-z0-9][A-Za-z0-9_-]{0,119}$')
);

create index if not exists cloud_jobs_status_created_idx
  on public.cloud_jobs (status, created_at);

create index if not exists cloud_jobs_failed_retry_idx
  on public.cloud_jobs (updated_at) where status = 'failed';

-- Keep updated_at honest on every write.
create or replace function public.cloud_jobs_touch()
returns trigger language plpgsql as $$
begin
  new.updated_at := now();
  return new;
end $$;

drop trigger if exists cloud_jobs_touch on public.cloud_jobs;
create trigger cloud_jobs_touch
  before update on public.cloud_jobs
  for each row execute function public.cloud_jobs_touch();

-- The worker authenticates with the service_role key, which bypasses RLS.
-- Enable RLS so anon/authenticated keys cannot read or write the ledger.
alter table public.cloud_jobs enable row level security;

-- Convenience dashboard view: one row per status with counts.
create or replace view public.cloud_jobs_summary as
  select status, count(*) as jobs, min(created_at) as oldest, max(updated_at) as latest
  from public.cloud_jobs group by status order by status;
