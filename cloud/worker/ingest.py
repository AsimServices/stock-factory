"""Ingest: poll the Supabase Storage staging bucket and create one ledger job
per image. The object stays in the bucket while the job runs; it is deleted at
`done` and moved under failed/ when the job fails. A same-name `.txt` object is
the per-image prompt override.

Deduplication is the unique storage_key column: the uploader prefixes every
batch with a timestamp, so re-uploading the same picture later is a new key.
An object whose key was already processed is skipped with a warning (rename it
to run it again).
"""

from __future__ import annotations

import hashlib
import logging
import re

from .config import Config
from .db import Ledger
from .staging import Staging

log = logging.getLogger("worker.ingest")


def _slug(stem: str) -> str:
    slug = re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", stem.lower())).strip("-")
    return slug[:40].rstrip("-") or "image"


def _job_id(account: str, stem: str, storage_key: str) -> str:
    digest = hashlib.sha1(storage_key.encode("utf-8")).hexdigest()[:6]
    number = account.split("_", 1)[1]
    return f"C{number}-{_slug(stem)}-{digest}"


def _split(cfg: Config, key: str) -> tuple[str, str]:
    """(account, file name) for a bucket key; Account_<n>/ first segment wins."""
    import render_contract as rc
    head, _, tail = key.partition("/")
    account = head if tail and rc.ACCOUNT.fullmatch(head) else cfg.default_account
    return account, key.rsplit("/", 1)[-1]


def ingest(cfg: Config, staging: Staging, ledger: Ledger, limit: int = 0) -> int:
    images = staging.list_images()
    if not images:
        return 0
    known = ledger.existing_storage_keys([item["key"] for item in images])
    created = 0
    for item in images:
        key = item["key"]
        if key in known:
            continue
        if item["size"] == 0:
            log.warning("skipping empty object %s", key)
            continue
        account, name = _split(cfg, key)
        stem = name.rsplit(".", 1)[0]
        sidecar = staging.sidecar_key(key)
        prompt_override = ""
        has_sidecar = staging.exists(sidecar)
        if has_sidecar:
            prompt_override = staging.download_bytes(sidecar).decode("utf-8", errors="replace").strip()
        row = {
            "id": _job_id(account, stem, key),
            "account": account,
            "storage_key": key,
            "sidecar_key": sidecar if has_sidecar else None,
            "source_name": name,
            "prompt_override": prompt_override or None,
            "status": "ingested",
        }
        if ledger.insert_job(row):
            created += 1
            log.info("ingested %s -> job %s (%s)", key, row["id"], account)
            if limit and created >= limit:
                break
        else:
            log.warning("%s was already processed and deleted from the ledger's point of view; "
                        "rename the file to run it again", key)
    return created


def load_image(staging: Staging, job: dict) -> bytes:
    return staging.download_bytes(job["storage_key"])
