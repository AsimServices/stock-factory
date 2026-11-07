# Gemini instructions

Read these before doing anything in this repository:

1. `AGENTS.md` — the short playbook (rules, lanes, stage machine, commands).
2. `docs/SYSTEM_GUIDE.md` — the full system guide (architecture, Modal render contract, current state, pitfalls).

Key rules: never touch rendered MP4s or any `renders` folder; all rendering is on Modal via `modal_render.py`; only `factory.py queue` writes `pipeline/render_queue.json`; run Python as `uv run --no-project --python 3.12 python ...`; reply to Asim in English.
