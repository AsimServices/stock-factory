"""One-click bulk uploader: every image in inbox/ goes to the private Supabase
Storage staging bucket, then moves to inbox/uploaded/. The cloud worker picks
them up from there; finished videos appear in Google Drive under
Videos/<date>/. Run it with upload.bat (Windows) or:

    uv run --no-project --python 3.12 --with requests --with python-dotenv python upload.py

Reads SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY (and optional STAGING_BUCKET)
from cloud/.env. Optional:

    upload.py --account Account_2     # job account override
    upload.py --inbox D:\\some\\folder

A .txt file with the same base name as an image is uploaded next to it as a
per-image prompt override. Every run gets a timestamp prefix inside the
bucket, so re-uploading the same picture later creates a fresh job.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

import requests

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
CONTENT_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                 ".webp": "image/webp", ".txt": "text/plain"}
ACCOUNT = re.compile(r"^Account_[1-9]\d*$")
HERE = Path(__file__).resolve().parent


def load_env() -> dict[str, str]:
    try:
        from dotenv import dotenv_values
    except ImportError:
        print("ERROR: python-dotenv is required (use upload.bat or the uv command in the header)")
        sys.exit(1)
    for candidate in (HERE.parent / ".env", HERE / ".env"):
        if candidate.is_file():
            values = {key: (value or "").strip() for key, value in dotenv_values(candidate).items()}
            missing = [key for key in ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY")
                       if not values.get(key) or values[key].startswith("your_")]
            if missing:
                print(f"ERROR: {candidate} is missing values for: {', '.join(missing)}")
                sys.exit(1)
            return values
    print(f"ERROR: no .env found at {HERE.parent / '.env'} (copy cloud/.env.example and fill it in)")
    sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload inbox/ images to the staging bucket")
    parser.add_argument("--account", default="", help="Account_<n> override (optional)")
    parser.add_argument("--inbox", default=str(HERE / "inbox"), help="folder to upload from")
    args = parser.parse_args()
    if args.account and not ACCOUNT.fullmatch(args.account):
        print(f"ERROR: --account must look like Account_1, got '{args.account}'")
        sys.exit(1)

    env = load_env()
    base = env["SUPABASE_URL"].rstrip("/") + "/storage/v1"
    bucket = env.get("STAGING_BUCKET") or "incoming"
    session = requests.Session()
    session.headers.update({"apikey": env["SUPABASE_SERVICE_ROLE_KEY"],
                            "Authorization": f"Bearer {env['SUPABASE_SERVICE_ROLE_KEY']}"})

    # Idempotently make sure the private bucket exists.
    response = session.post(f"{base}/bucket",
                            json={"id": bucket, "name": bucket, "public": False}, timeout=30)
    if response.status_code >= 400 and response.status_code != 409 \
            and "already exists" not in response.text.lower():
        print(f"ERROR: could not create/check bucket '{bucket}': {response.text[:300]}")
        sys.exit(1)

    inbox = Path(args.inbox)
    inbox.mkdir(parents=True, exist_ok=True)
    uploaded_dir = inbox / "uploaded"
    uploaded_dir.mkdir(exist_ok=True)

    images = sorted(path for path in inbox.iterdir()
                    if path.is_file() and path.suffix.lower() in IMAGE_EXTS)
    if not images:
        print(f"Nothing to upload: put .png/.jpg/.jpeg/.webp files in {inbox}")
        return

    batch = datetime.now().strftime("%Y%m%d-%H%M%S")
    prefix = f"{args.account}/{batch}" if args.account else batch
    ok, failed = 0, 0
    for image in images:
        group = [image]
        sidecar = image.with_suffix(".txt")
        if sidecar.is_file():
            group.append(sidecar)
        try:
            for path in group:
                key = f"{prefix}/{path.name}"
                response = session.post(
                    f"{base}/object/{bucket}/{key}", data=path.read_bytes(),
                    headers={"Content-Type": CONTENT_TYPES[path.suffix.lower()],
                             "x-upsert": "true"},
                    timeout=300)
                if response.status_code >= 400:
                    raise RuntimeError(f"{response.status_code}: {response.text[:200]}")
                info = session.get(f"{base}/object/info/{bucket}/{key}", timeout=30)
                size = (info.json() or {}).get("size") if info.status_code < 400 else None
                if size is not None and int(size) != path.stat().st_size:
                    raise RuntimeError(f"size mismatch after upload of {key}")
                print(f"  [OK] {path.name} -> {bucket}/{key} ({path.stat().st_size / 1024:.1f} KB)")
        except Exception as exc:  # noqa: BLE001 - keep going with the rest
            failed += 1
            print(f"  [FAIL] {image.name}: {exc}")
            continue
        for path in group:  # move only after every piece is verified
            target = uploaded_dir / path.name
            if target.exists():
                stem, suffix = target.stem, target.suffix
                counter = 2
                while (uploaded_dir / f"{stem}-{counter}{suffix}").exists():
                    counter += 1
                target = uploaded_dir / f"{stem}-{counter}{suffix}"
            path.replace(target)
        ok += 1

    print(f"\nUploaded {ok} image(s), {failed} failure(s). The cloud worker will pick "
          f"them up within a minute or two; videos land in Drive under Videos/<date>/.")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
