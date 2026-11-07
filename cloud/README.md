# Stock Factory — Cloud Lane (24/7 autonomous pipeline)

Double-click `upload.bat` with images in `inbox/`, and verified, text-free
Adobe Stock MP4s appear in your Google Drive, organized date-wise — without
your PC being awake. One Docker image runs the whole pipeline on any Ubuntu
server/EC2 box **or** on Modal; the config is identical (`.env` only).

```
inbox/ (your PC)                      cloud worker (Docker or Modal)
   │ upload.bat                          │ polls the staging bucket
   ▼                                     ▼
Supabase Storage "incoming"  ──────▶  Supabase cloud_jobs row
(private staging bucket)                 │ Kimi K3 (vision) → image analysis + design spec
                                         │ Kimi K3 → Remotion TSX
                                         │ gates: tsc, eslint, compositions,
                                         │        forbidden scan, render contract
                                         │   (errors → Kimi ≤3x → Claude agent repair)
                                         ▼
                                  Modal render_remotion (existing renderer)
                                         │ ffprobe-verified MP4 on the volume
                                         │   (render/verify failure → Claude agent
                                         │    reads the error, fixes, re-renders)
                                         ▼
Google Drive Videos/<YYYY-MM-DD>/<job_id>.mp4   ← videos ONLY, date-wise
   (source image is then deleted from staging; failed jobs are retried
    automatically, image kept under failed/ until it succeeds)
```

- **Roles**: Kimi K3 does all creative work (looks at the image, designs the
  animation, writes the component). Claude Sonnet is a tool-using technical
  agent (`worker/agent.py`): when Kimi's attempts run out, a Modal render
  fails, or the encoded MP4 fails verification, Claude gets the exact error,
  reads/rewrites the component, runs the checks itself, may adjust the
  composition size/duration within the Adobe rules, and the job is rendered
  again. Registration, rendering and publishing stay deterministic code.

- **Input** stays out of Drive entirely: images live in a private Supabase
  Storage bucket only while being processed, then are deleted (`done`) or
  moved under `failed/` for retry.
- **Output** in Drive is only MP4s: `Videos/<date>/`, date = the day the video
  was generated (Asia/Karachi). The folder appears with the first video of the
  day; skip five days, and the next folder is the sixth day's date.
- Engine: **Remotion only**. Rendering reuses the repo's proven
  `modal_render.py` + `render_contract.py` unchanged; the worker calls
  `render_remotion` exactly like `modal run modal_render.py` does, and
  `pipeline/render_queue.json` is never written.

---

## Setting up your own copy

