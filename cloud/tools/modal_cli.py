"""Run a `modal ...` CLI command with MODAL_TOKEN_ID/SECRET taken from cloud/.env
(the local ~/.modal.toml token may be stale). Never prints secret values.

    uv run --no-project --python 3.12 --with modal --with python-dotenv python cloud/tools/modal_cli.py app list
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


def main() -> None:
    values = dotenv_values(ENV_FILE)
    env = dict(os.environ)
    for key in ("MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET"):
        if not values.get(key):
            sys.exit(f"{key} missing from {ENV_FILE}")
        env[key] = values[key]
    env.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(subprocess.call([sys.executable, "-m", "modal", *sys.argv[1:]], env=env))


if __name__ == "__main__":
    main()
