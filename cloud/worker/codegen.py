"""Codegen pipeline: Sonnet (vision) writes an image-specific spec, Kimi K3
writes the TSX, gate errors are fed back verbatim for retries, and Sonnet gets
one final repair attempt. Output-format contracts live here in code so edits
to prompts/global_prompt.md can never break parsing.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass

from .config import Config
from .llm import LLM, ChatResult, image_content

log = logging.getLogger("worker.codegen")

PASCAL_CASE = re.compile(r"^[A-Z][A-Za-z0-9]{2,59}$")
ALLOWED_SIZES = {(3840, 2160), (2160, 3840), (2160, 2160), (1080, 1080)}
ALLOWED_FPS = {24, 25, 30, 50, 60}
JSON_BLOCK = re.compile(r"```json\s*(\{.*?\})\s*```", re.S)
CODE_BLOCK = re.compile(r"```(?:tsx|typescript|ts)?\s*\n(.*?)```", re.S)

PLANNER_FORMAT = """
Analyze the attached source icon image and write the full implementation spec
following the Planner role in the rules above.

End your reply with EXACTLY one fenced json block (the machine header), after
all prose, shaped like:

```json
{"component_name": "CloudServerOutlineReveal", "width": 3840, "height": 2160, "fps": 30, "frames": 450}
```

- component_name: PascalCase, letters and digits only, descriptive of the icon.
- width/height: exactly one of 3840x2160, 2160x3840, 2160x2160, 1080x1080.
- fps: one of 24, 25, 30, 50, 60 (default 30).
- frames: duration strictly greater than 5s and strictly less than 60s at that
  fps, matching the animation timeline in your spec exactly.
"""

DEVELOPER_FORMAT = """
Implement the spec below as ONE complete Remotion TSX file following the
Developer role in the rules above.

Requirements enforced by automated gates (failing any of them wastes a retry):
- Reply with EXACTLY one fenced code block containing the entire file; no
  prose before or after it.
- Import only from "react" and "remotion".
- Export exactly one component: `export const {name}: React.FC = () => ...`
- The composition is {width}x{height} at {fps} fps, {frames} frames; every
  interpolate() range must stay inside 0..{last_frame}.
- No <text>/<tspan>/<foreignObject>, no icon libraries, no CSS
  transitions/@keyframes/animate-* classes, no machine-local paths.
- Strict TypeScript: no `any`, no unused variables/imports.
"""

RETRY_PREAMBLE = """
Your previous implementation failed the automated gates. Fix every reported
problem and return the complete corrected file (not a diff).

## Gate report
{errors}

## Previous file
```tsx
{previous}
```
"""


@dataclass
class PlanResult:
    spec: str
    component_name: str
    width: int
    height: int
    fps: int
    frames: int
    tokens: int


class PlanError(RuntimeError):
    pass


def _global_prompt(cfg: Config) -> str:
    return (cfg.prompts_dir / "global_prompt.md").read_text(encoding="utf-8")


def _parse_header(text: str) -> dict:
    blocks = JSON_BLOCK.findall(text)
    if not blocks:
        raise PlanError("no ```json header block found at the end of the spec")
    try:
        header = json.loads(blocks[-1])
    except json.JSONDecodeError as exc:
        raise PlanError(f"json header is not valid JSON: {exc}") from exc
    problems = []
    name = header.get("component_name", "")
    if not isinstance(name, str) or not PASCAL_CASE.fullmatch(name):
        problems.append(f"component_name {name!r} must be PascalCase letters/digits (3-60 chars)")
    try:
        width, height = int(header.get("width", 0)), int(header.get("height", 0))
        fps, frames = int(header.get("fps", 0)), int(header.get("frames", 0))
    except (TypeError, ValueError):
        raise PlanError("width/height/fps/frames must be integers")
    if (width, height) not in ALLOWED_SIZES:
        problems.append(f"{width}x{height} is not an allowed size {sorted(ALLOWED_SIZES)}")
    if fps not in ALLOWED_FPS:
        problems.append(f"fps {fps} not in {sorted(ALLOWED_FPS)}")
    elif not 5 < frames / fps < 60:
        problems.append(f"duration {frames / fps:.2f}s must be >5s and <60s")
    if problems:
        raise PlanError("; ".join(problems))
    return {"component_name": name, "width": width, "height": height,
            "fps": fps, "frames": frames}


def plan(cfg: Config, llm: LLM, image_bytes: bytes, filename: str,
         prompt_override: str | None, tokens_used: int) -> PlanResult:
    system = _global_prompt(cfg) + "\n\n# Current role\nYou are the PLANNER (vision model)."
    instructions = PLANNER_FORMAT
    if prompt_override:
        instructions += f"\n## Per-image instructions from the user\n{prompt_override}\n"
    tokens = 0
    feedback = ""
    for attempt in range(2):  # one retry if the machine header is malformed
        content = image_content(image_bytes, filename, instructions + feedback)
        result: ChatResult = llm.chat(cfg.planner_model, system, content, tokens_used + tokens)
        tokens += result.tokens
        try:
            header = _parse_header(result.text)
        except PlanError as exc:
            log.warning("plan header invalid (attempt %d): %s", attempt + 1, exc)
            feedback = (f"\n\nYour previous reply had an invalid machine header: {exc}. "
                        "Rewrite the full spec and end with a corrected ```json header.")
            continue
        spec = JSON_BLOCK.sub("", result.text).strip()
        return PlanResult(spec=spec, tokens=tokens, **header)
    raise PlanError(f"planner produced no valid machine header after 2 attempts: {feedback}")


class MalformedReply(RuntimeError):
    """The codegen model answered without a usable code block; counts as a failed attempt."""

    def __init__(self, message: str, tokens: int) -> None:
        super().__init__(message)
        self.tokens = tokens


def _extract_code(text: str) -> str:
    blocks = CODE_BLOCK.findall(text)
    if blocks:
        return max(blocks, key=len).strip() + "\n"
    opened = re.search(r"```(?:tsx|typescript|ts)?\s*\n", text)
    if opened:  # unterminated fence (truncated reply): let the gates report what's wrong
        return text[opened.end():].strip() + "\n"
    stripped = text.strip()
    if stripped.startswith("import "):  # model skipped the fence but sent code
        return stripped + "\n"
    raise RuntimeError("codegen reply contained no fenced code block")


def generate_tsx(cfg: Config, llm: LLM, model: str, job: dict, spec: str,
                 previous: str | None, errors: str | None, tokens_used: int) -> ChatResult:
    system = _global_prompt(cfg) + "\n\n# Current role\nYou are the DEVELOPER (code generator)."
    request = DEVELOPER_FORMAT.format(
        name=job["component_name"], width=job["width"], height=job["height"],
        fps=job["fps"], frames=job["frames"], last_frame=int(job["frames"]) - 1)
    if job.get("prompt_override"):
        request += f"\n## Per-image instructions from the user\n{job['prompt_override']}\n"
    request += f"\n## Specification\n{spec}\n"
    if previous and errors:
        request += RETRY_PREAMBLE.format(errors=errors[:6000], previous=previous[:24000])
    result = llm.chat(model, system, request, tokens_used)
    try:
        code = _extract_code(result.text)
    except RuntimeError:
        raise MalformedReply(
            "your reply contained no ```tsx code block; reply with exactly one fenced "
            f"block holding the whole file (reply began: {result.text[:200]!r})", result.tokens)
    return ChatResult(text=code, tokens=result.tokens)
