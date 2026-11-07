"""Headless review gates, mirroring `factory.py check` for the cloud lane:

  1. tsc --noEmit                (project-wide type check)
  2. eslint src                  (Remotion flat config)
  3. npx remotion compositions   (the id must be discoverable with exact dims)
  4. forbidden-pattern scan      (text elements, icon libraries, CSS animation)
  5. machine-local path scan     (render_contract.LOCAL_PATH)
  6. render_contract.validate_job on the would-be render job

On failure the combined error text is returned verbatim so it can be fed back
to the codegen model.

NOTE: FORBIDDEN is a copy of the list in factory.py; keep the two in sync.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any

from .config import Config
from .register import videos_dir

log = logging.getLogger("worker.gates")

# Copied from factory.py (keep in sync).
FORBIDDEN = [
    (re.compile(r"<text\b|<tspan\b|<foreignObject\b"), "SVG/HTML text element"),
    (re.compile(r"lucide|react-icons|@fortawesome|@mui/icons", re.I), "icon library"),
    (re.compile(r"@keyframes|\btransition\s*:|\banimate-[a-z]", re.I), "CSS animation"),
]
IMPORT_LINE = re.compile(r"""^\s*import\s[^;]*?from\s+["']([^"']+)["']""", re.M)
SECTION_LIMIT = 4000


@dataclass
class GateResult:
    ok: bool
    errors: str = ""
    compositions: dict[str, tuple[int, int, int, int]] | None = None


def build_render_job(job: dict[str, Any]) -> dict[str, Any]:
    import render_contract as rc
    return rc.build_job(
        output_id=job["id"], account=job["account"], engine="remotion",
        composition_id=job["component_name"], project="",
        width=int(job["width"]), height=int(job["height"]),
        fps=int(job["fps"]), frames=int(job["frames"]))


def _run(cfg: Config, command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cfg.remotion_dir, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


def _npx() -> str:
    found = shutil.which("npx")
    if not found:
        raise RuntimeError("npx was not found on PATH")
    return found


def list_compositions(cfg: Config) -> tuple[dict[str, tuple[int, int, int, int]], str]:
    import render_contract as rc
    return rc.remotion_compositions(cfg.remotion_dir)


def run_gates(cfg: Config, job: dict[str, Any]) -> GateResult:
    sections: list[str] = []
    npx = _npx()

    log.info("%s: gate tsc", job["id"])
    tsc = _run(cfg, [npx, "tsc", "--noEmit"])
    if tsc.returncode != 0:
        sections.append("## tsc --noEmit failed\n" + (tsc.stdout + tsc.stderr)[-SECTION_LIMIT:])

    log.info("%s: gate eslint", job["id"])
    lint = _run(cfg, [npx, "eslint", "src"])
    if lint.returncode != 0:
        sections.append("## eslint failed\n" + (lint.stdout + lint.stderr)[-SECTION_LIMIT:])

    compositions: dict[str, tuple[int, int, int, int]] = {}
    if not sections:  # compositions evaluation needs code that compiles
        log.info("%s: gate remotion compositions", job["id"])
        compositions, error = list_compositions(cfg)
        name = job["component_name"]
        expected = (int(job["width"]), int(job["height"]), int(job["fps"]), int(job["frames"]))
        if error:
            sections.append("## remotion compositions failed\n" + error[-SECTION_LIMIT:])
        elif name not in compositions:
            sections.append(f"## composition missing\n'{name}' is not discoverable; "
                            "the exported const name must exactly match the registered id")
        elif compositions[name] != expected:
            found = compositions[name]
            sections.append(
                "## composition dimensions mismatch\n"
                f"registered {found[0]}x{found[1]} {found[2]}fps {found[3]} frames, "
                f"expected {expected[0]}x{expected[1]} {expected[2]}fps {expected[3]} frames "
                "(every animation range must fit the planned durationInFrames)")

    component_path = videos_dir(cfg) / f"{job['component_name']}.tsx"
    if component_path.is_file():
        import render_contract as rc
        text = component_path.read_text(encoding="utf-8")
        for pattern, label in FORBIDDEN:
            if pattern.search(text):
                sections.append(f"## forbidden pattern\n{label} found "
                                f"(matches /{pattern.pattern}/); remove it entirely")
        if rc.LOCAL_PATH.search(text):
            sections.append("## machine-local path\nC:\\ or file:// paths are forbidden; "
                            "the component must be self-contained")
        bad_imports = [module for module in IMPORT_LINE.findall(text)
                       if module not in ("react", "remotion")]
        if bad_imports:
            sections.append("## forbidden import\nonly 'react' and 'remotion' may be imported; "
                            f"found: {', '.join(sorted(set(bad_imports)))}")
    else:
        sections.append(f"## component file missing\n{component_path.name} was not written")

    import render_contract as rc
    contract_problems = rc.validate_job(build_render_job(job))
    if contract_problems:
        sections.append("## render contract\n" + "\n".join(contract_problems))

    if sections:
        return GateResult(ok=False, errors="\n\n".join(sections))
    return GateResult(ok=True, compositions=compositions)
