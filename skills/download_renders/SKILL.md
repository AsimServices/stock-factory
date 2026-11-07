---
name: download_renders
description: >
  Downloads account-scoped MP4 files from the Modal 'remotion-renders' volume
  into remotion-video-creation/renders/Account_<number>/, verifies byte
  integrity, and deletes only verified remote files.
  Triggers when the user asks to "download renders", "fetch videos from modal",
  "sync renders", or "clean modal volume".
---

# Download Modal Renders

## Canonical Path Contract

Every render must use this exact remote layout:

```text
Account_<positive number>/<ComponentName>.mp4
```

The downloader mirrors that path locally:

```text
remotion-video-creation/renders/Account_<positive number>/<ComponentName>.mp4
```

Examples:

- `Account_1/CloudServerOutlineReveal.mp4` → `remotion-video-creation/renders/Account_1/CloudServerOutlineReveal.mp4`
- `Account_2/EcoFactoryOutlineReveal.mp4` → `remotion-video-creation/renders/Account_2/EcoFactoryOutlineReveal.mp4`

Do not download renders into `Scale_Gates/<Account>/renders/`, the root of `renders/`, or a caller-selected output directory.

## Execution

Run from `remotion-video-creation` (Modal SDK via uv; `python` alone is a Windows Store shim):

```bash
uv run --no-project --with modal python download_renders.py
```

The only optional argument is:

```bash
uv run --no-project --with modal python download_renders.py --dry-run
```

`--dry-run` lists remote MP4s and their canonical destinations without downloading or deleting them. There is intentionally no `--output-dir` option. Both engines (Remotion and HyperFrames) write the same layout, and `modal_render.py` only publishes MP4s that already passed ffprobe. After downloading, run `uv run --no-project --python 3.12 python factory.py verify` from `Stock_Factory`.

## Strict Behavior

1. Process every `.mp4` found in the Modal volume.
2. Reject any MP4 whose remote path does not match `Account_<positive number>/<filename>.mp4`.
3. Download each valid file to `<filename>.mp4.tmp` in its canonical account folder.
4. Verify the temporary file size matches the remote file size byte-for-byte.
5. Atomically replace the final local MP4 only after verification succeeds.
6. Delete the remote MP4 only after its local copy is verified.
7. Track successful remote deletions separately from verified downloads.
8. Exit with a nonzero status if any path is invalid, download fails, verification fails, or remote deletion fails.

The summary must report actual deletion successes. It must never use the verified-download count as the deleted-file count.
