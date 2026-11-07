"""Stock Factory Modal renderer - Remotion and HyperFrames on one volume.

Run from the Stock_Factory root:

    uv run --no-project --with modal python factory.py queue          # writes pipeline/render_queue.json
    uvx modal run modal_render.py                                      # renders the queue
    uvx modal run modal_render.py::smoke                               # 2 s test of both engines, nothing saved
    cd remotion-video-creation; uv run --no-project --with modal python download_renders.py

Only pipeline/render_queue.json is sent. Every job is validated by render_contract.py
locally (schema + preflight) and again inside the container. Renders are written to
/tmp first and copied to the volume only after ffprobe passes, so a failed or retried
render never leaves a partial file behind.

Volume layout (matches remotion-video-creation/download_renders.py):
    remotion-renders : Account_<n>/<id>.mp4
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections import deque
from pathlib import Path
from typing import Any

import modal

import render_contract as rc

ROOT = Path(__file__).resolve().parent
REMOTION_DIR = ROOT / "remotion-video-creation"
HF_DIR = ROOT / "hyperframes-video-creation"
QUEUE_PATH = ROOT / "pipeline" / "render_queue.json"
VOLUME_NAME = "remotion-renders"

app = modal.App("stock-factory-renderer")
renders_volume = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True, version=2)

# Dependency layers are cached; source files are added last so TSX edits never re-run npm ci.
remotion_image = (
    modal.Image.from_registry("node:20-bookworm-slim", add_python="3.12")
    .apt_install(
        "ffmpeg", "ca-certificates", "fonts-liberation", "fonts-noto-core", "fonts-noto-color-emoji",
        "libasound2", "libatk-bridge2.0-0", "libatk1.0-0", "libcairo2", "libcups2", "libdbus-1-3",
        "libdrm2", "libgbm1", "libglib2.0-0", "libgtk-3-0", "libnspr4", "libnss3", "libpango-1.0-0",
        "libx11-6", "libx11-xcb1", "libxcb1", "libxcomposite1", "libxdamage1", "libxext6",
        "libxfixes3", "libxkbcommon0", "libxrandr2", "libxshmfence1",
    )
    .add_local_file(REMOTION_DIR / "package.json", "/app/package.json", copy=True)
    .add_local_file(REMOTION_DIR / "package-lock.json", "/app/package-lock.json", copy=True)
    .workdir("/app")
    .run_commands("npm ci --no-audit --no-fund", "npx remotion browser ensure")
    .add_local_dir(
        REMOTION_DIR, remote_path="/app",
        ignore=["node_modules", "**/node_modules", "renders", "out", "build", ".git", "**/__pycache__", "*.py"],
    )
    .add_local_python_source("render_contract")
)

# Same image `hyperframes render --docker` uses: pinned Chrome headless shell, FFmpeg and fonts.
hyperframes_image = (
    modal.Image.from_dockerfile(
        ROOT / "render" / "Dockerfile.hyperframes",
        build_args={"HYPERFRAMES_VERSION": rc.HYPERFRAMES_VERSION, "TARGETARCH": "amd64"},
        add_python="3.12",
    )
    .entrypoint([])
    .env({"HYPERFRAMES_NO_TELEMETRY": "1", "HYPERFRAMES_NO_UPDATE_CHECK": "1", "HYPERFRAMES_SKIP_SKILLS": "1"})
    .add_local_dir(
        HF_DIR, remote_path="/hf",
        ignore=["**/node_modules", "**/renders", "**/.hyperframes", "**/.thumbnails", "**/__pycache__"],
    )
    .add_local_python_source("render_contract")
)

FUNCTION_OPTIONS: dict[str, Any] = {
    "volumes": {"/renders": renders_volume},
    "timeout": 3600,
    "retries": modal.Retries(max_retries=1, initial_delay=10.0),
    "max_containers": 10,
}


# --------------------------------------------------------------------------- container helpers

def _run(command: list[str], cwd: str | Path) -> None:
    """Stream the command's output; on failure raise with the last lines so the cause is visible."""
    print("$ " + " ".join(command), flush=True)
    tail: deque[str] = deque(maxlen=60)
    process = subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, errors="replace")
    assert process.stdout is not None
    for line in process.stdout:
        print(line, end="", flush=True)
        tail.append(line.rstrip())
    if process.wait() != 0:
        raise RuntimeError(f"{command[0]} exited with {process.returncode}:\n" + "\n".join(tail))


