"""Claude Sonnet as a tool-using technical repair agent (Bedrock Converse).

Kimi K3 owns the creative work: image analysis, design and the TSX component.
Claude is called when the technical path breaks:

  * gates still fail after Kimi's retries      (reason = "gates")
  * a Modal render failed                      (reason = "render")
  * the encoded MP4 failed verification        (reason = "verify")

It works in a loop with tools scoped to THIS job only:

  read_component      current TSX of the job's component
  write_component     replace the whole component file
  run_checks          tsc + eslint + composition discovery + forbidden patterns
                      + render contract (exactly what the pipeline enforces)
  set_composition     change width/height/fps/frames (validated against the
                      Adobe render contract; re-registers the composition)
  finish              stop; accepted only if the last run_checks passed

Registration (CloudRoot.tsx), rendering and publishing stay deterministic code:
the agent never edits other files or calls Modal itself. Hard caps: max steps
per session and the job's token budget.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from . import gates, register
from .config import Config
from .llm import LLM, TokenBudgetExceeded, converse_tokens

log = logging.getLogger("worker.agent")

AGENT_RULES = """
# Your role: technical repair agent

You are a senior Remotion/TypeScript engineer. Another model (Kimi K3) analysed
the source image and designed + wrote the component. Your job is purely
technical: make the existing component pass every automated check and render
cleanly, while PRESERVING its design (shapes, colors, layout, animation idea).

Workflow:
1. Read the failure report below, then call read_component.
2. Diagnose the root cause. Fix it with write_component (always the COMPLETE file).
3. Call run_checks. Repeat 2-3 until run_checks passes.
4. Call finish with a one-paragraph summary of what was wrong and what you changed.

Rules:
- Keep the exported component name exactly as given; no props required.
- Import only from "react" and "remotion".
- Frame-driven animation only (useCurrentFrame/interpolate/Easing/spring);
  never CSS transitions, @keyframes or animate-* classes.
- No <text>, <tspan>, <foreignObject>, icon libraries, emoji, fonts, or branding.
- Render failures are often: runaway/very heavy SVG (huge path counts, filters,
  blur on large areas), timeouts, NaN/Infinity from interpolate ranges that are
  not strictly increasing, exceptions thrown at specific frames, or assets that
  do not exist. Fix the cause; simplify expensive effects if needed.
- If the failure was clearly infrastructure (e.g. network/out-of-capacity) and
  the code is fine, run_checks and finish without changes, saying so.
