#!/usr/bin/env python3
"""Stock Factory orchestrator.

One ledger (pipeline/jobs.csv) drives every production lane through a single
stage machine. Agents do the creative work; this CLI keeps state, enforces the
gates and prepares render/verify/metadata/cleanup steps. Rendering happens only
on Modal (modal_render.py); render_contract.py defines what Modal accepts.
Standard library only.

    queued -> planned -> built -> reviewed -> render_queued -> rendered_verified
           -> metadata_done -> cleaned          (side states: rendered_needs_rerender, blocked)
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render_contract as rc  # noqa: E402

ROOT = Path(__file__).resolve().parent
PIPELINE = ROOT / "pipeline"
LEDGER = PIPELINE / "jobs.csv"
QUEUE = PIPELINE / "render_queue.json"
SPECS = PIPELINE / "specs"
PROJECT = ROOT / "remotion-video-creation"
HF_ROOT = ROOT / "hyperframes-video-creation"
RENDERS = PROJECT / "renders"
COMPONENTS = ROOT / "components"
STATUS_CSV = COMPONENTS / "component-status.csv"
METADATA = ROOT / "metadata"

FIELDS = [
    "job_id", "lane", "account", "input", "component_name", "composition_id",
    "status", "width", "height", "fps", "frames", "output_id", "source_path",
    "notes", "updated_at",
]
ACCOUNT = re.compile(r"^Account_[1-9]\d*$")
SAFE_ID = re.compile(r"[^A-Za-z0-9_-]+")

# status -> statuses reachable with plain `set` (no --force)
TRANSITIONS = {
    "queued": {"planned", "blocked"},
    "planned": {"built", "blocked", "queued"},
    "built": {"reviewed", "blocked", "planned"},
    "reviewed": {"render_queued", "blocked", "built"},
    "render_queued": {"rendered_verified", "rendered_needs_rerender", "reviewed", "blocked"},
    "rendered_needs_rerender": {"render_queued", "reviewed", "built", "blocked"},
    "rendered_verified": {"metadata_done", "cleaned", "rendered_needs_rerender"},
    "metadata_done": {"cleaned"},
    "cleaned": set(),
    "blocked": {"queued", "planned", "built", "reviewed"},
}
ROLE_FOR_STATUS = {
    "queued": "agents/planner-agent.md",
    "planned": "agents/developer-agent.md",
    "built": "reviewer: run `factory.py check`",
    "reviewed": "orchestrator: run `factory.py queue`",
    "render_queued": "orchestrator: Modal render, then `factory.py verify`",
    "rendered_verified": "agents/metadata-agent.md",
    "metadata_done": "skills/cleanup_rendered_components/SKILL.md",
}
PAYLOAD_STATUS_MAP = {
    "prepared": "built",
    "registered": "reviewed",
    "render_failed": "reviewed",
    "rendered_needs_rerender": "rendered_needs_rerender",
    "rendered_verified": "rendered_verified",
    "invalid_payload": "blocked",
}
LEGACY_JOB_STATUS = {"": "queued", "render ready": "built", "done": "cleaned"}
# Adobe Stock: squares at 2160/1080, horizontal UHD, vertical UHD. 3840x3840 is rejected.
CATEGORIES = {"5", "8", "16", "19"}
# Keep in sync with the copy in cloud/worker/gates.py (cloud lane gates).
FORBIDDEN = [
    (re.compile(r"<text\b|<tspan\b|<foreignObject\b"), "SVG/HTML text element"),
    (re.compile(r"lucide|react-icons|@fortawesome|@mui/icons", re.I), "icon library"),
    (re.compile(r"@keyframes|\btransition\s*:|\banimate-[a-z]", re.I), "CSS animation"),
]


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def die(message: str) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def load() -> list[dict[str, str]]:
    if not LEDGER.is_file():
        return []
    with LEDGER.open(newline="", encoding="utf-8-sig") as handle:
        return [{key: row.get(key, "") or "" for key in FIELDS} for row in csv.DictReader(handle)]


def save(rows: list[dict[str, str]]) -> None:
    PIPELINE.mkdir(exist_ok=True)
    temporary = LEDGER.with_suffix(".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(LEDGER)


def find(rows: list[dict[str, str]], job_id: str) -> dict[str, str]:
    for row in rows:
        if row["job_id"] == job_id:
            return row
    die(f"unknown job '{job_id}'")
    raise AssertionError


def touch(row: dict[str, str], **changes: str) -> None:
    row.update({key: str(value) for key, value in changes.items()})
    row["updated_at"] = now()


def check_account(account: str) -> str:
    if not ACCOUNT.fullmatch(account):
        die(f"account must look like Account_1, got '{account}'")
    return account


def next_job_id(rows: list[dict[str, str]], prefix: str) -> str:
    numbers = [
        int(row["job_id"].rsplit("-", 1)[1])
        for row in rows
        if row["job_id"].startswith(prefix + "-") and row["job_id"].rsplit("-", 1)[1].isdigit()
    ]
    return f"{prefix}-{max(numbers, default=0) + 1:03d}"


def new_row(**values: str) -> dict[str, str]:
    row = {key: "" for key in FIELDS}
    row.update(values)
    row["updated_at"] = now()
    return row


def npx() -> str:
    found = shutil.which("npx")
    if not found:
        die("npx was not found on PATH")
    return found


def run(command: list[str], cwd: Path = PROJECT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def ffprobe_path() -> str:
    found = shutil.which("ffprobe")
    if found:
        return found
    packaged = PROJECT / "node_modules" / "@remotion" / "compositor-win32-x64-msvc" / "ffprobe.exe"
    if packaged.is_file():
        return str(packaged)
    die("ffprobe was not found (install ffmpeg or run npm install)")
    raise AssertionError


def render_path(row: dict[str, str]) -> Path:
    return RENDERS / row["account"] / f"{row['output_id']}.mp4"


# --------------------------------------------------------------------------- ingest

def cmd_init(_: argparse.Namespace) -> None:
    for folder in (PIPELINE, SPECS, METADATA, COMPONENTS, RENDERS):
        folder.mkdir(parents=True, exist_ok=True)
    if not LEDGER.is_file():
        save([])
    print(f"Ledger ready: {LEDGER}")


def add_images(account: str, urls: list[str], status: str = "queued", note: str = "") -> int:
    rows = load()
    known = {(row["account"], row["input"]) for row in rows if row["lane"] == "image"}
    prefix = "A" + account.split("_")[1]
    added = 0
    for url in urls:
        if (account, url) in known:
            continue
        rows.append(new_row(job_id=next_job_id(rows, prefix), lane="image", account=account,
                            input=url, status=status, notes=note))
        known.add((account, url))
        added += 1
    save(rows)
    return added


def cmd_add_images(args: argparse.Namespace) -> None:
    account = check_account(args.account)
    urls = list(args.urls)
    if args.file:
        urls += [line.strip() for line in Path(args.file).read_text(encoding="utf-8").splitlines() if line.strip()]
    if not urls:
        die("give image URLs or --file")
    print(f"Added {add_images(account, urls)} image job(s) to {account}")


def cmd_import_jobs(args: argparse.Namespace) -> None:
    account = check_account(args.account)
    path = Path(args.csv)
    if not path.is_file() or path.stat().st_size == 0:
        print("Nothing to import (missing or empty file)")
        return
    with path.open(newline="", encoding="utf-8-sig") as handle:
        entries = [(row.get("url", "").strip(), (row.get("Status") or "").strip()) for row in csv.DictReader(handle)]
    added = 0
    for url, legacy_status in entries:
        if not url:
            continue
        status = LEGACY_JOB_STATUS.get(legacy_status.lower())
        if status is None:
            print(f"skip unknown legacy status '{legacy_status}' for {url}")
            continue
        note = f"imported from legacy Jobs.csv (status '{legacy_status or 'blank'}')" if legacy_status else ""
        added += add_images(account, [url], status, note)
    print(f"Imported {added} job(s) into {account}")


def cmd_sync_payloads(args: argparse.Namespace) -> None:
    account = check_account(args.account)
    if not STATUS_CSV.is_file():
        die("components/component-status.csv not found - run prepare_components.py first")
    batch = datetime.now().strftime("%Y%m%d")
    rows = load()
    by_input = {row["input"]: row for row in rows if row["lane"] == "payload"}
    used_ids = {row["output_id"] for row in rows if row["output_id"]}
    added = updated = 0
    with STATUS_CSV.open(newline="", encoding="utf-8-sig") as handle:
        for item in csv.DictReader(handle):
            status = PAYLOAD_STATUS_MAP.get(item["Status"])
            if status is None:
                continue
            composition = item["CompositionId"]
            source_path = ""
            if composition != "N/A":
                folder = f"{item['Row']}-{re.sub(r'[^A-Za-z0-9_-]+', '-', composition).strip('-')}"
                source_path = f"src/payload/videos/{folder}"
            existing = by_input.get(item["SourceFile"])
            if existing:
                if existing["status"] in {"built", "blocked"}:
                    touch(existing, composition_id=composition if composition != "N/A" else "",
                          source_path=source_path, status=status, notes=item["Notes"])
                    updated += 1
                continue
            output_id = SAFE_ID.sub("-", f"{item['Row']}-{composition}-{batch}").strip("-")
            while output_id in used_ids:
                output_id += "x"
            used_ids.add(output_id)
            rows.append(new_row(
                job_id=next_job_id(rows, "P" + batch), lane="payload", account=account,
                input=item["SourceFile"], component_name=composition if composition != "N/A" else "",
                composition_id=composition if composition != "N/A" else "", status=status,
                output_id=output_id, source_path=source_path, notes=item["Notes"]))
            added += 1
    save(rows)
    print(f"Payload sync: {added} added, {updated} updated")


def cmd_add_hyperframes(args: argparse.Namespace) -> None:
    account = check_account(args.account)
    name = args.project
    if not (HF_ROOT / name / "index.html").is_file():
        die(f"no HyperFrames project at hyperframes-video-creation/{name}/index.html")
    rows = load()
    if any(row["lane"] == "hyperframes" and row["input"] == name for row in rows):
        die(f"{name} is already in the ledger")
    if any(row["output_id"] == name for row in rows):
        die("output id already used by another job")
    rows.append(new_row(
        job_id=next_job_id(rows, "H" + account.split("_")[1]), lane="hyperframes", account=account,
        input=name, component_name=name, composition_id=name, status="built", output_id=name,
        source_path=f"../hyperframes-video-creation/{name}", notes=args.notes or ""))
    save(rows)
    print(f"Added {rows[-1]['job_id']} (hyperframes) {name} -> built")


# --------------------------------------------------------------------------- state

def cmd_next(args: argparse.Namespace) -> None:
    rows = [row for row in load() if row["status"] == args.status]
    if args.lane:
        rows = [row for row in rows if row["lane"] == args.lane]
    if args.account:
        rows = [row for row in rows if row["account"] == args.account]
    for row in rows[: args.limit]:
        print(json.dumps({**row, "agent": ROLE_FOR_STATUS.get(row["status"], "")}, ensure_ascii=False))
    if not rows:
        print(f"No jobs in status '{args.status}'")


def cmd_set(args: argparse.Namespace) -> None:
    rows = load()
    row = find(rows, args.job_id)
    changes: dict[str, str] = {}
    for key in ("component_name", "composition_id", "width", "height", "fps", "frames", "notes"):
        value = getattr(args, key)
        if value is not None:
            changes[key] = str(value)
    if args.component_name and not row["output_id"] and row["lane"] == "image":
        changes["output_id"] = args.component_name
        changes["source_path"] = f"src/videos/{args.component_name}.tsx"
    if args.status and args.status != row["status"]:
        allowed = TRANSITIONS.get(row["status"], set())
        if args.status not in allowed and not args.force:
            die(f"{row['status']} -> {args.status} is not allowed (allowed: {sorted(allowed)}); use --force to override")
        if args.status == "planned" and row["lane"] == "image" and not (SPECS / f"{row['job_id']}.md").is_file():
            die(f"planner spec missing: pipeline/specs/{row['job_id']}.md")
        changes["status"] = args.status
    if not changes:
        die("nothing to change")
    if changes.get("output_id") and any(r["output_id"] == changes["output_id"] and r is not row for r in rows):
        die("output id already used by another job")
    touch(row, **changes)
    save(rows)
    print(f"{row['job_id']}: {row['status']}")


def root_composition_ids() -> set[str]:
    ids: set[str] = set()
    pattern = re.compile(r"<Composition\b[^>]*?\bid\s*=\s*[\"']([^\"']+)[\"']", re.DOTALL)
    for path in [PROJECT / "src" / "Root.tsx"]:
        ids |= set(pattern.findall(path.read_text(encoding="utf-8")))
    for path in (PROJECT / "src" / "payload" / "videos").glob("*/**/*.tsx"):
        ids |= set(pattern.findall(path.read_text(encoding="utf-8", errors="replace")))
    return ids


def cmd_status(_: argparse.Namespace) -> None:
    rows = load()
    if not rows:
        print("Ledger is empty. Start with add-images / import-jobs / sync-payloads.")
    order = list(TRANSITIONS)
    groups: dict[tuple[str, str], dict[str, int]] = {}
    for row in rows:
        groups.setdefault((row["lane"], row["account"]), {}).setdefault(row["status"], 0)
        groups[(row["lane"], row["account"])][row["status"]] += 1
    for (lane, account), counts in sorted(groups.items()):
        text = "  ".join(f"{status}={counts[status]}" for status in order if status in counts)
        print(f"{lane:8} {account:10} {text}")
    registered = root_composition_ids()
    ledger_ids = {row["composition_id"] for row in rows if row["composition_id"]}
    for missing in sorted(registered - ledger_ids):
        print(f"WARN registered composition not in ledger: {missing}")
    live = {"built", "reviewed", "render_queued", "rendered_needs_rerender"}
    for row in rows:
        if row["status"] in live and row["lane"] != "hyperframes" and row["composition_id"] and row["composition_id"] not in registered:
            print(f"WARN {row['job_id']} ({row['status']}) composition '{row['composition_id']}' is not registered")
    for row in rows:
        if row["status"] == "render_queued" and render_path(row).is_file():
            print(f"HINT {row['job_id']} render is on disk - run: factory.py verify")


# --------------------------------------------------------------------------- review gate

def list_compositions() -> dict[str, tuple[int, int, int, int]]:
    result = run([npx(), "remotion", "compositions", "src/index.ts"])
    if result.returncode != 0:
        print(result.stdout[-1500:] + result.stderr[-1500:])
        return {}
    output = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", result.stdout)
    pattern = re.compile(r"^([A-Za-z0-9_-]+)\s+(\d+)\s+(\d+)x(\d+)\s+(\d+)", re.MULTILINE)
    return {m[1]: (int(m[3]), int(m[4]), int(m[2]), int(m[5])) for m in pattern.finditer(output)}


def hyperframes_dimensions(name: str) -> tuple[int, int, int, int] | None:
    return rc.hyperframes_dimensions(HF_ROOT / name)


def check_hyperframes(row: dict[str, str]) -> list[str]:
    project = HF_ROOT / row["input"]
    result = subprocess.run([npx(), "hyperframes", "check", "--json"], cwd=project,
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        report = json.loads(result.stdout[result.stdout.index("{"):])
    except ValueError:
        return ["hyperframes check produced no report: " + (result.stderr or result.stdout)[-300:]]
    problems = [f"{section}: {item['code']}" for section, data in report.items()
                if isinstance(data, dict) for item in data.get("findings", []) if item.get("severity") == "error"]
    if not report.get("ok") and not problems:
        problems.append("hyperframes check failed")
    dims = hyperframes_dimensions(row["input"])
    if dims is None:
        problems.append("index.html root is missing data-width/height/duration")
    else:
        width, height, fps, frames = dims
        touch(row, width=width, height=height, fps=fps, frames=frames)
        if not 5 < frames / fps < 60:
            problems.append(f"duration {frames / fps:.1f}s must be >5s and <60s")
    return problems


def cmd_check(args: argparse.Namespace) -> None:
    rows = load()
    pending = [row for row in rows if row["status"] == "built"]
    if not pending:
        print("No jobs in status 'built'.")
        return
    remotion_pending = [row for row in pending if row["lane"] != "hyperframes"]
    project_ok = True
    compositions: dict[str, tuple[int, int, int, int]] = {}
    if remotion_pending:
        print("Running tsc ...")
        tsc = run([npx(), "tsc", "--noEmit"])
        print("Running eslint ...")
        lint = run([npx(), "eslint", "src"])
        project_ok = tsc.returncode == 0 and lint.returncode == 0
        if not project_ok:
            print((tsc.stdout + tsc.stderr)[-2500:])
            print((lint.stdout + lint.stderr)[-2500:])
        print("Listing compositions ...")
        compositions = list_compositions()
    promoted: list[dict[str, str]] = []
    for row in pending:
        problems: list[str] = []
        comp = row["composition_id"] or row["component_name"]
        if row["lane"] == "hyperframes":
            print(f"Running hyperframes check for {row['input']} ...")
            problems += check_hyperframes(row)
        elif comp not in compositions:
            problems.append(f"composition '{comp}' is not registered/discoverable")
        else:
            width, height, fps, frames = compositions[comp]
            touch(row, composition_id=comp, width=width, height=height, fps=fps, frames=frames)
            if row["lane"] == "image" and not 5 < frames / fps < 60:
                problems.append(f"duration {frames / fps:.1f}s must be >5s and <60s")
        if row["lane"] != "hyperframes" and not project_ok:
            problems.append("tsc/eslint failed (project-wide)")
        if row["lane"] == "image":
            file = PROJECT / row["source_path"]
            if not file.is_file():
                problems.append(f"missing {row['source_path']}")
            else:
                text = file.read_text(encoding="utf-8")
                for pattern, label in FORBIDDEN:
                    if pattern.search(text):
                        problems.append(f"forbidden: {label}")
        if not problems and row["output_id"]:
            problems += [f"render contract: {issue}" for issue in rc.validate_job(job_for(row))]
        if problems:
            touch(row, notes="check failed: " + "; ".join(problems))
            print(f"FAIL {row['job_id']} {comp}: {'; '.join(problems)}")
        elif args.no_promote:
            print(f"PASS {row['job_id']} {comp}")
        else:
            gate = "hyperframes check" if row["lane"] == "hyperframes" else "tsc, eslint, registered, rules"
            touch(row, status="reviewed", notes=f"check passed ({gate})")
            promoted.append(row)
            print(f"PASS {row['job_id']} {comp} -> reviewed")
    save(rows)
    mark_payload_registered([row for row in promoted if row["lane"] == "payload"])


def mark_payload_registered(rows: list[dict[str, str]]) -> None:
    if not rows or not STATUS_CSV.is_file():
        return
    with STATUS_CSV.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames or []
        table = list(reader)
    names = {row["input"] for row in rows}
    for item in table:
        if item["SourceFile"] in names:
            item["Status"] = "registered"
    temporary = STATUS_CSV.with_suffix(".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(table)
    temporary.replace(STATUS_CSV)


# --------------------------------------------------------------------------- render

def job_for(row: dict[str, str], output_id: str | None = None) -> dict[str, object]:
    engine = "hyperframes" if row["lane"] == "hyperframes" else "remotion"
    return rc.build_job(
        output_id=output_id or row["output_id"], account=row["account"], engine=engine,
        composition_id=row["composition_id"], project=row["input"] if engine == "hyperframes" else "",
        width=int(row["width"]), height=int(row["height"]), fps=int(row["fps"] or 30), frames=int(row["frames"] or 0))


def cmd_queue(args: argparse.Namespace) -> None:
    rows = load()
    candidates: list[tuple[dict[str, str], str]] = []
    for row in rows:
        if row["status"] not in {"reviewed", "rendered_needs_rerender"}:
            continue
        if args.account and row["account"] != args.account:
            continue
        if not (row["width"] and row["height"] and row["frames"]):
            print(f"skip {row['job_id']}: no dimensions - run `factory.py check`")
            continue
        output_id = row["output_id"]
        if row["status"] == "rendered_needs_rerender":
            base = re.sub(r"-r\d+$", "", output_id)
            revision = 2
            while any(other["output_id"] == f"{base}-r{revision}" for other in rows):
                revision += 1
            output_id = f"{base}-r{revision}"
        if (RENDERS / row["account"] / f"{output_id}.mp4").is_file():
            print(f"skip {row['job_id']}: {output_id}.mp4 already exists locally")
            continue
        candidates.append((row, output_id))

    problems = {row["job_id"]: rc.validate_job(job_for(row, output_id)) for row, output_id in candidates}
    valid = [(row, output_id) for row, output_id in candidates if not problems[row["job_id"]]]
    if valid:
        print("Preflight (what Modal will receive) ...")
        by_output = {output_id: row["job_id"] for row, output_id in valid}
        for output_id, issues in rc.preflight([job_for(row, oid) for row, oid in valid], ROOT).items():
            problems[by_output[output_id]] += issues
    for row, output_id in candidates:
        issues = problems[row["job_id"]]
        if issues:
            touch(row, notes="preflight failed: " + "; ".join(issues))
            print(f"FAIL {row['job_id']}: " + "; ".join(issues))
        else:
            touch(row, status="render_queued", output_id=output_id)
            print(f"OK   {row['job_id']} -> {row['account']}/{output_id}.mp4")

    queue = []
    for row in rows:
        if row["status"] != "render_queued":
            continue
        job = job_for(row)
        stale = rc.validate_job(job)
        if stale:
            print(f"WARN {row['job_id']} is render_queued but invalid: {'; '.join(stale)}")
            continue
        queue.append(job)
    save(rows)
    QUEUE.write_text(json.dumps(queue, indent=2), encoding="utf-8")
    print(f"Render queue: {len(queue)} job(s) -> {QUEUE}")
    if queue:
        print("\nAll rendering happens on Modal. From the Stock_Factory folder run:\n"
              "  uvx modal run modal_render.py\n"
              "  cd remotion-video-creation; uv run --no-project --with modal python download_renders.py; cd ..\n"
              "  uv run --no-project python factory.py verify")


def cmd_preflight(_: argparse.Namespace) -> None:
    if not QUEUE.is_file():
        die("no pipeline/render_queue.json - run factory.py queue")
    jobs = json.loads(QUEUE.read_text(encoding="utf-8"))
    problems = rc.validate_queue(jobs)
    if "*" not in problems:
        for job_id, issues in rc.preflight([job for job in jobs if job["id"] not in problems], ROOT).items():
            problems.setdefault(job_id, []).extend(issues)
    for job in jobs if isinstance(jobs, list) else []:
        status = "FAIL" if job.get("id") in problems else "OK  "
        print(f"{status} {job.get('engine')} {job.get('account')}/{job.get('id')}.mp4 "
              f"{job.get('target_width')}x{job.get('target_height')} {rc.expected_seconds(job):.1f}s"
              + (": " + "; ".join(problems[job["id"]]) if job.get("id") in problems else ""))
    if problems:
        raise SystemExit(1)
    print(f"{len(jobs)} job(s) match the Modal render contract.")


def cmd_verify(_: argparse.Namespace) -> None:
    rows = load()
    checked = 0
    for row in rows:
        if row["status"] != "render_queued":
            continue
        path = render_path(row)
        if not path.is_file():
            continue
        checked += 1
        info = rc.ffprobe(path, ffprobe_path())
        problems = rc.check_render(info, job_for(row)) if info else ["ffprobe could not read the file"]
        if problems:
            touch(row, status="rendered_needs_rerender", notes="verify failed: " + "; ".join(problems))
            print(f"FAIL {row['job_id']} {path.name}: {'; '.join(problems)}")
        else:
            touch(row, status="rendered_verified",
                  notes=f"verified {info['width']}x{info['height']} {info['pix_fmt']} {info['duration']:.1f}s h264")
            print(f"OK   {row['job_id']} {path.name} {info['width']}x{info['height']}")
    save(rows)
    if not checked:
        print("No downloaded renders to verify (status render_queued with a file on disk).")


# --------------------------------------------------------------------------- metadata + cleanup

def cmd_metadata_plan(_: argparse.Namespace) -> None:
    rows = [row for row in load() if row["status"] == "rendered_verified"]
    for account in sorted({row["account"] for row in rows}):
        print(f"\n{account} -> metadata/{account}.csv  (follow agents/metadata-agent.md)")
        for row in rows:
            if row["account"] == account:
                print(f"  {row['output_id']}.mp4   [{row['composition_id']}]")
    if not rows:
        print("No verified renders are waiting for metadata.")


def cmd_metadata_check(_: argparse.Namespace) -> None:
    rows = load()
    for account in sorted({row["account"] for row in rows}):
        path = METADATA / f"{account}.csv"
        if not path.is_file():
            continue
        with path.open(newline="", encoding="utf-8-sig") as handle:
            entries = {item["Filename"]: item for item in csv.DictReader(handle)}
        for row in rows:
            if row["account"] != account or row["status"] != "rendered_verified":
                continue
            entry = entries.get(f"{row['output_id']}.mp4")
            if entry is None:
                continue
            keywords = [k.strip() for k in entry["Keywords"].split(",") if k.strip()]
            problems = []
            if not entry["Title"] or len(entry["Title"]) > 200:
                problems.append("title missing or >200 chars")
            if not 1 <= len(keywords) <= 49 or len(keywords) != len({k.lower() for k in keywords}):
                problems.append("keywords must be 1-49 and unique")
            if entry["Category"] not in CATEGORIES:
                problems.append("category must be 5, 8, 16 or 19")
            if problems:
                print(f"FAIL {row['output_id']}: {'; '.join(problems)}")
            else:
                touch(row, status="metadata_done")
                print(f"OK   {row['output_id']}")
    save(rows)


def cmd_cleanup_plan(args: argparse.Namespace) -> None:
    allowed = {"metadata_done"} if args.require_metadata else {"rendered_verified", "metadata_done"}
    rows = [row for row in load() if row["status"] in allowed]
    if not rows:
        print("Nothing eligible for cleanup.")
        return
    print("Cleanup is performed by the agent with direct edits (see skills/cleanup_rendered_components).")
    print("Rendered MP4 files are NEVER touched.\n")
    for row in rows:
        if not render_path(row).is_file():
            print(f"KEEP   {row['job_id']}: verified render missing on disk ({render_path(row)})")
            continue
        print(f"DELETE {row['job_id']} ({row['lane']}) {row['composition_id']}")
        if row["lane"] == "hyperframes":
            print(f"   project: hyperframes-video-creation/{row['input']}/ (whole folder)")
            print(f"   then   : python factory.py set {row['job_id']} --status cleaned")
            continue
        print(f"   source : remotion-video-creation/{row['source_path']}")
        if row["lane"] == "image":
            print("   edit   : remove its import and <Composition /> from src/Root.tsx")
        else:
            print(f"   payload: components/{row['input']}")
            print("   edit   : remove its import/alias/<AliasNNN.Root /> from src/payload/PayloadRoot.tsx")
        print(f"   then   : python factory.py set {row['job_id']} --status cleaned")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="create folders and an empty ledger").set_defaults(func=cmd_init)

    p = sub.add_parser("add-images", help="add image-lane jobs (URLs)")
    p.add_argument("--account", required=True)
    p.add_argument("--file", help="text file with one URL per line")
    p.add_argument("urls", nargs="*")
    p.set_defaults(func=cmd_add_images)

    p = sub.add_parser("import-jobs", help="import a legacy Scale_Gates Jobs.csv")
    p.add_argument("--account", required=True)
    p.add_argument("--csv", required=True)
    p.set_defaults(func=cmd_import_jobs)

    p = sub.add_parser("sync-payloads", help="import prepare_components.py results into the ledger")
    p.add_argument("--account", required=True, help="account that will receive these renders")
    p.set_defaults(func=cmd_sync_payloads)

    p = sub.add_parser("add-hyperframes", help="register a HyperFrames project as a built job")
    p.add_argument("--account", required=True)
    p.add_argument("--project", required=True, help="folder name under hyperframes-video-creation/")
    p.add_argument("--notes")
    p.set_defaults(func=cmd_add_hyperframes)

    sub.add_parser("status", help="ledger summary and consistency warnings").set_defaults(func=cmd_status)

    p = sub.add_parser("next", help="show the next jobs for a stage")
    p.add_argument("--status", default="queued")
    p.add_argument("--lane", choices=["image", "payload", "hyperframes"])
    p.add_argument("--account")
    p.add_argument("--limit", type=int, default=1)
    p.set_defaults(func=cmd_next)

    p = sub.add_parser("set", help="advance a job or edit its fields")
    p.add_argument("job_id")
    p.add_argument("--status", choices=list(TRANSITIONS))
    p.add_argument("--component-name", dest="component_name")
    p.add_argument("--composition-id", dest="composition_id")
    p.add_argument("--width", type=int)
    p.add_argument("--height", type=int)
    p.add_argument("--fps", type=int)
    p.add_argument("--frames", type=int)
    p.add_argument("--notes")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_set)

    p = sub.add_parser("check", help="review gate: tsc + eslint + registration + rules, then built -> reviewed")
    p.add_argument("--no-promote", action="store_true")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("queue", help="build render_queue.json from reviewed jobs and print the Modal commands")
    p.add_argument("--account")
    p.set_defaults(func=cmd_queue)

    sub.add_parser("preflight", help="re-validate pipeline/render_queue.json against the Modal render contract"
                   ).set_defaults(func=cmd_preflight)

    sub.add_parser("verify", help="ffprobe downloaded renders against Adobe Stock rules").set_defaults(func=cmd_verify)
    sub.add_parser("metadata-plan", help="list verified renders that need metadata").set_defaults(func=cmd_metadata_plan)
    sub.add_parser("metadata-check", help="validate metadata/<Account>.csv and mark metadata_done").set_defaults(func=cmd_metadata_check)

    p = sub.add_parser("cleanup-plan", help="read-only list of sources/registrations eligible for removal")
    p.add_argument("--require-metadata", action="store_true")
    p.set_defaults(func=cmd_cleanup_plan)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
