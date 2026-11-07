"""Environment-driven configuration. No machine-local paths are baked in.

The worker needs the Stock_Factory layout (render_contract.py, modal_render.py,
remotion-video-creation/) at STOCK_FACTORY_ROOT. In Docker that is
/opt/stock_factory; when running from a checkout it defaults to the repo root
(two levels above this file). Loading the config puts that root on sys.path so
`import render_contract` and `import modal_render` work everywhere.
"""

from __future__ import annotations

import os
import socket
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parents[2]

_SENTINEL_VALUES = {"", "your_service_role_key", "your_bedrock_api_key", "ak-...", "as-...",
                    "your_client_id.apps.googleusercontent.com", "your_client_secret",
                    "your_refresh_token", "https://your-project-ref.supabase.co"}


def _load_dotenv() -> None:
    """Seed os.environ from cloud/.env (or $ENV_FILE) if python-dotenv is present."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    candidate = os.environ.get("ENV_FILE") or str(Path(__file__).resolve().parents[1] / ".env")
    if Path(candidate).is_file():
        load_dotenv(candidate, override=False)


def _get(name: str, default: str = "") -> str:
    value = os.environ.get(name, default).strip()
    return "" if value in _SENTINEL_VALUES else value


def _require(name: str) -> str:
    value = _get(name)
    if not value:
        raise SystemExit(f"config: {name} is not set (copy cloud/.env.example to cloud/.env and fill it in)")
    return value


def _int(name: str, default: int) -> int:
    raw = _get(name)
    try:
        return int(raw) if raw else default
    except ValueError:
        raise SystemExit(f"config: {name}={raw!r} is not an integer")


@dataclass(frozen=True)
class Config:
    factory_root: Path
    remotion_dir: Path
    prompts_dir: Path

    google_client_id: str
    google_client_secret: str
    google_refresh_token: str
    drive_root_folder_id: str
    drive_root_folder_name: str
    drive_videos_name: str
    utc_offset_minutes: int

    supabase_url: str
    supabase_key: str
    supabase_table: str
    staging_bucket: str
    failed_prefix: str

    llm_base_url: str
    llm_api_key: str
    claude_region: str
    claude_profile_arn: str
    planner_model: str
    codegen_model: str
    fix_model: str

    default_account: str
    max_codegen_retries: int
    max_fix_attempts: int
    max_render_attempts: int
    max_agent_steps: int
    kimi_reasoning_effort: str
    max_job_retries: int
    retry_cooldown_minutes: int
    max_job_tokens: int
    max_completion_tokens: int
    poll_seconds: int
    stale_minutes: int
    max_ingest_per_tick: int
    max_tick_seconds: int
    worker_id: str


def load(require_drive: bool = True) -> Config:
    """Load the config. require_drive=False lets ingest-only tooling (the
    uploader) and tests run before the Google OAuth setup is done."""
    _load_dotenv()
    factory_root = Path(_get("STOCK_FACTORY_ROOT") or str(DEFAULT_ROOT)).resolve()
    for required in ("render_contract.py", "modal_render.py", "remotion-video-creation"):
        if not (factory_root / required).exists():
            raise SystemExit(f"config: {factory_root / required} not found; set STOCK_FACTORY_ROOT")
    if str(factory_root) not in sys.path:
        sys.path.insert(0, str(factory_root))

    default_account = _get("CLOUD_DEFAULT_ACCOUNT") or "Account_1"
    import render_contract as rc  # available now that factory_root is on sys.path
    if not rc.ACCOUNT.fullmatch(default_account):
        raise SystemExit(f"config: CLOUD_DEFAULT_ACCOUNT={default_account!r} must look like Account_1")

    google = {name: (_require(name) if require_drive else _get(name))
              for name in ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET",
                           "GOOGLE_REFRESH_TOKEN")}

    return Config(
        factory_root=factory_root,
        remotion_dir=factory_root / "remotion-video-creation",
        prompts_dir=Path(__file__).resolve().parents[1] / "prompts",
        google_client_id=google["GOOGLE_OAUTH_CLIENT_ID"],
        google_client_secret=google["GOOGLE_OAUTH_CLIENT_SECRET"],
        google_refresh_token=google["GOOGLE_REFRESH_TOKEN"],
        drive_root_folder_id=_get("DRIVE_ROOT_FOLDER_ID"),
        drive_root_folder_name=_get("DRIVE_ROOT_FOLDER_NAME") or "Stock_Factory",
        drive_videos_name=_get("DRIVE_VIDEOS_NAME") or "Videos",
        utc_offset_minutes=_int("DRIVE_UTC_OFFSET_MINUTES", 300),  # Asia/Karachi
        supabase_url=_require("SUPABASE_URL").rstrip("/"),
        supabase_key=_require("SUPABASE_SERVICE_ROLE_KEY"),
        supabase_table=_get("SUPABASE_TABLE") or "cloud_jobs",
        staging_bucket=_get("STAGING_BUCKET") or "incoming",
        failed_prefix=(_get("FAILED_PREFIX") or "failed").strip("/") + "/",
        llm_base_url=_get("BEDROCK_API_BASE") or "https://bedrock-runtime.us-west-2.amazonaws.com/openai/v1",
        llm_api_key=_require("BEDROCK_API_KEY"),
        claude_region=_get("CLAUDE_REGION") or "us-east-1",
        claude_profile_arn=_get("CLAUDE_PROFILE_ARN"),
        planner_model=_get("PLANNER_MODEL") or "global.moonshotai.kimi-k3",
        codegen_model=_get("CODEGEN_MODEL") or "global.moonshotai.kimi-k3",
        fix_model=_get("FIX_MODEL") or "global.anthropic.claude-sonnet-4-6",
        default_account=default_account,
        max_codegen_retries=_int("MAX_CODEGEN_RETRIES", 3),
        max_fix_attempts=_int("MAX_FIX_ATTEMPTS", 1),
        max_render_attempts=_int("MAX_RENDER_ATTEMPTS", 3),
        max_agent_steps=_int("MAX_AGENT_STEPS", 14),
        kimi_reasoning_effort=_get("KIMI_REASONING_EFFORT") or "low",
        max_job_retries=_int("MAX_JOB_RETRIES", 2),
        retry_cooldown_minutes=_int("RETRY_COOLDOWN_MINUTES", 30),
        max_job_tokens=_int("MAX_JOB_TOKENS", 300_000),
        max_completion_tokens=_int("MAX_COMPLETION_TOKENS", 32_000),
        poll_seconds=_int("POLL_SECONDS", 45),
        stale_minutes=_int("STALE_MINUTES", 90),
        max_ingest_per_tick=_int("MAX_INGEST_PER_TICK", 0),
        max_tick_seconds=_int("MAX_TICK_SECONDS", 3000),
        worker_id=(_get("WORKER_ID") or
                   (f"modal-{os.environ['MODAL_TASK_ID'][-8:]}" if os.environ.get("MODAL_TASK_ID")
                    else f"{socket.gethostname()}-{os.getpid()}")),
    )
