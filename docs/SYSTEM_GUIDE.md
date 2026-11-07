# Stock Factory: System Guide for AI Agents

This is the full handoff document for any AI model (Claude, GPT/Codex, Gemini, Copilot, Cursor, Kimi and others) working in `F:\Stock_Income\Stock_Factory`. Read it once before changing anything. `AGENTS.md` is the short operational playbook. This guide explains the whole system, why it is built this way, and the traps already hit.

Owner: Asim. He often writes in Hindi or Hinglish; reply in English. Last updated 2026-11-05.

---

## 1. What this system does

It produces **text-free motion-graphics stock videos for Adobe Stock** and tracks each one from idea to upload-ready MP4 plus metadata.

- Two video engines live side by side: **Remotion** (React/TSX) and **HyperFrames** (HTML + GSAP).
- **One ledger** (`pipeline/jobs.csv`) tracks every video through **one stage machine**.
- **All rendering happens on Modal** (modal.com) through one file, `modal_render.py`.
- **One contract**, `render_contract.py`, defines exactly what Modal accepts, so renders don't fail halfway.
- Output is organised by Adobe Stock contributor account: `Account_1`, `Account_2`, and so on.

It replaced three older folders: `Remotion+Scale\Scale_Gates`, `Remotion+Scale\remotion-video-creation` and `n8n+remotion`. The first two were deleted after the merge. `F:\Stock_Income\n8n+remotion` still exists only because it holds 303 old rendered videos. **Do not touch it.**

---

## 2. Non-negotiable rules

1. **Never delete, move, rename, modify, or even list/inspect rendered videos or any `renders` folder** (here, in `n8n+remotion`, or inside HyperFrames projects). Only `download_renders.py` writes to `remotion-video-creation/renders/`, and only `factory.py verify` reads it (ffprobe).
2. **Adobe Stock sizes only:** 3840x2160 (horizontal), 2160x3840 (vertical), 2160x2160 or 1080x1080 (square). **Never 3840x3840.** Codec H.264, `yuv420p`. Duration **strictly between 5 and 60 seconds**.
3. **Videos are text-free and unbranded.** No titles, labels, numbers, logos, trademarks, watermarks or icon libraries (Lucide, Font Awesome and the like). Draw original vector geometry.
4. **Animation is frame-driven only.** Remotion uses `useCurrentFrame()`/`interpolate()`, never CSS animations or transitions. HyperFrames uses a paused GSAP timeline: no `Date.now()`, no unseeded `Math.random()`, no timers, no `repeat: -1`.
5. **Stock clips are silent** unless Asim asks for audio.
6. **Never hand-edit `pipeline/render_queue.json` or `modal_render.py` to add jobs.** Only `factory.py queue` writes the queue.
7. **Cleanup** (deleting source code) only after a verified render exists for that job. Never delete an MP4.
8. **Never mark a stage done without running its gate command.** The `--force` flag is for deliberate fixes only.
9. Ask before destructive or costly actions: deleting folders, or starting a real Modal render batch.

---

## 3. Environment (Windows 11, PowerShell 5)

| Tool | How to call it | Notes |
|---|---|---|
| Python | `uv run --no-project --python 3.12 python <script>` | Bare `python` is a Windows Store shim and does not work. |
| Python + Modal SDK | `uv run --no-project --with modal python <script>` | Needed for `download_renders.py`. |
| Modal CLI | `uvx modal run modal_render.py` | Already logged in (`~/.modal.toml`, your Modal workspace). Modal 1.6.3. |
| Node | `node` v24, `npx` | `npm install` already done in `remotion-video-creation`. |
| HyperFrames CLI | `npx hyperframes <cmd>` | Pinned to **0.9.16**. |
| ffprobe | on PATH | Used by `factory.py verify`. |

