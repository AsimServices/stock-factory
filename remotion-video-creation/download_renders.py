"""
download_renders.py

Downloads all rendered MP4s from the Modal 'remotion-renders' volume to the
canonical local account folders under:

    remotion-video-creation/renders/Account_<number>/

Required remote and local layout:
  Account_1/Video.mp4 -> remotion-video-creation/renders/Account_1/Video.mp4
  Account_2/Video.mp4 -> remotion-video-creation/renders/Account_2/Video.mp4

Safety guarantees:
  1. Downloads to a .tmp file first.
  2. Verifies local file size matches remote size exactly.
  3. Atomically replaces the final local file only after verification.
  4. Deletes a remote file only after its local copy is verified.
  5. Reports verified downloads and successful deletions separately.

Usage:
    python download_renders.py

Optional flags:
    --dry-run     List files without downloading or deleting
"""

import argparse
import re
import sys
from pathlib import Path, PurePosixPath

import modal

VOLUME_NAME = "remotion-renders"
ACCOUNT_PATTERN = re.compile(r"^Account_[1-9]\d*$")


def parse_remote_render_path(remote_path: str) -> tuple[str, str]:
    """
    Validate and split the required Modal path:
      Account_<positive number>/<filename>.mp4
    """
    normalized_path = remote_path.replace("\\", "/").lstrip("/")
    parts = PurePosixPath(normalized_path).parts

    if len(parts) != 2:
        raise ValueError(
            "remote render path must be "
            "'Account_<number>/<ComponentName>.mp4'"
        )

    account, filename = parts
    if ACCOUNT_PATTERN.fullmatch(account) is None:
        raise ValueError(
            f"invalid account '{account}'; expected Account_<positive number>"
        )
    if not filename.lower().endswith(".mp4") or filename in {".mp4", "..mp4"}:
        raise ValueError(f"invalid MP4 filename '{filename}'")

    return account, filename


def get_target_output_dir(remote_path: str, renders_root: Path) -> Path:
    account, _ = parse_remote_render_path(remote_path)
    return renders_root / account


def download_and_verify(
    vol: modal.Volume,
    remote_path: str,
    remote_size: int,
    output_dir: Path,
) -> Path | None:
    """
    Download one file to a temporary path, verify its size, and atomically
    replace the final local MP4.
    """
    _, filename = parse_remote_render_path(remote_path)
    output_dir.mkdir(parents=True, exist_ok=True)

    final_path = output_dir / filename
    temp_path = final_path.with_name(f"{final_path.name}.tmp")

    try:
        with temp_path.open("wb") as file:
            for chunk in vol.read_file(remote_path):
                file.write(chunk)
    except Exception as exc:
        print(f"    [FAIL] Download error: {exc}")
        temp_path.unlink(missing_ok=True)
        return None

    local_size = temp_path.stat().st_size
    if local_size != remote_size:
        print(
            f"    [FAIL] Size mismatch! "
            f"remote={remote_size} bytes, local={local_size} bytes"
        )
        temp_path.unlink(missing_ok=True)
        return None

    try:
        temp_path.replace(final_path)
    except Exception as exc:
        print(f"    [FAIL] Could not install verified file: {exc}")
        temp_path.unlink(missing_ok=True)
        return None

    return final_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Download and clean Modal renders")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List files without downloading or deleting",
    )
    args = parser.parse_args()
    dry_run: bool = args.dry_run

    script_dir = Path(__file__).resolve().parent
    renders_root = script_dir / "renders"

    try:
        volume = modal.Volume.from_name(VOLUME_NAME, version=2)
    except Exception as exc:
        print(f"[ERROR] Could not connect to volume '{VOLUME_NAME}': {exc}")
        sys.exit(1)

    try:
        entries = list(volume.listdir("/", recursive=True))
    except Exception as exc:
        print(f"[ERROR] Could not list volume contents: {exc}")
        sys.exit(1)

    if not entries:
        print(f"Volume '{VOLUME_NAME}' is empty — nothing to download.")
        return

    mp4_files = [entry for entry in entries if entry.path.lower().endswith(".mp4")]

    if not mp4_files:
        print(f"No .mp4 files found in volume '{VOLUME_NAME}'.")
        return

    valid_files = []
    invalid_paths: list[str] = []

    print(f"Found {len(mp4_files)} video(s) in '{VOLUME_NAME}':")
    for entry in mp4_files:
        try:
            target_dir = get_target_output_dir(entry.path, renders_root)
        except ValueError as exc:
            print(f"  [INVALID] {entry.path}: {exc}")
            invalid_paths.append(entry.path)
            continue

        valid_files.append(entry)
        print(
            f"  {entry.path}  ({entry.size / 1024:.1f} KB) "
            f"→ {target_dir.relative_to(script_dir)}/"
        )

    if dry_run:
        print("\n[DRY RUN] No files downloaded or deleted.")
        if invalid_paths:
            sys.exit(1)
        return

    verified: dict[str, Path] = {}
    download_failed: list[str] = []

    print()
    for entry in valid_files:
        remote_path: str = entry.path
        remote_size: int = entry.size
        output_dir = get_target_output_dir(remote_path, renders_root)

        print(
            f"Downloading  {remote_path}  ({remote_size / 1024:.1f} KB) ...",
            flush=True,
        )

        local_path = download_and_verify(
            volume,
            remote_path,
            remote_size,
            output_dir,
        )

        if local_path is not None:
            print(f"    [OK] Verified → {local_path}")
            verified[remote_path] = local_path
        else:
            print(f"    Kept on Modal because download failed: {remote_path}")
            download_failed.append(remote_path)

    deleted: list[str] = []
    delete_failed: list[str] = []

    if verified:
        print(f"\nDeleting {len(verified)} verified file(s) from Modal volume...")
        for remote_path, local_path in verified.items():
            try:
                volume.remove_file(remote_path)
                deleted.append(remote_path)
                print(f"  Deleted from volume: {remote_path}")
            except Exception as exc:
                delete_failed.append(remote_path)
                print(
                    f"  [WARNING] Could not delete '{remote_path}' from volume.\n"
                    f"  Local copy is intact at: {local_path}\n"
                    f"  Error: {exc}"
                )

    print("\n" + "=" * 54)
    print(f"  Downloaded & verified : {len(verified)} file(s)")
    print(f"  Deleted from Modal    : {len(deleted)} file(s)")
    print(f"  Invalid remote paths  : {len(invalid_paths)} file(s)")
    print(f"  Download failures     : {len(download_failed)} file(s)")
    print(f"  Delete failures       : {len(delete_failed)} file(s)")

    for label, paths in (
        ("Invalid path", invalid_paths),
        ("Download failed", download_failed),
        ("Delete failed", delete_failed),
    ):
        for path in paths:
            print(f"    - {label}: {path}")

    print("=" * 54)

    if invalid_paths or download_failed or delete_failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
