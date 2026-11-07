# Stock Factory

Unified replacement for `Scale_Gates`, `remotion-video-creation` and `n8n+remotion`.

- `factory.py` — orchestrator CLI and ledger (`pipeline/jobs.csv`)
- `modal_render.py` — the only renderer: Remotion + HyperFrames on Modal
- `render_contract.py` — what Modal accepts; checked at `check`, `queue`, submit and in the container
- `render/Dockerfile.hyperframes` — official HyperFrames render image used on Modal
- `cloud/` — 24/7 autonomous cloud lane: images staged in Supabase Storage → Kimi K3 analysis/design/TSX → gates (Claude agent repairs failures) → Modal render → Google Drive `Videos/<date>/` (`cloud/README.md`)
- `AGENTS.md` — playbook: lanes, stage machine, safety rules
- `docs/SYSTEM_GUIDE.md` — full handoff guide for any AI model (`CLAUDE.md` / `GEMINI.md` point here)
- `agents/` — planner, developer, metadata agent roles
- `skills/` — download_renders, cleanup_rendered_components, svg_generation
- `accounts/Account_N/brief.md` — niche brief per account
- `remotion-video-creation/` — Remotion engine (`src/videos` image lane, `src/payload` payload lane), `download_renders.py`, `renders/`
- `hyperframes-video-creation/<Name>/` — HyperFrames engine, one project per video (e.g. `AirplaneJourney`)
- `download_components.py`, `prepare_components.py` — payload-lane scripts (`ComponentLinks.csv` goes in this root)

Quick start:

```powershell
uv run --no-project --python 3.12 python factory.py status
uv run --no-project --python 3.12 python factory.py add-images --account Account_1 <url>
```

Then follow `AGENTS.md` ("Rendering: Modal only"). `npm install` in `remotion-video-creation` is already done; Modal runs through `uvx modal ...` with the login in `~/.modal.toml`.
