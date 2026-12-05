"""Run bounded PostgreSQL audit workers: python -m safety_worker."""
from __future__ import annotations

import argparse
import logging
import os
import time
from pathlib import Path

from safety.policy import Policy
from safety.postgres_store import PostgresStore
from safety.queue import PostgresJobQueue, run_once
from voiceguard_api.logging_config import configure


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", default=os.getenv("VOICEGUARD_DATABASE_URL"))
    parser.add_argument("--policy", default="data/policy.json")
    parser.add_argument("--poll-seconds", type=float, default=1.0)
    args = parser.parse_args()
    if not args.dsn:
        parser.error("--dsn or VOICEGUARD_DATABASE_URL is required")
    configure()
    logging.getLogger("voiceguard.worker").info('{"action":"worker_start"}')
    store = PostgresStore(args.dsn, Policy.load(Path(args.policy)))
    queue = PostgresJobQueue(args.dsn)
    worker_id = f"voiceguard-worker-{os.getpid()}"
    while True:
        if not run_once(queue, store, worker_id=worker_id):
            time.sleep(max(0.05, args.poll_seconds))


if __name__ == "__main__":
    main()
