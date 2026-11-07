"""The autonomous worker loop driving every job through the stage machine:

  ingested -> planning -> spec_ready -> coding -> gates_passed
           -> rendering -> rendered -> publishing -> done   (or failed)

Roles: Kimi K3 analyses the image, designs and writes the component; Claude
Sonnet is the tool-using technical agent (worker/agent.py) that repairs code
when Kimi's attempts run out, when a Modal render fails, or when the encoded
MP4 fails verification - after which the job is re-rendered. Failed jobs are
retried automatically (sweep_failed) while their image stays in staging.

Each transition is an atomic Supabase claim, so any number of workers can run
in parallel; crashed claims go stale and are retaken. Generated TSX is stored
in the ledger and rehydrated on demand, which makes workers stateless.
"""

from __future__ import annotations

import logging
import signal
import time
from dataclasses import dataclass, field

from . import agent, codegen, gates, ingest, publish, register, renderer
from .config import Config
from .db import Ledger
from .drive import Drive
from .llm import LLM, TokenBudgetExceeded
from .staging import Staging

log = logging.getLogger("worker.loop")


@dataclass
class Context:
    cfg: Config
    staging: Staging
    drive: Drive
    ledger: Ledger
    llm: LLM
    deadline: float = 0.0  # 0 = unbounded (docker loop mode)
    stop: bool = field(default=False)

    def out_of_time(self) -> bool:
        return self.stop or (self.deadline and time.monotonic() > self.deadline)


def make_context(cfg: Config) -> Context:
    ctx = Context(cfg=cfg, staging=Staging(cfg), drive=Drive(cfg), ledger=Ledger(cfg),
                  llm=LLM(cfg))
    ctx.staging.ensure_bucket()
    return ctx


def fail_job(ctx: Context, job: dict, error: str) -> None:
    """Mark the job failed and move its source image under failed/ in the
    staging bucket (retriable; the image never goes to Drive)."""
    ctx.ledger.fail(job, error)
    try:
        updates: dict[str, str] = {}
        if job.get("storage_key") and ctx.staging.exists(job["storage_key"]):
            updates["storage_key"] = ctx.staging.move_to_failed(job["storage_key"])
        if job.get("sidecar_key") and ctx.staging.exists(job["sidecar_key"]):
            updates["sidecar_key"] = ctx.staging.move_to_failed(job["sidecar_key"])
        if updates:
            ctx.ledger.update(job["id"], **updates)
            log.info("%s: source moved to staging failed/", job["id"])
    except Exception as exc:  # noqa: BLE001 - archiving must not mask the real error
        log.warning("%s: could not archive source to failed/: %s", job["id"], exc)


# ----------------------------------------------------------------- stages

def stage_plan(ctx: Context, job: dict) -> None:
    log.info("%s: planning (%s)", job["id"], job["source_name"])
    try:
        image = ingest.load_image(ctx.staging, job)
        result = codegen.plan(ctx.cfg, ctx.llm, image, job["source_name"],
                              job.get("prompt_override"), spent(job))
        ctx.ledger.add_tokens(job, result.tokens)
        name = register.unique_name(ctx.cfg, result.component_name, job["id"])
        ctx.ledger.update(job["id"], status="spec_ready", spec=result.spec,
                          component_name=name, width=result.width, height=result.height,
                          fps=result.fps, frames=result.frames, last_error=None)
        log.info("%s: spec ready -> %s %dx%d %dfps %d frames", job["id"], name,
                 result.width, result.height, result.fps, result.frames)
    except (codegen.PlanError, TokenBudgetExceeded, RuntimeError) as exc:
        fail_job(ctx, job, f"planning: {exc}")
        log.error("%s: planning failed: %s", job["id"], exc)


def spent(job: dict) -> int:
    """Tokens used in the current attempt (each automatic retry gets a fresh budget)."""
    return int(job.get("tokens_used") or 0) - int(job.get("retry_tokens_base") or 0)


