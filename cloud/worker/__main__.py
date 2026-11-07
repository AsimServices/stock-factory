"""Entry point: `python -m worker` (loop) or `python -m worker --once`."""

from __future__ import annotations

import argparse
import logging


def main() -> None:
    parser = argparse.ArgumentParser(description="Stock Factory cloud worker")
    parser.add_argument("--once", action="store_true",
                        help="run a single bounded tick and exit (Modal scheduled mode)")
    parser.add_argument("--loop", action="store_true", help="run forever (default)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    logging.getLogger("botocore").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    from . import config, loop
    cfg = config.load()
    if args.once:
        loop.run_tick(cfg)
    else:
        loop.run_forever(cfg)


if __name__ == "__main__":
    main()
