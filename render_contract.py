"""Render contract shared by factory.py (local), modal_render.py (local) and the Modal containers.

pipeline/render_queue.json is the only thing sent to Modal. Every job in it must pass
validate_job() (pure checks, also re-run inside the container) and preflight() (checks
that need the local checkout) before any Modal compute is spent. check_render() is the
post-render gate run on the encoded MP4 before it is published to the volume.

Standard library only: this module is shipped into the Modal images.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2
HYPERFRAMES_VERSION = "0.9.16"  # must match render/Dockerfile.hyperframes and each project's package.json pin
ENGINES = ("remotion", "hyperframes")
ADOBE_SIZES = {(3840, 2160), (2160, 3840), (2160, 2160), (1080, 1080)}
ALLOWED_FPS = {24, 25, 30, 50, 60}
MIN_SECONDS, MAX_SECONDS = 5, 60  # exclusive bounds
DURATION_TOLERANCE = 0.5  # seconds between expected and encoded length

JOB_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,119}$")
ACCOUNT = re.compile(r"^Account_[1-9]\d*$")
REMOTION_COMPOSITION = re.compile(r"^[A-Za-z0-9-]+$")  # Remotion rejects ids with "_" or spaces
PROJECT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
LOCAL_PATH = re.compile(r"""(?:file://|(?<![A-Za-z0-9])[A-Za-z]:[\\/](?![\\/]))""")
ASSET_REF = re.compile(r"""\b(?:src|href)\s*=\s*["']([^"'#?]+)""")
FIELDS = ("schema", "id", "account", "engine", "composition_id", "project", "width", "height",
          "fps", "frames", "target_width", "target_height", "scale", "props")


def adobe_stock_target(width: int, height: int) -> tuple[int, int, float]:
    """Adobe Stock size for a composition: 3840x2160, 2160x3840, or 2160/1080 squares."""
    if width == height:
        target = 2160 if width > 1080 else 1080
        return target, target, round(target / width, 4)
    if width > height:
        return 3840, 2160, round(3840 / width, 4)
    return 2160, 3840, round(3840 / height, 4)


def build_job(*, output_id: str, account: str, engine: str, composition_id: str, project: str,
              width: int, height: int, fps: int, frames: int, props: dict[str, Any] | None = None) -> dict[str, Any]:
    target_width, target_height, scale = adobe_stock_target(width, height)
    if engine == "hyperframes":
        scale = 1.0  # HyperFrames renders at the composition size; author it at the Adobe size
    return {
        "schema": SCHEMA_VERSION, "id": output_id, "account": account, "engine": engine,
        "composition_id": composition_id, "project": project, "width": width, "height": height,
        "fps": fps, "frames": frames, "target_width": target_width, "target_height": target_height,
        "scale": scale, "props": props or {},
    }


def expected_seconds(job: dict[str, Any]) -> float:
    return int(job["frames"]) / int(job["fps"])


def validate_job(job: dict[str, Any]) -> list[str]:
    """Pure schema/value checks. Returns a list of problems (empty = valid)."""
    problems: list[str] = []
    missing = [key for key in FIELDS if key not in job]
    if missing:
        return [f"missing fields: {', '.join(missing)}"]
    if job["schema"] != SCHEMA_VERSION:
        problems.append(f"schema {job['schema']} != {SCHEMA_VERSION}; rebuild the queue with factory.py queue")
    if not isinstance(job["id"], str) or not JOB_ID.fullmatch(job["id"]):
        problems.append(f"id {job['id']!r} must match {JOB_ID.pattern}")
    if not isinstance(job["account"], str) or not ACCOUNT.fullmatch(job["account"]):
        problems.append(f"account {job['account']!r} must be Account_<positive number>")
    if job["engine"] not in ENGINES:
        problems.append(f"engine {job['engine']!r} must be one of {ENGINES}")
    ints = {}
    for key in ("width", "height", "fps", "frames", "target_width", "target_height"):
        value = job[key]
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            problems.append(f"{key} must be a positive integer (got {value!r})")
        else:
            ints[key] = value
    if not isinstance(job["props"], dict):
        problems.append("props must be a JSON object")
    else:
        try:
            json.dumps(job["props"])
        except (TypeError, ValueError):
            problems.append("props must be JSON-serialisable")
    scale = job["scale"]
    if not isinstance(scale, (int, float)) or isinstance(scale, bool) or scale <= 0:
        problems.append(f"scale must be a positive number (got {scale!r})")
    if problems:
        return problems

    width, height, fps, frames = ints["width"], ints["height"], ints["fps"], ints["frames"]
    target = (ints["target_width"], ints["target_height"])
    if fps not in ALLOWED_FPS:
        problems.append(f"fps {fps} not in {sorted(ALLOWED_FPS)}")
    seconds = frames / fps
    if not MIN_SECONDS < seconds < MAX_SECONDS:
        problems.append(f"duration {seconds:.2f}s must be >{MIN_SECONDS}s and <{MAX_SECONDS}s")
    if target not in ADOBE_SIZES:
        problems.append(f"target {target[0]}x{target[1]} is not an Adobe Stock size {sorted(ADOBE_SIZES)}")
    expected_w, expected_h, expected_scale = adobe_stock_target(width, height)
    if target != (expected_w, expected_h):
        problems.append(f"target {target[0]}x{target[1]} should be {expected_w}x{expected_h} for a {width}x{height} composition")

    if job["engine"] == "remotion":
        if not isinstance(job["composition_id"], str) or not REMOTION_COMPOSITION.fullmatch(job["composition_id"]):
            problems.append(f"composition_id {job['composition_id']!r} must use only A-Z a-z 0-9 and '-'")
        if abs(float(scale) - expected_scale) > 1e-3:
            problems.append(f"scale {scale} should be {expected_scale}")
        for size, goal in ((width, target[0]), (height, target[1])):
            if abs(size * float(scale) - goal) > 0.5:
                problems.append(f"{width}x{height} at scale {scale} does not produce {target[0]}x{target[1]}")
                break
    elif job["engine"] == "hyperframes":
        if not isinstance(job["project"], str) or not PROJECT_NAME.fullmatch(job["project"]):
            problems.append(f"project {job['project']!r} must be a plain folder name")
        if float(scale) != 1.0:
            problems.append("hyperframes jobs render at scale 1")
        if (width, height) != target:
            problems.append(f"HyperFrames composition is {width}x{height}; author it at {target[0]}x{target[1]} "
                            "(npx hyperframes init --resolution landscape-4k|portrait-4k|square-4k)")
    return problems


def validate_queue(jobs: Any) -> dict[str, list[str]]:
    """Per-job problems, including duplicates. Key '*' holds queue-level problems."""
    if not isinstance(jobs, list):
        return {"*": ["render_queue.json must be a JSON list"]}
    result: dict[str, list[str]] = {}
    seen: set[tuple[str, str]] = set()
    for index, job in enumerate(jobs):
        key = str(job.get("id", f"#{index}")) if isinstance(job, dict) else f"#{index}"
        problems = validate_job(job) if isinstance(job, dict) else ["job must be a JSON object"]
        if isinstance(job, dict):
            pair = (str(job.get("account")), str(job.get("id")))
            if pair in seen:
                problems.append(f"duplicate output {pair[0]}/{pair[1]}.mp4 in the queue")
            seen.add(pair)
        if problems:
            result[key] = problems
    return result


def check_render(info: dict[str, Any] | None, job: dict[str, Any], seconds: float | None = None) -> list[str]:
    """Post-render gate on ffprobe output (stream: codec_name,width,height,pix_fmt; duration)."""
    if not info:
        return ["ffprobe found no video stream"]
    problems: list[str] = []
    if info.get("codec_name") != "h264":
        problems.append(f"codec {info.get('codec_name')} is not h264")
    if info.get("pix_fmt") not in ("yuv420p", "yuvj420p"):
        problems.append(f"pixel format {info.get('pix_fmt')} is not yuv420p")
    size = (int(info.get("width") or 0), int(info.get("height") or 0))
    if size != (job["target_width"], job["target_height"]):
        problems.append(f"encoded {size[0]}x{size[1]}, expected {job['target_width']}x{job['target_height']}")
    expected = expected_seconds(job) if seconds is None else seconds
    duration = float(info.get("duration") or 0)
    if abs(duration - expected) > DURATION_TOLERANCE:
        problems.append(f"duration {duration:.2f}s, expected {expected:.2f}s")
    return problems


def ffprobe(path: str | Path, binary: str = "ffprobe") -> dict[str, Any] | None:
    result = subprocess.run(
        [binary, "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=codec_name,width,height,pix_fmt,duration:format=duration", "-of", "json", str(path)],
        capture_output=True, text=True)
    if result.returncode != 0:
        return None
    data = json.loads(result.stdout or "{}")
    streams = data.get("streams") or []
    if not streams:
        return None
    stream = streams[0]
    stream["duration"] = float(stream.get("duration") or (data.get("format") or {}).get("duration") or 0)
    return stream


# --------------------------------------------------------------------------- local preflight

def hyperframes_dimensions(project_dir: Path) -> tuple[int, int, int, int] | None:
    """(width, height, fps, frames) from the root composition in index.html."""
    index = project_dir / "index.html"
    if not index.is_file():
        return None
    html = index.read_text(encoding="utf-8", errors="replace")
    root = re.search(r'<div[^>]*\bid="root"[^>]*>', html, re.DOTALL)
    if not root:
        return None
    attrs = dict(re.findall(r'data-(width|height|duration|fps)="([\d.]+)"', root.group(0)))
    if not {"width", "height", "duration"} <= attrs.keys():
        return None
    fps = int(float(attrs.get("fps", 30)))
    return int(attrs["width"]), int(attrs["height"]), fps, round(float(attrs["duration"]) * fps)


def remotion_compositions(project_dir: Path) -> tuple[dict[str, tuple[int, int, int, int]], str]:
    """{id: (width, height, fps, frames)} from `remotion compositions`, plus error text."""
    npx = shutil.which("npx")
    if not npx:
        return {}, "npx not found on PATH"
    result = subprocess.run([npx, "remotion", "compositions", "src/index.ts"], cwd=project_dir,
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        return {}, (result.stdout + result.stderr)[-1500:]
    output = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", result.stdout)
    pattern = re.compile(r"^([A-Za-z0-9_-]+)\s+(\d+)\s+(\d+)x(\d+)\s+(\d+)", re.MULTILINE)
    return {m[1]: (int(m[3]), int(m[4]), int(m[2]), int(m[5])) for m in pattern.finditer(output)}, ""


def _local_path_hits(folder: Path, suffixes: tuple[str, ...]) -> list[str]:
    hits = []
    for path in folder.rglob("*"):
        if path.suffix in suffixes and path.is_file() and not {"node_modules", ".hyperframes", "renders"} & set(path.parts):
            text = path.read_text(encoding="utf-8", errors="replace")
            if LOCAL_PATH.search(text):
                hits.append(str(path.relative_to(folder)))
    return hits


def preflight(jobs: list[dict[str, Any]], root: Path) -> dict[str, list[str]]:
    """Checks that need the local checkout. Returns {job id: problems}."""
    result: dict[str, list[str]] = {}
    remotion_dir = root / "remotion-video-creation"
    hf_dir = root / "hyperframes-video-creation"

    remotion_jobs = [job for job in jobs if job.get("engine") == "remotion"]
    if remotion_jobs:
        shared: list[str] = []
        if not (remotion_dir / "package-lock.json").is_file():
            shared.append("remotion-video-creation/package-lock.json is missing (Modal runs npm ci)")
        hits = _local_path_hits(remotion_dir / "src", (".ts", ".tsx", ".css"))
        if hits:
            shared.append(f"machine-local paths (C:\\, file://) in {', '.join(hits[:5])}; use staticFile()/public/")
        compositions, error = remotion_compositions(remotion_dir)
        if error:
            shared.append(f"`remotion compositions` failed: {error.strip()[-400:]}")
        for job in remotion_jobs:
            problems = list(shared)
            found = compositions.get(job["composition_id"])
            if not error and found is None:
                problems.append(f"composition {job['composition_id']} is not registered in Root.tsx")
            elif found and found != (job["width"], job["height"], job["fps"], job["frames"]):
                problems.append(f"Root.tsx now says {found[0]}x{found[1]} {found[2]}fps {found[3]} frames; "
                                "re-run factory.py check then factory.py queue")
            if problems:
                result[job["id"]] = problems

    for job in jobs:
        if job.get("engine") != "hyperframes":
            continue
        problems: list[str] = []
        project = hf_dir / str(job.get("project", ""))
        if not (project / "index.html").is_file():
            result[job["id"]] = [f"hyperframes-video-creation/{job.get('project')}/index.html not found"]
            continue
        dims = hyperframes_dimensions(project)
        if dims != (job["width"], job["height"], job["fps"], job["frames"]):
            problems.append(f"index.html root is now {dims}; re-run factory.py check then factory.py queue")
        package = project / "package.json"
        pin = re.search(r"hyperframes@([\d.]+)", package.read_text(encoding="utf-8")) if package.is_file() else None
        if not pin or pin[1] != HYPERFRAMES_VERSION:
            problems.append(f"project pins hyperframes@{pin[1] if pin else '?'}, Modal image is {HYPERFRAMES_VERSION}")
        hits = _local_path_hits(project, (".html", ".css", ".js", ".json"))
        hits = [hit for hit in hits if hit not in {"package.json", "meta.json", "hyperframes.json"}]
        if hits:
            problems.append(f"machine-local paths (C:\\, file://) in {', '.join(hits[:5])}; use assets/...")
        for page in [project / "index.html", *(project / "compositions").glob("**/*.html")]:
            text = page.read_text(encoding="utf-8", errors="replace")
            for ref in ASSET_REF.findall(text):
                if ref.startswith(("http://", "https://", "data:", "#", "mailto:")) or "{" in ref:
                    continue
                if ref.startswith("/"):
                    problems.append(f"{page.name}: asset path {ref!r} must not start with '/' (use assets/...)")
                elif not (project / ref).exists():
                    problems.append(f"{page.name}: asset {ref!r} is missing")
        size = sum(path.stat().st_size for path in project.rglob("*")
                   if path.is_file() and not {"node_modules", ".hyperframes", "renders"} & set(path.parts))
        if size > 1_500_000_000:
            problems.append(f"project is {size / 1e9:.1f} GB; trim assets before uploading to Modal")
        npx = shutil.which("npx")
        if npx:
            lint = subprocess.run([npx, "hyperframes", "lint", "--json"], cwd=project, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace")
            try:
                report = json.loads(lint.stdout[lint.stdout.index("{"):])
                errors = [f"lint {item.get('code')}" for item in report.get("findings", [])
                          if item.get("severity") == "error"]
                problems += errors
            except ValueError:
                problems.append("hyperframes lint produced no report")
        if problems:
            result[job["id"]] = problems
    return result
