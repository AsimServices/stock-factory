# Stock Factory — Orchestrator Playbook

> **New AI agent? Read `docs/SYSTEM_GUIDE.md` first**: the full system handoff covering architecture, ledger, lanes, Modal render contract, current state, known pitfalls and troubleshooting. This file is the short playbook.

One system that produces text-free Adobe Stock motion-graphics videos with Remotion or HyperFrames. Three lanes feed one ledger and one stage machine.

Run Python as `uv run --no-project --python 3.12 python factory.py ...` (`python` below is shorthand; on this Windows machine the bare `python` is a Store shim).

## Hard safety rules

- Never delete, move, rename, modify, or inspect existing rendered videos or any `renders` folder. Only `factory.py verify` (ffprobe, read-only) and `download_renders.py` touch `remotion-video-creation/renders/`.
- Cleanup happens only after a verified render exists for that job.
- Adobe sizes: horizontal 3840x2160, vertical 2160x3840, square 2160x2160 or 1080x1080 (never 3840x3840). h264, 5–60 s. Verify with ffprobe before `rendered_verified`; otherwise mark `rendered_needs_rerender`.
- Final videos are text-free, unbranded, and use no icon libraries. Animation is frame-driven only.
- Every job belongs to an `Account_<n>`; renders land in `renders/Account_<n>/<output_id>.mp4`.

## Lanes

| Lane | Input | Creative stages |
|---|---|---|
| image | image URL (`factory.py add-images`) | planner-agent -> developer-agent (hand-written TSX in `src/videos/`, registered in `src/Root.tsx`) |
| payload | LLM payload files from n8n in `components/` (`download_components.py` from `ComponentLinks.csv`) | `prepare_components.py` generates TSX into `src/payload/videos/`; `factory.py sync-payloads --account Account_N` imports them |
| hyperframes | a brief/idea (no source image needed) | build a HyperFrames project (HTML + GSAP) in `hyperframes-video-creation/<Name>/` using the `/hyperframes` skill, then `factory.py add-hyperframes --account A --project <Name>` (enters at `built`) |

There is also a fully autonomous **cloud lane** (`cloud/`, see `cloud/README.md`): images uploaded to a private Supabase Storage bucket (one-click `cloud/uploader/upload.bat`) are analysed, designed and coded by Kimi K3 (vision), repaired by a tool-using Claude Sonnet agent when checks or renders fail, gated like `factory.py check`, rendered through the same `modal_render.py`/`render_contract.py`, and published as MP4s to Google Drive `Videos/<date>/` with a Supabase `cloud_jobs` ledger; source images are deleted after `done` (moved to `failed/` on failure). It runs 24/7 in Docker (Ubuntu/EC2) or on Modal, registers components only in `src/cloud/CloudRoot.tsx` inside its own container, and never writes `pipeline/render_queue.json` or `pipeline/jobs.csv`.

## Choosing an engine

Both engines live side by side; pick per video:

- **Remotion** (`remotion-video-creation/`): React/TSX components, best for icon reconstructions from a source image and the n8n payload lane.
- **HyperFrames** (`hyperframes-video-creation/<Name>/`): HTML + GSAP scenes, motion paths, a live Studio preview (`npx hyperframes preview`), registry blocks. Best for scene-style motion graphics (journeys, maps, multi-element choreography). Gate: `npx hyperframes check`.

New HyperFrames project: `cd hyperframes-video-creation; npx hyperframes init <Name> --example blank --resolution landscape-4k --non-interactive` (or `portrait-4k` / `square-4k`). Author it at the Adobe size: HyperFrames renders at the composition size, no scaling. Keep stock clips text-free and silent.

## Rendering: Modal only

All renders run on Modal through one file, `modal_render.py` (Stock_Factory root), into the `remotion-renders` volume as `Account_<n>/<id>.mp4`. Nothing is rendered locally.

| Engine | Modal image | Function |
|---|---|---|
| Remotion | `node:20-bookworm-slim` + Chrome libs, `npm ci` from `remotion-video-creation/package-lock.json`, `remotion browser ensure` | `render_remotion` (4 CPU, 8 GB) |
| HyperFrames | `render/Dockerfile.hyperframes` = the official `hyperframes render --docker` image (pinned Chrome headless shell, FFmpeg, fonts), HyperFrames 0.9.16 | `render_hyperframes` (6 CPU, 12 GB) |