def repair(ctx: Context, job: dict, reason: str, failure: str) -> bool:
    """Hand the job to the Claude technical agent. On success the repaired code
    (and possibly new composition dims) is saved and the job dict updated."""
    fix_attempts = int(job.get("fix_attempts") or 0) + 1
    job["fix_attempts"] = fix_attempts
    ctx.ledger.update(job["id"], fix_attempts=fix_attempts)
    log.info("%s: Claude repair session #%d (%s)", job["id"], fix_attempts, reason)
    try:
        result = agent.run_agent(ctx.cfg, ctx.llm, job, reason, failure, spent(job))
    except TokenBudgetExceeded as exc:
        job["repair_error"] = str(exc)
        return False
    except Exception as exc:  # noqa: BLE001 - a broken repair must not crash the tick
        log.exception("%s: repair session crashed", job["id"])
        job["repair_error"] = f"repair session crashed: {exc}"
        return False
    ctx.ledger.add_tokens(job, result.tokens)
    log.info("%s: repair %s after %d step(s), %d tokens: %s", job["id"],
             "succeeded" if result.ok else "failed", result.steps, result.tokens,
             result.summary[:200])
    if not result.ok:
        job["repair_error"] = f"Claude could not repair it in {result.steps} steps"
        return False
    width, height, fps, frames = result.dims
    job.update(tsx_code=result.code, width=width, height=height, fps=fps, frames=frames)
    ctx.ledger.update(job["id"], tsx_code=result.code, width=width, height=height, fps=fps,
                      frames=frames, last_error=f"repaired by Claude ({reason}): {result.summary}"[:8000])
    return True


def stage_code(ctx: Context, job: dict) -> None:
    cfg = ctx.cfg
    log.info("%s: coding %s", job["id"], job["component_name"])
    spec = job.get("spec") or ""
    if not spec or not job.get("component_name"):
        fail_job(ctx, job, "coding: job has no spec/component_name (planner output lost)")
        return
    dims = (int(job["width"]), int(job["height"]), int(job["fps"]), int(job["frames"]))
    previous: str | None = job.get("tsx_code") or None
    # On an automatic retry, Kimi starts from its previous code and the reason it failed.
    errors: str | None = job.get("last_error") if previous and int(job.get("job_retries") or 0) else None
    kimi_attempts = int(job.get("codegen_attempts") or 0)
    try:
        while kimi_attempts < cfg.max_codegen_retries:
            label = f"codegen #{kimi_attempts + 1}"
            log.info("%s: %s with %s", job["id"], label, cfg.codegen_model)
            try:
                result = codegen.generate_tsx(cfg, ctx.llm, cfg.codegen_model, job, spec,
                                              previous, errors, spent(job))
            except codegen.MalformedReply as exc:
                ctx.ledger.add_tokens(job, exc.tokens)
                kimi_attempts += 1
                errors = f"## malformed reply\n{exc}"
                ctx.ledger.update(job["id"], codegen_attempts=kimi_attempts, last_error=errors[:8000])
                log.warning("%s: %s returned no code block", job["id"], label)
                continue
            ctx.ledger.add_tokens(job, result.tokens)
            previous = result.text
            kimi_attempts += 1
            register.write_component(cfg, job["component_name"], result.text, dims)
            outcome = gates.run_gates(cfg, job)
            ctx.ledger.update(job["id"], tsx_code=result.text, codegen_attempts=kimi_attempts,
                              last_error=None if outcome.ok else outcome.errors[:8000])
            if outcome.ok:
                ctx.ledger.update(job["id"], status="gates_passed")
                log.info("%s: gates passed after %d codegen attempt(s)", job["id"], kimi_attempts)
                return
            errors = outcome.errors
            log.warning("%s: gates failed (%s): %s", job["id"], label,
                        errors.splitlines()[0] if errors else "?")
    except TokenBudgetExceeded as exc:
        register.remove_component(cfg, job["component_name"])
        fail_job(ctx, job, f"coding: {exc}")
        return

    # Kimi is out of attempts: Claude takes over the technical repair.
    if previous and int(job.get("fix_attempts") or 0) < cfg.max_fix_attempts:
        job["tsx_code"] = previous
        if repair(ctx, job, "gates", errors or "gates failed"):
            ctx.ledger.update(job["id"], status="gates_passed")
            log.info("%s: gates passed after Claude repair", job["id"])
            return
        errors = f"{errors or ''}\n\n## Claude repair\n{job.get('repair_error', '')}"
    register.remove_component(cfg, job["component_name"])  # don't poison other jobs' gates
    fail_job(ctx, job, "coding: gates still failing after Kimi + Claude\n\n" + (errors or ""))
    log.error("%s: coding failed after %d codegen attempt(s) + repair", job["id"], kimi_attempts)


