-- Migration 002: automatic retries of failed jobs + Claude repair agent.
-- Idempotent: safe to run more than once.
--
-- job_retries        how many automatic retries the worker has already done
--                    (capped by MAX_JOB_RETRIES; the image stays in staging
--                    failed/ until the job finally succeeds)
-- retry_tokens_base  tokens_used at the moment of the last retry, so every
--                    retry gets a fresh MAX_JOB_TOKENS budget while
--                    tokens_used keeps the lifetime total

alter table public.cloud_jobs add column if not exists job_retries integer not null default 0;
alter table public.cloud_jobs add column if not exists retry_tokens_base integer not null default 0;

create index if not exists cloud_jobs_failed_retry_idx
  on public.cloud_jobs (updated_at) where status = 'failed';
