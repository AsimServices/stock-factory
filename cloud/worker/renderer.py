"""Render on Modal by reusing the existing stock-factory-renderer app.

This imports the repo's modal_render.py (the single render entrypoint) and
calls render_remotion exactly like `modal run modal_render.py` does: the
remotion-video-creation directory - including the freshly generated TSX - is
mounted per run, so nothing about the proven render path changes and
pipeline/render_queue.json is never written.
"""

from __future__ import annotations

import logging
from typing import Any

from .config import Config
from .gates import build_render_job

log = logging.getLogger("worker.renderer")


def _modal_render():
    import modal_render  # on sys.path via config.load()
    return modal_render


def existing_outputs() -> set[str]:
    """Account_<n>/<id>.mp4 paths already on the remotion-renders volume."""
    import modal
    mr = _modal_render()
    volume = modal.Volume.from_name(mr.VOLUME_NAME, version=2)
    try:
        return {entry.path.lstrip("/") for entry in volume.listdir("/", recursive=True)}
    except Exception:  # noqa: BLE001 - empty/new volume
        return set()


def _client():
    """Inside a Modal container (the `modal deploy` flavor) start the nested
    render app with the workspace user token from the secret; elsewhere the
    default client already uses MODAL_TOKEN_* / ~/.modal.toml."""
    import os
    import modal
    token_id, token_secret = os.environ.get("MODAL_TOKEN_ID"), os.environ.get("MODAL_TOKEN_SECRET")
    if not modal.is_local() and token_id and token_secret:
        return modal.Client.from_credentials(token_id, token_secret)
    return None


def render_jobs(cfg: Config, jobs: list[dict[str, Any]]) -> dict[str, str | Exception]:
    """Render a batch; returns {job id: summary or Exception}. Jobs whose MP4 is
    already on the volume (crash between render and publish) are skipped as OK."""
    import modal
    import render_contract as rc
    mr = _modal_render()

    results: dict[str, str | Exception] = {}
    already = existing_outputs()
    pending: list[dict[str, Any]] = []
    for job in jobs:
        render_job = build_render_job(job)
        problems = rc.validate_job(render_job)
        if problems:
            results[job["id"]] = RuntimeError("render contract: " + "; ".join(problems))
        elif f"{job['account']}/{job['id']}.mp4" in already:
            results[job["id"]] = f"{job['account']}/{job['id']}.mp4 already on the volume"
        else:
            pending.append(render_job)

    if pending:
        log.info("rendering %d job(s) on Modal: %s", len(pending),
                 ", ".join(job["id"] for job in pending))
        with modal.enable_output():
            with mr.app.run(client=_client()):
                outcomes = list(mr.render_remotion.map(pending, return_exceptions=True))
        for render_job, outcome in zip(pending, outcomes):
            if isinstance(outcome, BaseException):
                results[render_job["id"]] = Exception(str(outcome)[:4000])
            else:
                results[render_job["id"]] = str(outcome)
    return results
