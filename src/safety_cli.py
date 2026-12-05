"""Local JSONL demo: a durable audit with structured, transcript-free logs."""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from safety.batch import ingest_batch
from safety.policy import Policy
from safety.store import AuditStore


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path, help="JSON Lines: one event per line")
    parser.add_argument("--db", type=Path, default=Path("audit.sqlite3"))
    parser.add_argument("--policy", type=Path, default=Path("data/policy.json"))
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--show-report", nargs=2, metavar=("TENANT", "CALL"), help="print the final report for one call")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    try:
        policy = Policy.load(args.policy)
        store = AuditStore(args.db, policy)
        # Invalid JSON lines are reported and cause nonzero exit; identity is unknown,
        # so no call can be associated with them or falsely marked as resolved.
        def read_events():
            with args.input.open(encoding="utf-8") as stream:
                for line in stream:
                    yield json.loads(line)
        had_error = False
        for result in ingest_batch(store, read_events(), workers=args.workers):
            print(json.dumps({"ingestion": result}))
            had_error = had_error or result["outcome"] in {"invalid", "conflict"}
        if args.show_report:
            report = store.get_report(*args.show_report)
            print(json.dumps({"report": report}))
            had_error = had_error or report is None
        return 2 if had_error else 0
    except (OSError, ValueError) as exc:
        print(json.dumps({"action": "run", "outcome": "error", "error_type": type(exc).__name__}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