PowerShell gotchas:
- PowerShell 5 has no `&&` or `||`. Use `;` and `if ($?) { ... }`.
- `uvx modal ... 2>&1` turns harmless stderr warnings (a Python 3.16 asyncio DeprecationWarning) into red "NativeCommandError" text and can report exit code 1 even when the app succeeded. Read the actual output: look for `✓ App completed` / `SMOKE OK` / `OK`.
- Set `$env:PYTHONIOENCODING='utf-8'` before `uvx modal` to avoid Unicode errors in the console.

---

## 4. Directory map

```text
Stock_Factory/
├── AGENTS.md                  short playbook (read first)
├── CLAUDE.md, GEMINI.md       pointers to AGENTS.md + this guide
├── README.md                  human overview
├── docs/SYSTEM_GUIDE.md       this file
├── factory.py                 orchestrator CLI + ledger logic (stdlib only)
├── render_contract.py         what Modal accepts (stdlib only, also shipped into Modal images)
├── modal_render.py            the ONLY renderer (Remotion + HyperFrames on Modal)
├── render/Dockerfile.hyperframes   official HyperFrames render image (ENTRYPOINT removed)
├── download_components.py     payload lane: downloads n8n payloads listed in ComponentLinks.csv
├── prepare_components.py      payload lane: turns payloads into Remotion TSX
├── accounts/Account_N/brief.md      niche brief per Adobe account (Jobs.legacy.csv = imported history)
├── agents/                    role prompts: planner, developer, metadata
├── skills/                    procedures: download_renders, cleanup_rendered_components, svg_generation
├── pipeline/
│   ├── jobs.csv               THE LEDGER (source of truth)
│   ├── render_queue.json      generated by `factory.py queue`, read by modal_render.py
│   └── specs/<job_id>.md      planner specs (image lane)
├── components/                payload lane working dir (raw payloads + component-status.csv; git-ignored)
├── metadata/Account_N.csv     Adobe Stock metadata per account
├── remotion-video-creation/   Remotion engine
│   ├── src/index.ts, src/Root.tsx        image-lane compositions are registered in Root.tsx
│   ├── src/videos/<Name>.tsx             hand-written image-lane components
│   ├── src/payload/PayloadRoot.tsx       GENERATED by prepare_components.py, do not hand-edit
│   ├── src/payload/videos/<NNN-Id>/      GENERATED payload components
│   ├── download_renders.py               Modal volume -> renders/Account_N/
│   └── renders/Account_N/<id>.mp4        downloaded final videos (never touch by hand)
└── hyperframes-video-creation/
    └── <ProjectName>/         one HyperFrames project per video
        ├── index.html         root composition: size, fps, duration, mounts scenes
        ├── compositions/*.html  scenes (<template> files)
        ├── package.json       pins hyperframes@0.9.16
        └── renders/, .hyperframes/, .thumbnails/   Studio artifacts; never touch renders/
```

---

## 5. The ledger: `pipeline/jobs.csv`

One row per video. Columns:

| Column | Meaning |
|---|---|
| `job_id` | `A1-004` (image lane, Account_1), `P20261105-001` (payload batch), `H2-001` (HyperFrames, Account_2) |
| `lane` | `image`, `payload` or `hyperframes` |
| `account` | `Account_<n>`, which decides the render folder |
| `input` | image URL (image), payload source file (payload), project folder name (hyperframes) |
| `component_name` / `composition_id` | Remotion composition id, or HyperFrames project name |
| `status` | stage (see below) |
| `width,height,fps,frames` | filled by `factory.py check` from the real composition |
| `output_id` | MP4 file name without `.mp4` (`-r2`, `-r3` are appended on re-render) |
| `source_path` | source file or folder (relative to `remotion-video-creation/`) |
| `notes` | last gate result or failure reason; read this first when something is stuck |
| `updated_at` | UTC timestamp |

### Stage machine

```text
queued -> planned -> built -> reviewed -> render_queued -> rendered_verified -> metadata_done -> cleaned
side states: rendered_needs_rerender, blocked
```

