"""Google Drive output with plain REST + an OAuth refresh token (no extra
dependencies). Service accounts have no storage quota on personal Gmail, so
the worker acts as the user via GOOGLE_OAUTH_CLIENT_ID / _SECRET /
GOOGLE_REFRESH_TOKEN (produced once by cloud/tools/drive_auth.py).

Drive holds ONLY finished videos, organized date-wise:

    <root>/Videos/<YYYY-MM-DD>/<job_id>.mp4

The date folder is created on the first video of that day (find-or-create,
race-safe across parallel workers). Uploads are resumable (4K MP4s are large)
and size-verified before the caller may treat them as published.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

import requests

from .config import Config

log = logging.getLogger("worker.drive")

TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/drive/v3"
UPLOAD_API = "https://www.googleapis.com/upload/drive/v3"
FOLDER_MIME = "application/vnd.google-apps.folder"
CHUNK = 16 * 1024 * 1024  # multiple of 256 KiB, required by resumable uploads


class Drive:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.session = requests.Session()
        self._access_token = ""
        self._token_expiry = 0.0
        self._root_id = ""

    # ----------------------------------------------------------------- auth

    def _token(self) -> str:
        if self._access_token and time.time() < self._token_expiry - 60:
            return self._access_token
        response = self.session.post(TOKEN_URL, data={
            "client_id": self.cfg.google_client_id,
            "client_secret": self.cfg.google_client_secret,
            "refresh_token": self.cfg.google_refresh_token,
            "grant_type": "refresh_token",
        }, timeout=30)
        if response.status_code != 200:
            raise RuntimeError(f"Drive token refresh failed ({response.status_code}): "
                               f"{response.text[:300]}")
        payload = response.json()
        self._access_token = payload["access_token"]
        self._token_expiry = time.time() + int(payload.get("expires_in", 3600))
        return self._access_token

    def _request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        kwargs.setdefault("timeout", 120)
        for attempt in range(4):
            headers = dict(kwargs.pop("headers", {}) or {})
            headers["Authorization"] = f"Bearer {self._token()}"
            response = self.session.request(method, url, headers=headers, **kwargs)
            if response.status_code == 401:
                self._access_token = ""  # force refresh and retry
                continue
            if response.status_code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(2 ** attempt)
                continue
            if response.status_code >= 400:
                raise RuntimeError(f"Drive {method} {response.status_code}: {response.text[:400]}")
            return response
        raise RuntimeError(f"Drive {method} {url}: retries exhausted")

    # -------------------------------------------------------------- folders

    def root_folder_id(self) -> str:
        if self._root_id:
            return self._root_id
        if self.cfg.drive_root_folder_id:
            self._root_id = self.cfg.drive_root_folder_id
        else:
            self._root_id = self.ensure_folder("root", self.cfg.drive_root_folder_name)
        return self._root_id

    def _find_folders(self, parent_id: str, name: str) -> list[str]:
        """Matching folder ids, oldest first (stable canonical pick)."""
        safe = name.replace("\\", "\\\\").replace("'", "\\'")
        query = (f"name = '{safe}' and '{parent_id}' in parents "
                 f"and mimeType = '{FOLDER_MIME}' and trashed = false")
        response = self._request("GET", f"{API}/files", params={
            "q": query, "fields": "files(id,createdTime)", "pageSize": 10})
        files = response.json().get("files", [])
        files.sort(key=lambda item: (item.get("createdTime", ""), item["id"]))
        return [item["id"] for item in files]

    def ensure_folder(self, parent_id: str, name: str) -> str:
        """Find-or-create, race-safe: if a parallel worker created the same
        folder, everyone converges on the oldest one and extra empty duplicates
        made here are trashed."""
        found = self._find_folders(parent_id, name)
        if found:
            return found[0]
        created = self._request("POST", f"{API}/files", json={
            "name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]}).json()["id"]
        winners = self._find_folders(parent_id, name)
        canonical = winners[0] if winners else created
        if canonical != created:
            self._request("PATCH", f"{API}/files/{created}", json={"trashed": True})
        else:
            log.info("created Drive folder %s (%s)", name, canonical)
        return canonical

    def videos_day_folder(self, day: str) -> str:
        """<root>/Videos/<YYYY-MM-DD>/, created on the first video of that day."""
        videos = self.ensure_folder(self.root_folder_id(), self.cfg.drive_videos_name)
        return self.ensure_folder(videos, day)

    # ---------------------------------------------------------------- files

    def file_meta(self, file_id: str, fields: str = "id,name,size") -> dict[str, Any]:
        return self._request("GET", f"{API}/files/{file_id}",
                             params={"fields": fields}).json()

    def upload_file(self, parent_id: str, name: str, path: Path,
                    content_type: str = "video/mp4") -> dict[str, Any]:
        """Resumable upload; returns {id, size, webViewLink} after size verification."""
        total = path.stat().st_size
        start_response = self._request(
            "POST", f"{UPLOAD_API}/files",
            params={"uploadType": "resumable"},
            headers={"X-Upload-Content-Type": content_type,
                     "X-Upload-Content-Length": str(total),
                     "Content-Type": "application/json; charset=UTF-8"},
            data=json.dumps({"name": name, "parents": [parent_id]}))
        session_url = start_response.headers.get("Location")
        if not session_url:
            raise RuntimeError("Drive resumable upload: no session URL returned")

        result: dict[str, Any] | None = None
        with path.open("rb") as handle:
            offset = 0
            while offset < total:
                chunk = handle.read(CHUNK)
                end = offset + len(chunk) - 1
                for attempt in range(4):
                    response = self.session.put(
                        session_url, data=chunk,
                        headers={"Content-Range": f"bytes {offset}-{end}/{total}"},
                        timeout=600)
                    if response.status_code in (200, 201):
                        result = response.json()
                        break
                    if response.status_code == 308:
                        break
                    if attempt == 3:
                        raise RuntimeError(f"Drive chunk upload failed "
                                           f"({response.status_code}): {response.text[:300]}")
                    time.sleep(2 ** attempt)
                offset = end + 1
        if result is None:
            raise RuntimeError("Drive resumable upload ended without a file resource")
        meta = self.file_meta(result["id"], fields="id,size,webViewLink")
        if int(meta.get("size") or 0) != total:
            raise RuntimeError(f"Drive upload of {name} is {meta.get('size')} bytes, "
                               f"expected {total}")
        return meta
