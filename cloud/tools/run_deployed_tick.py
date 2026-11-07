"""Call the deployed worker_tick once and stream its result (uses the .env Modal token).

    uv run --no-project --python 3.12 --with modal --with python-dotenv python cloud/tools/run_deployed_tick.py
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from dotenv import dotenv_values

values = dotenv_values(Path(__file__).resolve().parents[1] / ".env")
os.environ["MODAL_TOKEN_ID"] = values["MODAL_TOKEN_ID"] or ""
os.environ["MODAL_TOKEN_SECRET"] = values["MODAL_TOKEN_SECRET"] or ""

import modal  # noqa: E402

fn = modal.Function.from_name("stock-factory-cloud-worker", "worker_tick")
start = time.time()
try:
    fn.remote()
except Exception as exc:  # noqa: BLE001
    print(f"TICK FAILED after {time.time() - start:.0f}s: {exc}")
    sys.exit(1)
print(f"TICK OK in {time.time() - start:.0f}s")