This repo contains no keys. A new owner deploys with **their own** accounts and
keys; nothing of the original owner's data or credentials is included. Budget
about an hour for the one-time setup. You need: Git, [uv](https://docs.astral.sh/uv/)
(it fetches Python itself), and accounts on Supabase, AWS (Bedrock), Modal and
Google. Docker is only needed for the Ubuntu/EC2 option (section 2).

**1. Clone**

```bash
git clone https://github.com/AsimServices/stock-factory.git
cd stock-factory
```

**2. Supabase (ledger + input staging)**

1. Create a project at https://supabase.com.
2. SQL editor → paste `cloud/supabase_schema.sql` → Run. A fresh install
   already includes everything; `cloud/migrations/001_google_drive_staging.sql`
   and `cloud/migrations/002_retries_and_repair.sql` are idempotent upgrade
   scripts, so running them afterwards **in that order** is harmless (they
   change nothing on a fresh database; they exist to upgrade older copies).
3. Settings → API: copy the **Project URL** (`SUPABASE_URL`) and the
   **service_role** key (`SUPABASE_SERVICE_ROLE_KEY`). Never use or share it
   outside `.env`/the Modal secret.
4. The private staging bucket `incoming` is created automatically.

**3. AWS Bedrock (one API key, two models)**

1. Bedrock console → **API keys** → create a long-term key → `BEDROCK_API_KEY`.
2. Kimi K3 (image analysis + design + code) is called on the OpenAI-compatible
   endpoint in **us-west-2** (`BEDROCK_API_BASE`, already the default).
3. Claude Sonnet 4.6 (repair agent) is called on the **Converse API in
   us-east-1** (`CLAUDE_REGION=us-east-1`, default). Make sure both models are
   enabled for your account. If the short id `global.anthropic.claude-sonnet-4-6`
   is rejected, set `CLAUDE_PROFILE_ARN` to
   `arn:aws:bedrock:us-east-1:<YOUR-ACCOUNT-ID>:inference-profile/global.anthropic.claude-sonnet-4-6`.

**4. Modal (rendering + 24/7 hosting)**

1. Create an account at https://modal.com and run
   `uvx modal token new` (opens a browser), **or** create a token under
   Settings → API Tokens.
2. Put the token in `.env` as `MODAL_TOKEN_ID` / `MODAL_TOKEN_SECRET`.
   The renderer app and the `remotion-renders` volume are created
   automatically on the first render; there is nothing else to deploy by hand.

**5. Google Drive (finished videos)**

1. Follow section 1.1 below: Google Cloud project → enable the Drive API →
   OAuth consent screen **published to "In production"** → create a **Desktop
   app** OAuth client.
2. Run, on your own PC:
   `uv run --no-project --python 3.12 --with google-auth-oauthlib python cloud/tools/drive_auth.py`
   and sign in with the Google account whose Drive will hold the videos.
   It prints `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` and
   `GOOGLE_REFRESH_TOKEN`.
3. In that Drive create a folder for the output, open it, and copy the id from
   the URL (`drive.google.com/drive/folders/<ID>`) into `DRIVE_ROOT_FOLDER_ID`.
   The folder must belong to the account you signed in with. Videos are saved
   as `<that folder>/Videos/YYYY-MM-DD/<job_id>.mp4`.

**6. Configure**

```bash
cp cloud/.env.example cloud/.env        # Windows: copy cloud\.env.example cloud\.env
```

Fill in every uncommented value from steps 2–5. Also set
`DRIVE_UTC_OFFSET_MINUTES` to **your** timezone (minutes east of UTC; the
default `300` is Asia/Karachi) so the daily date folders match your day.
`cloud/.env` is git-ignored; never commit or share it.

**7. Deploy to Modal (24/7)**

```bash
# upload .env as a Modal secret (re-run after every .env change)
uv run --no-project --python 3.12 --with modal --with python-dotenv \
  python cloud/tools/modal_cli.py secret create stock-factory-cloud --from-dotenv cloud/.env --force

# deploy: a worker tick runs every 5 minutes
uv run --no-project --python 3.12 --with modal --with python-dotenv \
  python cloud/tools/modal_cli.py deploy cloud/modal_app.py
```

Pause: `... modal_cli.py app stop stock-factory-cloud-worker`; resume by
deploying again. (Prefer a server? Use section 2 instead: `docker compose up -d --build`.)

**8. Use it**

1. Put images (`.png/.jpg/.jpeg/.webp`) into `cloud/uploader/inbox/`
   (optional per-image prompt: `name.txt` next to `name.png`).
2. Double-click `cloud/uploader/upload.bat` (Windows). On macOS/Linux run
   `uv run --no-project --python 3.12 --with requests --with python-dotenv python cloud/uploader/upload.py`.
3. Watch the `cloud_jobs` table in Supabase; finished MP4s appear in your
   Drive under `Videos/<today>/`.
4. First run: upload **one** image and wait for it to reach `done` before
   uploading a batch.

**Costs and limits to know about:** you pay for your own Bedrock tokens
(~30k tokens per video), Modal compute (a 15 s 4K render is ~3–4 CPU-minutes
on 4 CPUs, plus a small always-on tick) and Google Drive storage (4K videos
add up; a 100-video day can be several GB).

---

## 1. One-time setup

### 1.1 Google Drive (OAuth — do this on your PC)

A personal Gmail Drive gives storage quota to *you*, not to service accounts,
so the worker acts as you through a refresh token:

1. Go to https://console.cloud.google.com → create (or pick) a project.
2. *APIs & Services → Library* → enable **Google Drive API**.
3. *APIs & Services → OAuth consent screen* → External → fill the two required
   fields → **Publish app** so the status is **In production**.
   ⚠️ If you leave it "Testing", Google expires the refresh token after
   7 days and the pipeline stops.
4. *APIs & Services → Credentials → Create credentials → OAuth client ID* →
   type **Desktop app**. Note the Client ID and Client secret.
5. On your PC, from the Stock_Factory root:

   ```powershell
   uv run --no-project --python 3.12 --with google-auth-oauthlib python cloud/tools/drive_auth.py
   ```

   Paste the client id/secret, sign in in the browser (on the "unverified
   app" warning click *Advanced → continue*), and copy the three printed
   lines into `cloud/.env`.
6. Optional: set `DRIVE_ROOT_FOLDER_ID` to an existing folder's id (the long
   id in its Drive URL). Otherwise a `Stock_Factory` folder is auto-created in
   My Drive.

💾 **Storage math**: at ~100 videos/day a 4K pipeline writes roughly 3–10 GB
per day to Drive. A free 15 GB Gmail fills in days — plan on a Google One
plan (2 TB ≈ lasts months) and archive/offload old date folders regularly.

### 1.2 Supabase (ledger + staging bucket)

1. Create a project (or reuse one).
2. **Supabase**: run `supabase_schema.sql` in the SQL editor. (Existing
   installation? Apply `migrations/001_google_drive_staging.sql` and
   `migrations/002_retries_and_repair.sql` instead.)
3. Settings → API: note the **Project URL** and the **service_role** key
   (not the anon key; keep it server-side).
4. The staging bucket (`incoming` by default, private) is created
   automatically by the worker/uploader — nothing to click.
5. Your live dashboard is the `cloud_jobs` table in the Table editor
   (plus the `cloud_jobs_summary` view for per-status counts).

### 1.3 AWS Bedrock (one API key, two transports)

1. Create a Bedrock **API key** (long-term key, Bedrock console → API keys).
2. **Kimi K3** (image analysis + design + code) runs on the OpenAI-compatible
   endpoint `BEDROCK_API_BASE` (default
   `https://bedrock-runtime.us-west-2.amazonaws.com/openai/v1`), streamed so
   long reasoning on complex icons never hits idle-connection drops.
3. **Claude Sonnet 4.6** (technical repair agent with tools) runs on the
   Bedrock **Converse API** in `CLAUDE_REGION` (default `us-east-1`) —
   Anthropic models are not served on the `/openai/v1` endpoint. Optional
   `CLAUDE_PROFILE_ARN` is tried if the short id is rejected.
4. Model ids are configurable in `.env` (`PLANNER_MODEL`, `CODEGEN_MODEL`
   default `global.moonshotai.kimi-k3`; `FIX_MODEL` default
   `global.anthropic.claude-sonnet-4-6`).

### 1.4 Modal

The worker renders through the existing `stock-factory-renderer` app and
`remotion-renders` volume, so use the **same Modal workspace** you already
render with. Create a token: `uvx modal token new`, or copy an existing
`MODAL_TOKEN_ID` / `MODAL_TOKEN_SECRET`.

### 1.5 Config

```bash
cp cloud/.env.example cloud/.env     # then fill in every non-commented value
```

Never commit `cloud/.env`.

---

## 2. Deploy option A — any Ubuntu server / AWS EC2

Requirements: Docker + the docker compose plugin
(`sudo apt install docker.io docker-compose-v2`). A `t3.medium` (2 vCPU/4 GB)
is plenty — rendering happens on Modal, not on this box.

```bash
git clone <your repo> Stock_Factory && cd Stock_Factory/cloud
cp .env.example .env && nano .env            # fill in the keys
docker compose up -d --build                 # build + start the worker
docker compose logs -f worker                # watch it work
```

More throughput (more jobs in parallel; rendering already fans out on Modal):

```bash
docker compose up -d --scale worker=4
```

Parallel workers are safe: every stage transition is an atomic Supabase claim,
and Drive date folders are created race-safely. Update after a `git pull`:
`docker compose up -d --build`.

## 3. Deploy option B — Modal (no server at all)

From the Stock_Factory root on any machine with the repo. The helper
`cloud/tools/modal_cli.py` runs the Modal CLI with the token from `cloud/.env`
(use plain `uvx modal ...` instead if your `~/.modal.toml` login is current):

```bash
# one-time (and after every .env change): upload all .env values as a Modal secret
uv run --no-project --python 3.12 --with modal --with python-dotenv \
  python cloud/tools/modal_cli.py secret create stock-factory-cloud --from-dotenv cloud/.env --force

uv run --no-project --python 3.12 --with modal --with python-dotenv \
  python cloud/tools/modal_cli.py deploy cloud/modal_app.py      # 24/7: a tick every 5 min

uv run --no-project --python 3.12 --with modal --with python-dotenv \
  python cloud/tools/run_deployed_tick.py                         # run one tick right now
```

**Pause / stop**: `python cloud/tools/modal_cli.py app stop stock-factory-cloud-worker`
(or the Stop button on the app page in the Modal dashboard). Nothing is lost:
queued images wait in staging and jobs resume where they were. **Resume**:
run the deploy command again.

Compute: each tick container uses 1 CPU / 4 GB (checks + API calls), up to
`MAX_CONTAINERS` = 4 in parallel (`cloud/modal_app.py`). Renders run in the
existing `render_remotion` function (4 CPU / 8 GB, up to 10 at once). A 15 s
4K video renders in ~3–4 min. The secret includes `MODAL_TOKEN_*` so the
nested render app starts with the workspace user's token. Ticks are bounded
by `MAX_TICK_SECONDS` and safe to overlap.

---

## 4. Daily use (on your Windows PC)

1. Copy images (`.png` / `.jpg` / `.jpeg` / `.webp`) into
   `cloud/uploader/inbox/`.
2. Optionally add `name.txt` next to `name.png` with per-image instructions
   (appended to `prompts/global_prompt.md` for that job only).
3. Double-click `cloud/uploader/upload.bat`
   (or `upload.bat Account_2` for a specific account; the default account is
   `CLOUD_DEFAULT_ACCOUNT` from `.env`).
4. Uploaded files move to `inbox/uploaded/`. Watch progress in the Supabase
   `cloud_jobs` table; finished MP4s appear in Drive under
   `Stock_Factory/Videos/<today>/`.

Every upload run gets a timestamp prefix in the bucket, so uploading the same
picture again later simply creates a new job.

## 5. The stage machine

`ingested → planning → spec_ready → coding → gates_passed → rendering →
rendered → publishing → done`, with `failed` as the error state.
Per job the table shows attempts (`codegen_attempts`, `fix_attempts` = Claude
repair sessions, `render_attempts`, `job_retries`), `tokens_used`,
`last_error` (the exact gate/render report, or Claude's repair summary), the
full `spec` and `tsx_code`, and finally `output_url` (the Drive link),
`output_file_id`, and `output_date`.

Self-healing and retry policy (all configurable in `.env`):

- gate failures → exact error text back to Kimi K3, max `MAX_CODEGEN_RETRIES`
  (3); then `MAX_FIX_ATTEMPTS` (1) Claude agent session (max
  `MAX_AGENT_STEPS` = 14 tool calls);
- render failures and rejected MP4s → Claude agent reads the error, fixes
  the code, re-runs the checks, and the job is re-rendered; at most
  `MAX_RENDER_ATTEMPTS` (3) render attempts;
- a job that still fails is retried automatically after
  `RETRY_COOLDOWN_MINUTES` (30), up to `MAX_JOB_RETRIES` (2) times: retry 1
  keeps Kimi's analysis and starts from its last code plus the failure
  reason; retry 2 redoes the image analysis from scratch;
- `MAX_JOB_TOKENS` caps LLM spend per attempt (each automatic retry gets a
  fresh budget; `tokens_used` keeps the lifetime total);
- transient Supabase/network errors are retried in place; one bad job can
  never stop the others;
- crashed workers: claims older than `STALE_MINUTES` are retaken
  automatically; generated TSX is rehydrated from the ledger, so workers are
  stateless.

The source image is deleted from staging only after the video is verified
in Drive. While a job is failing it sits under `failed/<original key>` in the
staging bucket (never in Drive). After the automatic retries are used up, you
can still retry by hand: in Supabase set `status` to `ingested` (fresh
analysis) or `spec_ready` (re-code) and `job_retries` to 0.

## 6. Safety rules honored

- Renders happen **only** on Modal through the unchanged `modal_render.py`;
  the contract in `render_contract.py` is validated before any Modal compute
  and re-validated in the container.
- `pipeline/render_queue.json` is never written by the cloud lane.
- The worker never touches any local `renders/` folder. The Modal volume copy
  is deleted only after the MP4 passed ffprobe + contract checks locally *and*
  its Drive upload was size-verified (same semantics as
  `download_renders.py`). The staging source is deleted only after that.
- Videos are text-free, unbranded, frame-driven; the gates reject SVG/HTML
  text, icon libraries, and CSS animation (same `FORBIDDEN` patterns as
  `factory.py` — if you edit them there, mirror the change in
  `cloud/worker/gates.py`).

## 7. Repo touch points

- `remotion-video-creation/src/cloud/CloudRoot.tsx` — committed empty
  placeholder (like `PayloadRoot`); `cloud/worker/register.py` regenerates it
  inside the cloud container only.
- `.dockerignore` (repo root) — keeps local-only folders out of the image.
- The local lanes (image / payload / hyperframes) are unaffected.

## 8. Troubleshooting

| Symptom | Fix |
|---|---|
| `config: X is not set` on startup | fill the value in `cloud/.env` (placeholders are treated as unset) |
| `Drive token refresh failed` / `invalid_grant` | refresh token revoked or consent screen still in "Testing" — redo section 1.1 step 5 |
| jobs stuck `ingested` | worker not running, or Supabase creds wrong — check `docker compose logs` |
| every job fails `coding` with the same gate error | read `last_error` in Supabase; adjust `prompts/global_prompt.md` |
| `supabase PATCH 404` / unknown column | schema not applied — run `supabase_schema.sql` or `migrations/001_google_drive_staging.sql` |
| Claude calls fail `Bedrock Converse ... failed: 4xx` | check `CLAUDE_REGION` (us-east-1), the key, and set `CLAUDE_PROFILE_ARN` to the full inference-profile ARN |
| render fails with image-build errors | run `uvx modal run modal_render.py::smoke` from the repo to verify the renderer is healthy |
| video missing in Drive but volume has files | publish step failing — check logs; volume files are never deleted until the Drive upload verifies |
| Drive full | buy/expand Google One storage or archive old `Videos/<date>/` folders |