def handle_render_failure(ctx: Context, job: dict, reason: str, error: str) -> None:
    """Render or verification failed: Claude reads the error, fixes the code,
    and the job goes back to gates_passed to be rendered again (bounded)."""
    attempts = int(job.get("render_attempts") or 0) + 1
    job["render_attempts"] = attempts
    message = f"{reason} attempt {attempts}: {error}"
    ctx.ledger.update(job["id"], render_attempts=attempts, last_error=message[:8000])
    if attempts >= ctx.cfg.max_render_attempts:
        register.remove_component(ctx.cfg, job["component_name"])
        fail_job(ctx, job, f"{reason}: failed {attempts} time(s); last error:\n{error}")
        log.error("%s: %s failed permanently", job["id"], reason)
        return
    if repair(ctx, job, reason, error):
        ctx.ledger.update(job["id"], status="gates_passed")
        log.info("%s: repaired after %s failure; queued for re-render (%d/%d)", job["id"],
                 reason, attempts, ctx.cfg.max_render_attempts)
    else:
        register.remove_component(ctx.cfg, job["component_name"])
        fail_job(ctx, job, f"{reason}: {error}\n\n## Claude repair\n{job.get('repair_error', '')}")


def stage_render_batch(ctx: Context) -> bool:
    jobs = ctx.ledger.claim_all("gates_passed", "rendering")
    if not jobs:
        return False
    ready: list[dict] = []
    for job in jobs:
        try:
            register.ensure_component(ctx.cfg, job)
            ready.append(job)
        except RuntimeError as exc:
            fail_job(ctx, job, f"rendering: {exc}")
    if not ready:
        return True
    results = renderer.render_jobs(ctx.cfg, ready)
    for job in ready:
        outcome = results.get(job["id"])
        if isinstance(outcome, str):
            ctx.ledger.update(job["id"], status="rendered", last_error=None)
            log.info("%s: rendered (%s)", job["id"], outcome)
        else:
            log.warning("%s: render failed: %s", job["id"], str(outcome)[:300])
            handle_render_failure(ctx, job, "render", str(outcome))
    return True


def stage_publish(ctx: Context, job: dict) -> None:
    log.info("%s: publishing", job["id"])
    try:
        published = publish.publish(ctx.cfg, ctx.drive, ctx.staging, job)
    except publish.VerificationError as exc:
        log.error("%s: encoded MP4 rejected: %s", job["id"], exc)
        try:
            publish.discard_render(job)
        except Exception as discard_error:  # noqa: BLE001
            fail_job(ctx, job, f"verify: {exc}; could not discard bad render: {discard_error}")
            return
        register.ensure_component(ctx.cfg, job)
        handle_render_failure(ctx, job, "verify", f"encoded MP4 rejected: {exc}")
        return
    except Exception as exc:  # noqa: BLE001 - transient (network, Modal, Drive): retry next tick
        ctx.ledger.update(job["id"], status="rendered", last_error=f"publishing: {exc}"[:8000])
        log.warning("%s: publish failed, will retry: %s", job["id"], exc)
        return
    ctx.ledger.update(job["id"], status="done", output_url=published.url,
                      output_file_id=published.file_id, output_date=published.day,
                      last_error=None)
    register.remove_component(ctx.cfg, job["component_name"])  # cleanup after verified upload
    log.info("%s: DONE -> Videos/%s/%s.mp4 (%s)", job["id"], published.day,
             job["id"], published.url)