def _start(job: dict[str, Any], smoke: bool) -> tuple[Path, Path]:
    problems = rc.validate_job(job)
    if problems:
        raise ValueError(f"{job.get('id')}: invalid job: " + "; ".join(problems))
    final = Path("/renders") / job["account"] / f"{job['id']}.mp4"
    if not smoke and final.exists():
        raise FileExistsError(f"Refusing to replace existing render {job['account']}/{final.name}")
    temporary = Path("/tmp/out") / f"{job['id']}.mp4"
    temporary.parent.mkdir(parents=True, exist_ok=True)
    temporary.unlink(missing_ok=True)
    return temporary, final


def _finish(job: dict[str, Any], temporary: Path, final: Path, smoke_seconds: float | None) -> str:
    info = rc.ffprobe(temporary)
    problems = rc.check_render(info, job, seconds=smoke_seconds)
    if problems:
        raise RuntimeError(f"{job['id']}: render rejected: " + "; ".join(problems))
    summary = f"{info['width']}x{info['height']} {info['codec_name']} {info['pix_fmt']} {info['duration']:.2f}s"
    if smoke_seconds is not None:
        return f"SMOKE OK {job['engine']} {job['id']}: {summary}"
    final.parent.mkdir(parents=True, exist_ok=True)
    if final.exists():
        raise FileExistsError(f"{final} appeared during the render; not replacing it")
    partial = final.with_name(final.name + ".part")
    shutil.copyfile(temporary, partial)
    os.replace(partial, final)
    renders_volume.commit()
    return f"{job['account']}/{final.name} ({summary})"


# --------------------------------------------------------------------------- render functions

@app.function(image=remotion_image, cpu=4.0, memory=8192, **FUNCTION_OPTIONS)
def render_remotion(job: dict[str, Any], smoke_seconds: float | None = None) -> str:
    temporary, final = _start(job, smoke_seconds is not None)
    props = Path("/tmp") / f"{job['id']}-props.json"
    props.write_text(json.dumps(job["props"]), encoding="utf-8")
    command = [
        "npx", "remotion", "render", "src/index.ts", job["composition_id"], str(temporary),
        "--props", str(props), "--codec", "h264", "--pixel-format", "yuv420p",
        "--image-format", "jpeg", "--jpeg-quality", "95", "--x264-preset", "veryfast",
        "--concurrency", "4", "--scale", str(job["scale"]), "--timeout", "120000",
    ]
    if smoke_seconds is not None:
        command += ["--frames", f"0-{int(smoke_seconds * job['fps']) - 1}"]
    _run(command, cwd="/app")
    return _finish(job, temporary, final, smoke_seconds)


@app.function(image=hyperframes_image, cpu=6.0, memory=12288, **FUNCTION_OPTIONS)
def render_hyperframes(job: dict[str, Any], smoke_seconds: float | None = None) -> str:
    temporary, final = _start(job, smoke_seconds is not None)
    source = Path("/hf") / job["project"]
    if not (source / "index.html").is_file():
        raise FileNotFoundError(f"project {job['project']} was not uploaded (hyperframes-video-creation/{job['project']})")
    work = Path("/tmp/work") / job["id"]
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(source, work)
    command = [
        "hf-render", str(work), "--output", str(temporary), "--format", "mp4", "--fps", str(job["fps"]),
        "--quality", "delivery", "--workers", "4", "--no-browser-gpu", "--no-best-effort", "--strict",
    ]
    if job["props"]:
        command += ["--variables", json.dumps(job["props"]), "--strict-variables"]
    if smoke_seconds is not None:
        command += ["--start", "0", "--end", str(smoke_seconds)]
    _run(command, cwd=work)
    return _finish(job, temporary, final, smoke_seconds)


RENDERERS = {"remotion": render_remotion, "hyperframes": render_hyperframes}