Allowed transitions without `--force`:

| From | To |
|---|---|
| queued | planned, blocked |
| planned | built, blocked, queued |
| built | reviewed, blocked, planned |
| reviewed | render_queued, blocked, built |
| render_queued | rendered_verified, rendered_needs_rerender, reviewed, blocked |
| rendered_needs_rerender | render_queued, reviewed, built, blocked |
| rendered_verified | metadata_done, cleaned, rendered_needs_rerender |
| metadata_done | cleaned |
| blocked | queued, planned, built, reviewed |

The gates move most transitions; use `set --status` only for the creative stages (`planned`, `built`):

| Transition | Done by |
|---|---|
| queued -> planned | planner writes `pipeline/specs/<job_id>.md`, then `factory.py set <id> --status planned` (refuses if the spec is missing) |
| planned -> built | developer, then `factory.py set <id> --component-name <Name> --status built` |
| built -> reviewed | `factory.py check` |
| reviewed -> render_queued | `factory.py queue` |
| render_queued -> rendered_verified / rendered_needs_rerender | `factory.py verify` |
| rendered_verified -> metadata_done | `factory.py metadata-check` |
| -> cleaned | cleanup skill, then `factory.py set <id> --status cleaned` |

---

## 6. The three lanes

### 6.1 Image lane (Remotion, hand-built from a reference image)

1. `factory.py add-images --account Account_1 <url> [<url> ...]` (or `--file urls.txt`) adds `queued` jobs.
2. **Planner** (`agents/planner-agent.md`): `factory.py next --account Account_1` shows the next job. Study the image, read `accounts/<Account>/brief.md`, and write `pipeline/specs/<job_id>.md`. The spec covers geometry, colours, layer order, duration (>5 s and <60 s, chosen from complexity) and the animation timeline. Then `set --status planned`.
3. **Developer** (`agents/developer-agent.md`): write `remotion-video-creation/src/videos/<Name>.tsx` and register `<Composition id="<Name>" .../>` in `src/Root.tsx`. Then `factory.py set <id> --component-name <Name> --status built`.
4. `factory.py check` runs tsc, eslint, `remotion compositions`, a forbidden-pattern scan (SVG `<text>`, icon libraries, CSS animation) and the render contract. Passing jobs become `reviewed`.

Remotion composition rules:
- The id uses only `A-Z a-z 0-9 -`. **Remotion rejects `_`.**
- Author at a size that scales to the Adobe size by a whole number: 1920x1080 at 30 fps, scaled 2x on Modal to 3840x2160. Other options are 1080x1080 to 2160x2160 or 1080x1920 to 2160x3840.

### 6.2 Payload lane (Remotion, generated by n8n/LLM)

1. Put Google Drive links in `ComponentLinks.csv` at the Stock_Factory root. The file doesn't exist yet; `download_components.py` defines its format.
2. `uv run --no-project --python 3.12 python download_components.py` downloads them into `components/`.
3. `uv run --no-project --python 3.12 python prepare_components.py` parses each payload and writes:
   - `src/payload/videos/<NNN-CompId>/`
   - a regenerated `src/payload/PayloadRoot.tsx`
   - `components/component-status.csv`

   It **wipes and regenerates** `src/payload/videos` every run and avoids ids used in `Root.tsx`.
4. `factory.py sync-payloads --account Account_N` imports rows into the ledger. `--account` is required, because every render needs an account folder. Status mapping: `prepared`→`built`, `invalid_payload`→`blocked`.
5. `factory.py check` (same gate). It also marks passing rows `registered` in `component-status.csv`.

### 6.3 HyperFrames lane (HTML + GSAP)

Use it for scene-style motion graphics: journeys, maps, motion paths and multi-element choreography. **Load the `/hyperframes` skill before writing compositions** (and `/hyperframes-cli` or `/hyperframes-registry` as needed).