**The render contract (`render_contract.py`) defines exactly what Modal accepts. Never hand-edit `pipeline/render_queue.json`; only `factory.py queue` writes it.** Each job carries `schema, id, account, engine, composition_id, project, width, height, fps, frames, target_width, target_height, scale, props`, and must satisfy:

- `id`: letters, digits, `-`, `_` (it becomes the MP4 name); `account`: `Account_<n>`; no duplicate `account/id`.
- `fps` in 24/25/30/50/60; duration strictly between 5 s and 60 s.
- Target is the Adobe size for the composition shape. Remotion reaches it with `--scale` (must land on whole pixels). HyperFrames must already be that size (scale 1).
- Remotion `composition_id`: only `A-Z a-z 0-9 -` (Remotion rejects `_`), registered in `Root.tsx` with the same size/fps/frames as the ledger.
- HyperFrames project: `index.html` root matches the ledger, `package.json` pins `hyperframes@0.9.16` (same as the Modal image), `hyperframes lint` has no errors, every `src`/`href` asset exists under the project and uses `assets/...` (no leading `/`).
- No machine-local paths (`C:\...`, `file://`) anywhere in sources; Modal is Linux.

Where it is enforced:

1. `factory.py check`: the job must already satisfy the contract to reach `reviewed`.
2. `factory.py queue`: validate + local preflight. Failures stay `reviewed` with the reason in `notes`; only passing jobs become `render_queued`. `factory.py preflight` re-checks the current queue.
3. `modal run modal_render.py`: re-validates locally, skips jobs whose MP4 is already on the volume, then re-validates inside the container.
4. In the container: render to `/tmp`, ffprobe (h264, yuv420p, exact target size, duration within 0.5 s) before copying to the volume. A failed or retried render never leaves a partial file. The full error tail is printed on failure.

Commands (from `Stock_Factory`):

```powershell
uv run --no-project --python 3.12 python factory.py queue
uvx modal run modal_render.py                 # render the queue
uvx modal run modal_render.py::smoke          # 2 s test of both engines; writes nothing to the volume
cd remotion-video-creation; uv run --no-project --with modal python download_renders.py; cd ..
uv run --no-project --python 3.12 python factory.py verify
```

Run `modal run modal_render.py::smoke` after changing `package.json`, `render/Dockerfile.hyperframes` or the HyperFrames version. Upgrading HyperFrames: re-copy `dist/docker/Dockerfile.render` (keep the ENTRYPOINT removed), bump `HYPERFRAMES_VERSION` in `render_contract.py`, and bump each project's `package.json` pin.

## Stage machine

`queued -> planned -> built -> reviewed -> render_queued -> rendered_verified -> metadata_done -> cleaned` (side states: `rendered_needs_rerender`, `blocked`).

| Stage | Who | Command |
|---|---|---|
| queued -> planned | `agents/planner-agent.md` (image lane) | `factory.py next --account A`, write `pipeline/specs/<job_id>.md`, `factory.py set <id> --status planned` |
| planned -> built | `agents/developer-agent.md` | `factory.py set <id> --component-name X --status built` |
| payload -> built | scripts | `python download_components.py`, `python prepare_components.py`, `factory.py sync-payloads --account A` |
| built -> reviewed | gate | `factory.py check` (Remotion: tsc, eslint, compositions, forbidden-pattern scan; HyperFrames: `hyperframes check`) |
| reviewed -> render_queued | gate | `factory.py queue` (contract + preflight), then `uvx modal run modal_render.py` |
| download | script | `cd remotion-video-creation; uv run --no-project --with modal python download_renders.py` |
| -> rendered_verified | gate | `factory.py verify` (ffprobe vs Adobe rules) |
| -> metadata_done | `agents/metadata-agent.md` | `factory.py metadata-plan`, write `metadata/<Account>.csv`, `factory.py metadata-check` |
| -> cleaned | `skills/cleanup_rendered_components` | `factory.py cleanup-plan`, direct edits, `factory.py set <id> --status cleaned` |

`factory.py status` shows counts and consistency warnings. `--force` on `set` bypasses transition rules; use only deliberately.

## Working loop

1. `factory.py status`.
2. Take the earliest stage with work, run its agent/command, advance the ledger.
3. Stop and report when a step needs the user (Modal run, download, blockers).
4. Never mark a stage done without running its gate.

The `A1-002` job (`CloudServerOutlineReveal`) is `built`; legacy jobs marked Done are `cleaned`. The two composition warnings in `status` for already-rendered legacy compositions are expected. `H2-001` (`AirplaneJourney`, HyperFrames) is `render_queued`.