# --------------------------------------------------------------------------- local entrypoints

def _existing_outputs() -> set[str]:
    try:
        return {entry.path.lstrip("/") for entry in renders_volume.listdir("/", recursive=True)}
    except Exception:  # empty or brand-new volume
        return set()


@app.local_entrypoint()
def main(skip_preflight: bool = False) -> None:
    if not QUEUE_PATH.is_file():
        print(f"No render queue at {QUEUE_PATH}. Run: python factory.py queue")
        return
    jobs = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
    invalid = rc.validate_queue(jobs)
    if "*" in invalid:
        raise SystemExit("; ".join(invalid["*"]))
    if not skip_preflight:
        print("Preflight (local checks before any Modal compute) ...")
        for job_id, problems in rc.preflight([job for job in jobs if job["id"] not in invalid], ROOT).items():
            invalid.setdefault(job_id, []).extend(problems)
    existing = _existing_outputs()
    ready: list[dict[str, Any]] = []
    for job in jobs:
        if job["id"] in invalid:
            print(f"SKIP {job['id']}: " + "; ".join(invalid[job["id"]]))
        elif f"{job['account']}/{job['id']}.mp4" in existing:
            print(f"SKIP {job['id']}: {job['account']}/{job['id']}.mp4 is already on the volume (run download_renders.py)")
        else:
            ready.append(job)
    if not ready:
        print("Nothing to render.")
        raise SystemExit(1 if invalid else 0)

    print(f"Rendering {len(ready)} job(s) on Modal ...")
    calls = {engine: [job for job in ready if job["engine"] == engine] for engine in RENDERERS}
    results: list[tuple[dict[str, Any], Any]] = []
    for engine, engine_jobs in calls.items():
        if engine_jobs:
            results += list(zip(engine_jobs, RENDERERS[engine].map(engine_jobs, return_exceptions=True)))

    failures = 0
    print("\nResults:")
    for job, result in results:
        if isinstance(result, BaseException):
            failures += 1
            print(f"FAILED {job['id']} ({job['engine']}): {result}")
        else:
            print(f"OK     {result}")
    print("\nNext: cd remotion-video-creation; uv run --no-project --with modal python download_renders.py; "
          "cd ..; uv run --no-project python factory.py verify")
    if failures or invalid:
        raise SystemExit(1)


@app.local_entrypoint()
def smoke(remotion_composition: str = "", hyperframes_project: str = "", seconds: float = 2.0) -> None:
    """Build both images and render a short clip per engine to /tmp. Nothing is written to the volume."""
    calls = []
    compositions, error = rc.remotion_compositions(REMOTION_DIR)
    if error:
        raise SystemExit(f"remotion compositions failed: {error}")
    composition = remotion_composition or next(iter(compositions), "")
    if composition:
        width, height, fps, frames = compositions[composition]
        calls.append((render_remotion, rc.build_job(
            output_id=f"smoke-{composition}", account="Account_1", engine="remotion", composition_id=composition,
            project="", width=width, height=height, fps=fps, frames=frames)))
    project = hyperframes_project or next((p.name for p in sorted(HF_DIR.iterdir()) if (p / "index.html").is_file()), "")
    if project:
        dims = rc.hyperframes_dimensions(HF_DIR / project)
        if dims is None:
            raise SystemExit(f"{project}/index.html has no root data-width/height/duration")
        calls.append((render_hyperframes, rc.build_job(
            output_id=f"smoke-{project}", account="Account_1", engine="hyperframes", composition_id=project,
            project=project, width=dims[0], height=dims[1], fps=dims[2], frames=dims[3])))
    for function, job in calls:
        problems = rc.validate_job(job)
        if problems:
            raise SystemExit(f"{job['id']}: " + "; ".join(problems))
    handles = [(job, function.spawn(job, smoke_seconds=seconds)) for function, job in calls]
    failed = False
    for job, handle in handles:
        try:
            print(handle.get())
        except Exception as exc:  # noqa: BLE001 - report every engine
            failed = True
            print(f"SMOKE FAILED {job['engine']} {job['id']}: {exc}")
    if failed:
        raise SystemExit(1)