- Use set_composition only if the duration/size itself is the problem.
"""

TOOLS = [
    {"toolSpec": {"name": "read_component",
                  "description": "Return the current TSX source of this job's component.",
                  "inputSchema": {"json": {"type": "object", "properties": {}}}}},
    {"toolSpec": {"name": "write_component",
                  "description": "Replace this job's component file with the given complete TSX source.",
                  "inputSchema": {"json": {"type": "object",
                                           "properties": {"code": {"type": "string",
                                                                   "description": "the complete .tsx file"}},
                                           "required": ["code"]}}}},
    {"toolSpec": {"name": "run_checks",
                  "description": "Run tsc, eslint, Remotion composition discovery, the forbidden-pattern "
                                 "scan and the render-contract check. Returns PASS or the exact errors.",
                  "inputSchema": {"json": {"type": "object", "properties": {}}}}},
    {"toolSpec": {"name": "set_composition",
                  "description": "Change the registered composition size/fps/duration. Allowed sizes: "
                                 "3840x2160, 2160x3840, 2160x2160, 1080x1080; fps 24/25/30/50/60; "
                                 "duration strictly between 5 and 60 seconds.",
                  "inputSchema": {"json": {"type": "object",
                                           "properties": {"width": {"type": "integer"},
                                                          "height": {"type": "integer"},
                                                          "fps": {"type": "integer"},
                                                          "frames": {"type": "integer"}},
                                           "required": ["width", "height", "fps", "frames"]}}}},
    {"toolSpec": {"name": "finish",
                  "description": "End the session. Only succeeds if the most recent run_checks passed.",
                  "inputSchema": {"json": {"type": "object",
                                           "properties": {"summary": {"type": "string"}},
                                           "required": ["summary"]}}}},
]


@dataclass
class AgentResult:
    ok: bool
    summary: str
    code: str
    dims: tuple[int, int, int, int]
    tokens: int
    steps: int


def _dims(job: dict) -> tuple[int, int, int, int]:
    return int(job["width"]), int(job["height"]), int(job["fps"]), int(job["frames"])


def run_agent(cfg: Config, llm: LLM, job: dict, reason: str, failure: str,
              tokens_used: int) -> AgentResult:
    name = job["component_name"]
    state: dict[str, Any] = {
        "code": job.get("tsx_code") or "",
        "dims": _dims(job),
        "checks_passed": False,
        "summary": "",
        "done": False,
    }
    if state["code"]:
        register.write_component(cfg, name, state["code"], state["dims"])

    def job_view() -> dict:
        w, h, fps, frames = state["dims"]
        return {**job, "width": w, "height": h, "fps": fps, "frames": frames}

    def tool(name_: str, args: dict) -> tuple[str, bool]:
        if name_ == "read_component":
            return state["code"] or "(the component file is empty)", True
        if name_ == "write_component":
            code = str(args.get("code") or "")
            if "export const " + name not in code:
                return f"rejected: the file must export `export const {name}`", False
            state["code"] = code if code.endswith("\n") else code + "\n"
            state["checks_passed"] = False
            register.write_component(cfg, name, state["code"], state["dims"])
            return f"written ({len(state['code'].splitlines())} lines)", True
        if name_ == "run_checks":
            outcome = gates.run_gates(cfg, job_view())
            state["checks_passed"] = outcome.ok
            return ("PASS - all checks succeeded" if outcome.ok else outcome.errors[:6000]), True
        if name_ == "set_composition":
            import render_contract as rc
            try:
                dims = (int(args["width"]), int(args["height"]), int(args["fps"]), int(args["frames"]))
            except (KeyError, TypeError, ValueError):
                return "rejected: width/height/fps/frames must be integers", False
            probe = rc.build_job(output_id=job["id"], account=job["account"], engine="remotion",
                                 composition_id=name, project="", width=dims[0], height=dims[1],
                                 fps=dims[2], frames=dims[3])
            problems = rc.validate_job(probe)
            if problems:
                return "rejected: " + "; ".join(problems), False
            state["dims"] = dims
            state["checks_passed"] = False
            register.write_component(cfg, name, state["code"], dims)
            return f"composition now {dims[0]}x{dims[1]} {dims[2]}fps {dims[3]} frames", True
        if name_ == "finish":
            if not state["checks_passed"]:
                return "rejected: run_checks has not passed since your last change", False
            state["summary"] = str(args.get("summary") or "")
            state["done"] = True
            return "session finished", True
        return f"unknown tool {name_}", False

    w, h, fps, frames = state["dims"]
    opening = (
        f"Job {job['id']}: component `{name}`, composition {w}x{h} at {fps} fps, "
        f"{frames} frames (last frame {frames - 1}).\n\n"
        f"## Failure ({reason})\n{failure[:8000]}\n\n"
        f"## Design spec written by the image analyst (preserve this design)\n"
        f"{(job.get('spec') or '')[:12000]}"
    )
    messages: list[dict] = [{"role": "user", "content": [{"text": opening}]}]
    system = (cfg.prompts_dir / "global_prompt.md").read_text(encoding="utf-8") + "\n" + AGENT_RULES

    tokens = 0
    steps = 0
    while steps < cfg.max_agent_steps and not state["done"]:
        if tokens_used + tokens >= cfg.max_job_tokens:
            raise TokenBudgetExceeded(
                f"job token budget exhausted during repair ({tokens_used + tokens}/{cfg.max_job_tokens})")
        steps += 1
        payload = llm.converse_raw(cfg.fix_model, {
            "system": [{"text": system}],
            "messages": messages,
            "toolConfig": {"tools": TOOLS},
        })
        tokens += converse_tokens(payload)
        message = payload.get("output", {}).get("message", {"role": "assistant", "content": []})
        messages.append(message)
        uses = [block["toolUse"] for block in message.get("content", []) if "toolUse" in block]
        if not uses:
            if payload.get("stopReason") == "end_turn":
                messages.append({"role": "user", "content": [{"text":
                    "Continue using the tools. Call finish once run_checks passes."}]})
            continue
        results = []
        for use in uses:
            text, ok = tool(use["name"], use.get("input") or {})
            log.info("%s: agent step %d %s -> %s", job["id"], steps, use["name"], text.splitlines()[0][:120])
            results.append({"toolResult": {"toolUseId": use["toolUseId"],
                                           "content": [{"text": text}],
                                           "status": "success" if ok else "error"}})
        messages.append({"role": "user", "content": results})

    ok = state["done"] and state["checks_passed"]
    if not ok and state["code"] and not state["checks_passed"]:
        final = gates.run_gates(cfg, job_view())  # maybe fixed but never called finish
        ok = final.ok
    return AgentResult(ok=ok, summary=state["summary"] or ("checks pass" if ok else "agent gave up"),
                       code=state["code"], dims=state["dims"], tokens=tokens, steps=steps)
