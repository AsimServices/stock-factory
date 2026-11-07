"""Modal deployment of the cloud worker - same Docker image, same code.

From the Stock_Factory root:

    uvx modal secret create stock-factory-cloud --from-dotenv cloud/.env --force
    uvx modal deploy cloud/modal_app.py        # 24/7: a worker tick every 5 min
    uvx modal run cloud/modal_app.py           # or: run one tick right now

Ticks are safe to overlap: every stage transition is an atomic Supabase claim
and each container has its own filesystem, so up to MAX_CONTAINERS ticks work
on different jobs in parallel (raise it for more throughput).

The secret carries MODAL_TOKEN_ID/SECRET so the nested render app
(modal_render.py) is started with the workspace user's token.

Pause:  uvx modal app stop stock-factory-cloud-worker   (redeploy to resume)
"""

from __future__ import annotations

from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parents[1]
TICK_EVERY_MINUTES = 5
MAX_CONTAINERS = 4

image = modal.Image.from_dockerfile(
    ROOT / "cloud" / "Dockerfile",
    context_dir=ROOT,
)

app = modal.App("stock-factory-cloud-worker")


@app.function(
    image=image,
    secrets=[modal.Secret.from_name("stock-factory-cloud")],
    schedule=modal.Period(minutes=TICK_EVERY_MINUTES),
    timeout=60 * 60 * 2,
    cpu=1.0,  # tsc/eslint + API calls; rendering itself runs in modal_render.py (4 CPU)
    memory=4096,
    max_containers=MAX_CONTAINERS,
)
def worker_tick() -> None:
    import logging

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    logging.getLogger("botocore").setLevel(logging.WARNING)

    from worker import config, loop  # PYTHONPATH=/opt/stock_factory/cloud (Dockerfile)

    loop.run_tick(config.load())


@app.local_entrypoint()
def main() -> None:
    """`uvx modal run cloud/modal_app.py` - run one tick now, without deploying."""
    worker_tick.remote()