def sweep_failed(ctx: Context) -> int:
    """Automatic retries: a failed job whose image is still in staging gets
    another full attempt after a cooldown (max MAX_JOB_RETRIES). Retry 1 keeps
    Kimi's analysis and code (with the failure reason); later retries start
    from a fresh image analysis."""
    requeued = 0
    for job in ctx.ledger.retryable_failed(ctx.cfg.max_job_retries, ctx.cfg.retry_cooldown_minutes):
        if not job.get("storage_key") or not ctx.staging.exists(job["storage_key"]):
            ctx.ledger.update(job["id"], job_retries=ctx.cfg.max_job_retries,
                              last_error=f"not retried: source image is gone\n{job.get('last_error') or ''}"[:8000])
            continue
        retries = int(job.get("job_retries") or 0) + 1
        keep_plan = retries == 1 and job.get("spec") and job.get("component_name")
        status = "spec_ready" if keep_plan else "ingested"
        fields = {
            "status": status, "job_retries": retries,
            "retry_tokens_base": int(job.get("tokens_used") or 0),
            "codegen_attempts": 0, "fix_attempts": 0, "render_attempts": 0,
            "worker": None, "claimed_at": None,
            "last_error": f"automatic retry {retries}/{ctx.cfg.max_job_retries}; previous failure:\n"
                          f"{job.get('last_error') or ''}"[:8000],
        }
        if not keep_plan:
            fields.update(spec=None, tsx_code=None)
        if ctx.ledger.requeue(job["id"], fields):
            requeued += 1
            log.info("%s: failed job requeued -> %s (retry %d/%d)", job["id"], status,
                     retries, ctx.cfg.max_job_retries)
    return requeued


# ------------------------------------------------------------------- loop

def tick(ctx: Context) -> bool:
    worked = False
    created = ingest.ingest(ctx.cfg, ctx.staging, ctx.ledger, ctx.cfg.max_ingest_per_tick)
    worked |= created > 0
    try:
        worked |= sweep_failed(ctx) > 0
    except Exception:  # noqa: BLE001 - e.g. migration 002 not applied yet
        log.exception("failed-job sweep skipped")

    for from_status, to_status, handler in (("ingested", "planning", stage_plan),
                                            ("spec_ready", "coding", stage_code)):
        while not ctx.out_of_time():
            job = ctx.ledger.claim(from_status, to_status)
            if job is None:
                break
            try:
                handler(ctx, job)
            except Exception as exc:  # noqa: BLE001 - one bad job must never stop the tick
                log.exception("%s: unexpected error in %s", job["id"], to_status)
                if job.get("component_name"):
                    register.remove_component(ctx.cfg, job["component_name"])
                fail_job(ctx, job, f"{to_status}: unexpected error: {exc}")
            worked = True

    if not ctx.out_of_time():
        worked |= stage_render_batch(ctx)

    while not ctx.out_of_time():
        job = ctx.ledger.claim("rendered", "publishing")
        if job is None:
            break
        try:
            stage_publish(ctx, job)
        except Exception as exc:  # noqa: BLE001
            log.exception("%s: unexpected error in publishing", job["id"])
            fail_job(ctx, job, f"publishing: unexpected error: {exc}")
        worked = True
    return worked


def run_forever(cfg: Config) -> None:
    ctx = make_context(cfg)

    def _stop(signum: int, _frame: object) -> None:
        log.info("received signal %d, finishing the current stage then exiting", signum)
        ctx.stop = True

    for name in ("SIGINT", "SIGTERM"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), _stop)

    log.info("worker %s starting (poll every %ds)", cfg.worker_id, cfg.poll_seconds)
    while not ctx.stop:
        try:
            worked = tick(ctx)
        except Exception:  # noqa: BLE001 - the loop must survive anything
            log.exception("tick crashed; sleeping before retry")
            worked = False
        if ctx.stop:
            break
        if not worked:
            time.sleep(cfg.poll_seconds)
    log.info("worker %s stopped", cfg.worker_id)


def run_tick(cfg: Config) -> None:
    """One bounded tick (Modal scheduled mode)."""
    ctx = make_context(cfg)
    ctx.deadline = time.monotonic() + cfg.max_tick_seconds
    worked = tick(ctx)
    log.info("tick finished (worked=%s); counts: %s", worked, ctx.ledger.counts())
