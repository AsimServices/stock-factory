"""Input staging on Supabase Storage (private bucket, service-role access).

The one-click uploader puts images (and optional .txt prompt sidecars) into
the bucket; the worker ingests from it, deletes the source once the job is
`done`, and moves it under `failed/` when the job fails so it can be retried.
Images never land in Google Drive.

Key layout inside the bucket (first segment Account_<n> overrides the account):

    <batch-timestamp>/<name>.png           -> CLOUD_DEFAULT_ACCOUNT
    Account_2/<batch-timestamp>/<name>.png -> Account_2
    failed/<original key>                  -> failed jobs, skipped by ingest
"""

from __future__ import annotations

import logging
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import Config

log = logging.getLogger("worker.staging")

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
SIDECAR_EXT = ".txt"
MAX_DEPTH = 4


class Staging:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.base = f"{cfg.supabase_url}/storage/v1"
        self.bucket = cfg.staging_bucket
        self.session = requests.Session()
        self.session.headers.update({
            "apikey": cfg.supabase_key,
            "Authorization": f"Bearer {cfg.supabase_key}",
        })
        # Retry transient network errors / 5xx on every storage call.
        retry = Retry(total=4, backoff_factor=2, status_forcelist=(408, 429, 500, 502, 503, 504),
                      allowed_methods=None, raise_on_status=False)
        self.session.mount("https://", HTTPAdapter(max_retries=retry))

    def _check(self, response: requests.Response, action: str) -> requests.Response:
        if response.status_code >= 400:
            raise RuntimeError(f"storage {action} {response.status_code}: {response.text[:300]}")
        return response

    def ensure_bucket(self) -> None:
        """Create the private staging bucket if it does not exist (idempotent)."""
        response = self.session.post(f"{self.base}/bucket", json={
            "id": self.bucket, "name": self.bucket, "public": False}, timeout=30)
        if response.status_code < 400:
            log.info("created private storage bucket %s", self.bucket)
        elif "already exists" not in response.text.lower() and response.status_code != 409:
            raise RuntimeError(f"storage bucket create {response.status_code}: {response.text[:300]}")

    # ---------------------------------------------------------------- listing

    def _list_level(self, prefix: str) -> list[dict[str, Any]]:
        response = self._check(self.session.post(
            f"{self.base}/object/list/{self.bucket}",
            json={"prefix": prefix, "limit": 1000, "offset": 0,
                  "sortBy": {"column": "name", "order": "asc"}}, timeout=30),
            f"list {prefix!r}")
        return response.json()

    def list_images(self) -> list[dict[str, Any]]:
        """All image objects in the bucket (recursive), skipping failed/.
        Returns [{key, name, size, created_at}] sorted by created_at."""
        results: list[dict[str, Any]] = []

        def walk(prefix: str, depth: int) -> None:
            if depth > MAX_DEPTH:
                return
            for entry in self._list_level(prefix):
                name = entry.get("name", "")
                key = f"{prefix}{name}" if not prefix else f"{prefix.rstrip('/')}/{name}"
                if entry.get("id") is None:  # folder placeholder
                    if key.rstrip("/") + "/" != self.cfg.failed_prefix:
                        walk(key + "/", depth + 1)
                    continue
                if name.lower().endswith(IMAGE_EXTS):
                    metadata = entry.get("metadata") or {}
                    results.append({
                        "key": key, "name": name,
                        "size": int(metadata.get("size") or 0),
                        "created_at": entry.get("created_at") or "",
                    })

        walk("", 0)
        results.sort(key=lambda item: (item["created_at"], item["key"]))
        return results

    # ---------------------------------------------------------------- objects

    def exists(self, key: str) -> bool:
        response = self.session.get(
            f"{self.base}/object/info/{self.bucket}/{key}", timeout=30)
        return response.status_code < 400

    def download_bytes(self, key: str) -> bytes:
        response = self._check(self.session.get(
            f"{self.base}/object/{self.bucket}/{key}", timeout=120), f"download {key}")
        return response.content

    def upload_bytes(self, key: str, data: bytes, content_type: str) -> None:
        self._check(self.session.post(
            f"{self.base}/object/{self.bucket}/{key}", data=data,
            headers={"Content-Type": content_type, "x-upsert": "true"},
            timeout=300), f"upload {key}")

    def delete(self, *keys: str) -> None:
        existing = [key for key in keys if key and self.exists(key)]
        if existing:
            self._check(self.session.delete(
                f"{self.base}/object/{self.bucket}", json={"prefixes": existing},
                timeout=60), f"delete {existing}")

    def move_to_failed(self, key: str) -> str:
        """Move an object under failed/ (retriable); returns the new key."""
        destination = f"{self.cfg.failed_prefix}{key}"
        if self.exists(destination):
            stem, dot, ext = destination.rpartition(".")
            destination = f"{stem}-retry.{ext}" if dot else destination + "-retry"
        self._check(self.session.post(f"{self.base}/object/move", json={
            "bucketId": self.bucket, "sourceKey": key,
            "destinationKey": destination}, timeout=60), f"move {key} -> failed/")
        return destination

    def sidecar_key(self, key: str) -> str:
        stem, dot, _ = key.rpartition(".")
        return (stem if dot else key) + SIDECAR_EXT
