"""Publish: move a verified render from the Modal volume to Google Drive.

Order of operations (a failure at any step leaves the volume file intact):
  1. download the MP4 from the remotion-renders volume to a temp file
  2. verify the byte size against the volume listing
  3. ffprobe + render_contract.check_render (h264, yuv420p, exact size, duration)
  4. resumable upload to Drive <root>/Videos/<YYYY-MM-DD>/<job_id>.mp4
     (date = today in Asia/Karachi, the day the video was generated) and
     verify the uploaded size
  5. only then delete the volume copy
  6. delete the source image (+ sidecar) from the staging bucket

Drive receives ONLY the MP4 - never source images. This module never touches
any local renders/ folder.
"""

from __future__ import annotations

import logging
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import Config
from .drive import Drive
from .gates import build_render_job
from .staging import Staging

log = logging.getLogger("worker.publish")


class VerificationError(RuntimeError):
    """The encoded MP4 violates the Adobe/render contract."""


@dataclass
class Published:
    url: str
    file_id: str
    day: str


def local_day(cfg: Config) -> str:
    now = datetime.now(timezone.utc) + timedelta(minutes=cfg.utc_offset_minutes)
    return now.strftime("%Y-%m-%d")


def discard_render(job: dict) -> None:
    """Remove a rejected render from the volume so the job can be re-rendered."""
    import modal
    from modal_render import VOLUME_NAME

    volume = modal.Volume.from_name(VOLUME_NAME, version=2)
    volume.remove_file(f"{job['account']}/{job['id']}.mp4")


def publish(cfg: Config, drive: Drive, staging: Staging, job: dict) -> Published:
    import modal
    import render_contract as rc
    from modal_render import VOLUME_NAME

    remote_path = f"{job['account']}/{job['id']}.mp4"
    volume = modal.Volume.from_name(VOLUME_NAME, version=2)
    entries = {entry.path.lstrip("/"): entry.size
               for entry in volume.listdir("/", recursive=True)}
    if remote_path not in entries:
        raise FileNotFoundError(f"{remote_path} is not on the {VOLUME_NAME} volume")
    remote_size = entries[remote_path]

    with tempfile.TemporaryDirectory(prefix="sf-publish-") as scratch:
        local = Path(scratch) / f"{job['id']}.mp4"
        with local.open("wb") as handle:
            for chunk in volume.read_file(remote_path):
                handle.write(chunk)
        if local.stat().st_size != remote_size:
            raise RuntimeError(f"downloaded {local.stat().st_size} bytes, "
                               f"volume reports {remote_size}")

        info = rc.ffprobe(local)
        problems = rc.check_render(info, build_render_job(job))
        if problems:
            raise VerificationError("; ".join(problems))

        day = local_day(cfg)
        folder_id = drive.videos_day_folder(day)
        meta = drive.upload_file(folder_id, f"{job['id']}.mp4", local)
        log.info("%s: uploaded to Drive Videos/%s (%s bytes)", job["id"], day, meta["size"])

    volume.remove_file(remote_path)
    log.info("%s: removed %s from the Modal volume after verified upload",
             job["id"], remote_path)

    try:  # the video is safe; a stray staging object must not fail the job
        staging.delete(job["storage_key"], job.get("sidecar_key") or "")
        log.info("%s: deleted source image from staging", job["id"])
    except Exception as exc:  # noqa: BLE001
        log.warning("%s: could not delete staging source (%s); it can be removed by hand",
                    job["id"], exc)

    return Published(url=meta.get("webViewLink") or f"drive:{meta['id']}",
                     file_id=meta["id"], day=day)