1. `cd hyperframes-video-creation; npx hyperframes init <Name> --example blank --resolution landscape-4k --non-interactive --skill hyperframes`. Use `portrait-4k` or `square-4k` for other shapes. **Author at the final Adobe size**: HyperFrames renders at the composition size, with no scaling step.
2. Build the video:
   - `index.html` root holds `data-width/height/duration/fps` and mounts scenes.
   - Each scene is a `compositions/<scene>.html` file wrapped in `<template>`, which registers `window.__timelines["<id>"] = tl`.
3. Iterate:
   - `npx hyperframes check --json` must show no errors.
   - Use `npx hyperframes snapshot --at 1,5,10 --no-end -o .hyperframes/snapN` and look at the frames.
   - `npx hyperframes preview` starts the Studio (it printed `http://localhost:3002` for AirplaneJourney).
4. `factory.py add-hyperframes --account Account_2 --project <Name> --notes "..."` adds the job at `built`.
5. `factory.py check` runs `hyperframes check`, reads the size from `index.html`, and checks the render contract. Passing jobs become `reviewed`.

HyperFrames lessons from the first project (`AirplaneJourney`):
- **For stroke "draw-on" animations, use `pathLength="1000"`**, with CSS `stroke-dasharray: 1000 2000` and `stroke-dashoffset: 1020`, tweened to 0. With `pathLength="1"`, GSAP rounds the offset to whole numbers, so lines pop in instead of drawing. An offset slightly above the length hides the round-cap dot at the path start.
- Put `immediateRender: false` on every `fromTo` after the first one that targets the same element. Otherwise the last `from` value shows at time 0; this is what made the landing ripple visible from frame 0.
- Never put a CSS `transform` on an element GSAP transforms. Use `gsap.set` instead. For motion-path movers, use an HTML wrapper (`xPercent/yPercent: -50`) rather than an SVG `<g>`.
- To animate a timed `.clip` element, animate its children, not the clip itself.
- Expected, harmless check warnings: `film_silent` (deliberate), `dead_stretch` (it doesn't notice stroke drawing), and `rotation_pivot_drift` on an element that follows a motion path.

---

## 7. Rendering on Modal

### 7.1 Flow

```powershell
cd F:\Stock_Income\Stock_Factory
uv run --no-project --python 3.12 python factory.py queue        # contract + preflight -> render_queue.json
uv run --no-project --python 3.12 python factory.py preflight    # optional re-check of the queue
$env:PYTHONIOENCODING='utf-8'; uvx modal run modal_render.py     # renders every job in the queue
cd remotion-video-creation; uv run --no-project --with modal python download_renders.py; cd ..
uv run --no-project --python 3.12 python factory.py verify       # ffprobe -> rendered_verified / rendered_needs_rerender
```

Smoke test (a 2-second render per engine to `/tmp`; nothing is written to the volume):
```powershell
uvx modal run modal_render.py::smoke
uvx modal run modal_render.py::smoke --remotion-composition CloudServerOutlineReveal --hyperframes-project AirplaneJourney
```
Run it after changing `remotion-video-creation/package.json`, `render/Dockerfile.hyperframes` or the HyperFrames version. Last smoke run, 2026-11-05: both engines `SMOKE OK`, 3840x2160 h264.

### 7.2 Modal setup (`modal_render.py`)

- App: `stock-factory-renderer`.
- Volume: `remotion-renders`, layout `Account_<n>/<id>.mp4`. This layout is what `download_renders.py` expects.

| | Remotion | HyperFrames |
|---|---|---|
| Image | `node:20-bookworm-slim` + Chrome libs + ffmpeg; `npm ci` from `package-lock.json`; `npx remotion browser ensure`; source added last | `render/Dockerfile.hyperframes` (the image `hyperframes render --docker` builds: Chrome headless shell, pinned FFmpeg 8, Noto fonts) built with `HYPERFRAMES_VERSION=0.9.16`; `.entrypoint([])` |
| Function | `render_remotion`: 4 CPU, 8 GB | `render_hyperframes`: 6 CPU, 12 GB |
| Command | `npx remotion render src/index.ts <id> /tmp/out/<id>.mp4 --codec h264 --pixel-format yuv420p --image-format jpeg --jpeg-quality 95 --x264-preset veryfast --concurrency 4 --scale <s> --timeout 120000` | `hf-render <copy of project> --output /tmp/out/<id>.mp4 --format mp4 --fps <fps> --quality delivery --workers 4 --no-browser-gpu --no-best-effort --strict` |
| Uploaded source | `remotion-video-creation/` minus node_modules, renders, out, build, *.py | `hyperframes-video-creation/` minus node_modules, renders, .hyperframes, .thumbnails |

Every function:
- Re-validates the job.
- Refuses to overwrite an existing MP4.
- Renders to `/tmp`.
- ffprobes the result.
- Only then copies it to the volume (`.part` file, then atomic rename) and commits.

As a result, **a failed or retried render never leaves a partial file**. Before this, a partial file caused "file already exists" errors on retry. Retries: 1, after 10 s. Timeout: 1 h. Max 10 containers. On failure, the last 60 log lines are in the exception.

The local entrypoint, before spending money:
- re-runs the contract and preflight;
- skips jobs whose MP4 is already on the volume;
- skips invalid jobs and lists the reason.

It exits non-zero if anything failed or was skipped as invalid.

### 7.3 The render contract (`render_contract.py`)

Queue job fields (`schema` 2):

```json
{"schema": 2, "id": "AirplaneJourney", "account": "Account_2", "engine": "hyperframes",
 "composition_id": "AirplaneJourney", "project": "AirplaneJourney",
 "width": 3840, "height": 2160, "fps": 30, "frames": 600,
 "target_width": 3840, "target_height": 2160, "scale": 1.0, "props": {}}
```

`validate_job` (pure checks, run locally and inside Modal):
- `id` matches `^[A-Za-z0-9][A-Za-z0-9_-]{0,119}$`. It becomes the MP4 name.
- `account` matches `Account_<n>`. No duplicate `account/id` in the queue.
- `engine` is `remotion` or `hyperframes`.
- `fps` is one of 24, 25, 30, 50 or 60, and 5 s < frames/fps < 60 s.
- The target is the Adobe size for the composition's shape (`adobe_stock_target`).
- **Remotion:**
  - the composition id uses only `A-Z a-z 0-9 -`;
  - `scale` equals the expected scale, and width×scale and height×scale land exactly on the target.
- **HyperFrames:** `scale` is 1, and the composition is already the target size.
- `props` is a JSON object. For HyperFrames it is passed as `--variables` with `--strict-variables`.

`preflight` (local checks, run at `queue`, `preflight` and Modal submit):
- **Remotion:**
  - `package-lock.json` exists;
  - no `C:\` or `file://` paths in `src`;
  - `remotion compositions` succeeds;
  - each composition exists with the same size, fps and frames as the ledger.
- **HyperFrames:**
  - `index.html` exists and matches the ledger;
  - `package.json` pins `hyperframes@0.9.16`;
  - no machine-local paths;
  - every `src`/`href` asset exists, with no leading `/`;
  - the project is under 1.5 GB;
  - `hyperframes lint` reports no errors.

`check_render` (after the render, in Modal, and again in `factory.py verify`): h264, `yuv420p` or `yuvj420p`, exact target size, and duration within ±0.5 s of frames/fps.

If `queue` rejects a job, it stays `reviewed` with `preflight failed: ...` in `notes`. Fix the cause, then run `factory.py queue` again.

### 7.4 After rendering

- `download_renders.py`, run from `remotion-video-creation`:
  - downloads each `Account_N/<id>.mp4` to `renders/Account_N/` through a `.tmp` file with a byte-size check;
  - deletes the remote copy only after the local copy is verified;
  - `--dry-run` lists files without downloading or deleting.
- `factory.py verify` gates every `render_queued` job that has a file on disk, using the same `check_render`. Results go to `rendered_verified`, or to `rendered_needs_rerender` with the reason. The next `queue` re-queues a failed job as `<id>-r2` (and so on), so it never overwrites.

---

## 8. Metadata stage

- `factory.py metadata-plan` lists verified renders per account.
- Follow `agents/metadata-agent.md` (the Adobe Stock keyword prompt) and write `metadata/<Account_N>.csv` with columns `Filename,Title,Keywords,Category,Releases`:
  - `Filename` = `<output_id>.mp4`;
  - Title: 200 characters or fewer;
  - Keywords: 1–49, unique, comma-separated;
  - Category: 5, 8, 16 or 19.
- `factory.py metadata-check` validates the file and moves passing jobs to `metadata_done`.

## 9. Cleanup stage

Follow `skills/cleanup_rendered_components/SKILL.md`:
1. `factory.py cleanup-plan` is read-only and lists DELETE/KEEP per job.
2. Edit the files directly; there is no cleanup script.
   - **Image lane:** delete `src/videos/<Name>.tsx` and its `Root.tsx` registration.
   - **Payload lane:** delete the payload folder and its `PayloadRoot.tsx` entry.
   - **HyperFrames:** delete the project folder.
3. Run `npx tsc --noEmit`.
4. `factory.py set <id> --status cleaned`.

Never delete an MP4.

---

## 10. Command reference (`factory.py`)

Prefix every command with `uv run --no-project --python 3.12 python factory.py`.

| Command | Purpose |
|---|---|
| `init` | create folders and an empty ledger (already done) |
| `add-images --account A url... \| --file f.txt` | image-lane jobs at `queued` |
| `import-jobs --account A --csv file` | import a legacy Scale_Gates `Jobs.csv` (`url,Status`: blank→queued, "Render Ready"→built, "Done"→cleaned) |
| `sync-payloads --account A` | payload results into the ledger |
| `add-hyperframes --account A --project Name [--notes]` | HyperFrames job at `built` |
| `status` | counts per lane/account plus consistency warnings |
| `next [--status queued] [--lane L] [--account A] [--limit N]` | next jobs, plus which agent handles them |
| `set <job_id> [--status S] [--component-name N] [--composition-id] [--width] [--height] [--fps] [--frames] [--notes] [--force]` | edit or advance a job |
| `check [--no-promote]` | review gate for every `built` job |
| `queue [--account A]` | contract + preflight, then write `render_queue.json` |
| `preflight` | re-validate the current queue |
| `verify` | ffprobe downloaded renders |
| `metadata-plan` / `metadata-check` | metadata stage |
| `cleanup-plan [--require-metadata]` | read-only cleanup list |

---

## 11. Current state (2026-11-05)

| Job(s) | Lane / account | Status | Note |
|---|---|---|---|
| A1-001, A1-003 and one more | image / Account_1 | cleaned | legacy "Done" |
| A1-002 | image / Account_1 | built | **`component_name` is empty**, so `check` fails. Fix: `set A1-002 --component-name CloudServerOutlineReveal` (if that's the right image), then `check`. |
| 46 jobs | image / Account_1 | queued | waiting for the planner |
| H2-001 `AirplaneJourney` | hyperframes / Account_2 | **render_queued** | 20 s, 3840x2160, 30 fps, silent. Next step: `uvx modal run modal_render.py`. |

- Account_2 has no image jobs; its legacy `Jobs.csv` was empty.
- `status` prints two expected warnings: `CloudServerOutlineReveal` and `MicrochipProcessorOutlineReveal` are registered in `Root.tsx` but not linked in the ledger. They were rendered earlier and may be cleanup candidates once their renders are confirmed.
- A local Studio render exists at `hyperframes-video-creation/AirplaneJourney/renders/`. It belongs to Asim; leave it alone.

**AirplaneJourney storyboard** (`compositions/flight.html`):

| Time | What happens |
|---|---|
| 0.2–4.6 s | Top-down airliner outline draws itself (sky-blue stroke), then fills white. |
| 5.6–7.2 s | It shrinks onto a navy globe horizon while the grid draws in and clouds fade in. |
| 7.4–9.6 s | A dashed route draws from the origin marker to an orange destination pin. |
| 9.6–16.4 s | The plane flies the arc (GSAP MotionPathPlugin, `autoRotate`) with a synced white trail. |
| 16.4–17.8 s | The plane lands into the pin with one ripple. |
| 17.8–20 s | Hold. |

---

## 12. Extending the system

- **New account:**
  1. create `accounts/Account_3/brief.md`;
  2. use `--account Account_3` everywhere.

  The render folders are created automatically.
- **New HyperFrames video:** follow §6.3, then `add-hyperframes`, `check` and `queue`.
- **Upgrading HyperFrames:**
  1. copy `dist/docker/Dockerfile.render` from the new npm package into `render/Dockerfile.hyperframes`, keeping the header comment and the removed ENTRYPOINT;
  2. bump `HYPERFRAMES_VERSION` in `render_contract.py`;
  3. bump each project's `package.json` pin (`npx hyperframes@latest upgrade --project .`);
  4. run the smoke test.
- **Upgrading Remotion:** `npm install` in `remotion-video-creation`, keeping `package-lock.json` committed, then `check` and the smoke test.
- **Changing Modal resources:** edit `cpu`/`memory` on the functions in `modal_render.py`. HyperFrames uses about 256 MB+ per Chrome worker at 4K, so keep memory ≥ 3 GB per worker.

## 13. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `python` opens the Microsoft Store or does nothing | Use `uv run --no-project --python 3.12 python ...` |
| `queue` prints `FAIL ... preflight failed` | Read the reason in `notes`, fix the source, then `check`/`queue` again. Never edit the queue by hand. |
| Remotion "composition id can only contain..." | Remove `_` and spaces from the id |
| Render size wrong / non-integer scale | Author Remotion at 1920x1080 / 1080x1080 / 1080x1920; author HyperFrames at the 4K preset |
| Modal: "Refusing to replace existing render" | The MP4 is still on the volume. Run `download_renders.py`, or re-queue (→ `-r2`). |
| Modal: `SKIP ... already on the volume` | Same: download first |
| HyperFrames render blank or frozen scene | Host `id`, scene root `data-composition-id` and the `__timelines` key must all match; register the timeline at the end of the script |
| Lines pop instead of drawing (HyperFrames) | Use `pathLength="1000"` (see §6.3) |
| Element visible at frame 0 when it shouldn't be | `immediateRender: false` on later `fromTo`s |
| `uvx modal` shows red NativeCommandError text | Harmless stderr warning; check for `✓ App completed` |
| Need to see what Modal did | The URL printed at the end (`https://modal.com/apps/<your-workspace>/...`) has full logs |

## 14. Checklist for any AI agent

- [ ] Read `AGENTS.md` and this guide. Run `factory.py status`.
- [ ] Work only on the earliest stage that has jobs, unless Asim asks for something specific.
- [ ] Load the matching agent or skill doc (`agents/*.md`, `skills/*/SKILL.md`, `/hyperframes`).
- [ ] Run the gate (`check`, `queue`, `verify`, `metadata-check`) instead of setting statuses by hand.
- [ ] Never touch MP4s or `renders` folders. Never edit the render queue.
- [ ] Ask Asim before real Modal render batches or deletions.
- [ ] Update this guide and `AGENTS.md` when you change behaviour, commands or the current state.
