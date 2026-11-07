"""Supabase (PostgREST) ledger with atomic compare-and-swap claims.

The worker talks straight to the REST API with the service_role key. Every
stage transition is a conditional PATCH (`?id=eq.X&status=eq.<expected>`) with
`Prefer: return=representation`: zero rows back means another worker won the
race. That makes any number of parallel workers (docker replicas + Modal
ticks) safe without advisory locks.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from .config import Config

ACTIVE_STATUSES = ("ingested", "planning", "spec_ready", "coding",
                   "gates_passed", "rendering", "rendered", "publishing")
IN_PROGRESS = {"planning": "ingested", "coding": "spec_ready",
               "rendering": "gates_passed", "publishing": "rendered"}
TERMINAL = ("done", "failed")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Ledger:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.url = f"{cfg.supabase_url}/rest/v1/{cfg.supabase_table}"
        self.session = requests.Session()
        self.session.headers.update({
            "apikey": cfg.supabase_key,
            "Authorization": f"Bearer {cfg.supabase_key}",
            "Content-Type": "application/json",
        })

    def _request(self, method: str, params: dict[str, str] | None = None,
                 body: Any = None, prefer: str = "") -> list[dict[str, Any]]:
        headers = {"Prefer": prefer} if prefer else {}
        response = None
        for attempt in range(4):  # all calls are idempotent (CAS PATCH, upsert-ignore POST)
            try:
                response = self.session.request(method, self.url, params=params,
                                                data=json.dumps(body) if body is not None else None,
                                                headers=headers, timeout=60)
            except requests.RequestException as exc:
                if attempt == 3:
                    raise RuntimeError(f"supabase {method} failed after retries: {exc}") from exc
                time.sleep(2 ** (attempt + 1))
                continue
            if response.status_code in (408, 429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(2 ** (attempt + 1))
                continue
            break
        assert response is not None
        if response.status_code >= 400:
            raise RuntimeError(f"supabase {method} {response.status_code}: {response.text[:500]}")
        if not response.text:
            return []
        data = response.json()
        return data if isinstance(data, list) else [data]

    # ------------------------------------------------------------- lifecycle

    def insert_job(self, row: dict[str, Any]) -> bool:
        """Insert a new job; returns False if storage_key already exists."""
        inserted = self._request(
            "POST", params={"on_conflict": "storage_key"}, body=row,
            prefer="resolution=ignore-duplicates,return=representation")
        return bool(inserted)

    def existing_storage_keys(self, keys: list[str]) -> set[str]:
        """Which of these staging keys already have a ledger row."""
        found: set[str] = set()
        for start in range(0, len(keys), 100):
            batch = keys[start:start + 100]
            quoted = ",".join('"' + key.replace('"', '\\"') + '"' for key in batch)
            rows = self._request("GET", params={
                "select": "storage_key", "storage_key": f"in.({quoted})"})
            found |= {row["storage_key"] for row in rows}
        return found

    def get(self, job_id: str) -> dict[str, Any] | None:
        rows = self._request("GET", params={"id": f"eq.{job_id}", "limit": "1"})
        return rows[0] if rows else None

    def update(self, job_id: str, **fields: Any) -> dict[str, Any] | None:
        rows = self._request("PATCH", params={"id": f"eq.{job_id}"}, body=fields,
                             prefer="return=representation")
        return rows[0] if rows else None

    def fail(self, job: dict[str, Any], error: str) -> None:
        self.update(job["id"], status="failed", last_error=error[:8000], worker=self.cfg.worker_id)

    def add_tokens(self, job: dict[str, Any], tokens: int) -> int:
        job["tokens_used"] = int(job.get("tokens_used") or 0) + tokens
        self.update(job["id"], tokens_used=job["tokens_used"])
        return job["tokens_used"]

    # ---------------------------------------------------------------- claims

    def _cas(self, job_id: str, expected_status: str, to_status: str) -> dict[str, Any] | None:
        rows = self._request(
            "PATCH",
            params={"id": f"eq.{job_id}", "status": f"eq.{expected_status}"},
            body={"status": to_status, "worker": self.cfg.worker_id, "claimed_at": _now()},
            prefer="return=representation")
        return rows[0] if rows else None

    def claim(self, from_status: str, to_status: str) -> dict[str, Any] | None:
        """Claim the oldest job in from_status, or a stale abandoned to_status claim."""
        candidates = self._request("GET", params={
            "status": f"eq.{from_status}", "order": "created_at.asc", "limit": "5"})
        for candidate in candidates:
            claimed = self._cas(candidate["id"], from_status, to_status)
            if claimed:
                return claimed
        stale_cutoff = (datetime.now(timezone.utc)
                        - timedelta(minutes=self.cfg.stale_minutes)).isoformat()
        stale = self._request("GET", params={
            "status": f"eq.{to_status}", "claimed_at": f"lt.{stale_cutoff}",
            "order": "claimed_at.asc", "limit": "5"})
        for candidate in stale:
            claimed = self._cas(candidate["id"], to_status, to_status)
            if claimed:
                return claimed
        return None

    def claim_all(self, from_status: str, to_status: str, limit: int = 50) -> list[dict[str, Any]]:
        claimed: list[dict[str, Any]] = []
        while len(claimed) < limit:
            job = self.claim(from_status, to_status)
            if job is None or any(job["id"] == seen["id"] for seen in claimed):
                break
            claimed.append(job)
        return claimed

    def counts(self) -> dict[str, int]:
        rows = self._request("GET", params={"select": "status"})
        result: dict[str, int] = {}
        for row in rows:
            result[row["status"]] = result.get(row["status"], 0) + 1
        return result

    def retryable_failed(self, max_retries: int, cooldown_minutes: int) -> list[dict[str, Any]]:
        if max_retries <= 0:
            return []
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=cooldown_minutes)).isoformat()
        return self._request("GET", params={
            "status": "eq.failed", "job_retries": f"lt.{max_retries}",
            "updated_at": f"lt.{cutoff}", "order": "updated_at.asc", "limit": "20"})

    def requeue(self, job_id: str, fields: dict[str, Any]) -> bool:
        """failed -> fields['status'], only if still failed (race-safe)."""
        rows = self._request("PATCH", params={"id": f"eq.{job_id}", "status": "eq.failed"},
                             body=fields, prefer="return=representation")
        return bool(rows)
