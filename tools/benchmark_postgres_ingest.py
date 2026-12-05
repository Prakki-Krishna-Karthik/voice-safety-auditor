"""Reproducible focused PostgreSQL ingestion benchmark.

This measures direct PostgresStore transactions, not API or worker throughput.
It creates synthetic rows and removes them after measurement.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from safety.policy import Policy
from safety.postgres_store import PostgresStore


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int((len(ordered) - 1) * fraction))]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--calls", type=int, default=200)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--output", type=Path, default=ROOT / "evaluation-results" / "postgres-ingest-final.json")
    args = parser.parse_args()
    dsn = os.environ.get("VOICEGUARD_TEST_POSTGRES_DSN")
    if not dsn:
        raise SystemExit("VOICEGUARD_TEST_POSTGRES_DSN is required")
    if args.calls <= 0 or args.workers <= 0:
        raise SystemExit("calls and workers must be positive")

    store = PostgresStore(dsn, Policy.load(ROOT / "data" / "policy.json"))
    tenant = "benchmark-postgres"
    calls = [f"ingest-{uuid4().hex}" for _ in range(args.calls)]
    events = [
        {
            "schema_version": "1.0", "tenant_id": tenant, "call_id": call,
            "event_id": f"{call}-e1", "sequence": 1,
            "occurred_at": "2026-01-01T00:00:00Z", "type": "call_started", "payload": {},
        }
        for call in calls
    ]

    def submit(event):
        begin = time.perf_counter()
        result = store.ingest(event)
        return result["outcome"], (time.perf_counter() - begin) * 1000

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(submit, events))
    elapsed = time.perf_counter() - started

    retry_event = events[0]
    retry_begin = time.perf_counter()
    with ThreadPoolExecutor(max_workers=min(16, args.workers * 2)) as pool:
        retry_results = list(pool.map(lambda _: submit(retry_event), range(16)))
    retry_elapsed = time.perf_counter() - retry_begin
    latencies = [item[1] for item in results]
    duplicate_latencies = [item[1] for item in retry_results]

    report = {
        "workload": {"calls": args.calls, "workers": args.workers, "event_type": "call_started", "source": "direct PostgresStore.ingest"},
        "environment": {"python": platform.python_version(), "os": platform.platform(), "processor": platform.processor()},
        "measurement": {
            "elapsed_seconds": elapsed, "events_per_second": args.calls / elapsed,
            "p50_ms": percentile(latencies, .50), "p95_ms": percentile(latencies, .95), "p99_ms": percentile(latencies, .99),
            "duplicate_elapsed_seconds": retry_elapsed, "duplicate_p95_ms": percentile(duplicate_latencies, .95),
        },
        "quality": {"accepted": sum(outcome == "accepted" for outcome, _ in results), "errors": sum(outcome not in {"accepted", "duplicate"} for outcome, _ in results), "duplicate_retries": len(retry_results), "duplicate_results": sum(outcome == "duplicate" for outcome, _ in retry_results)},
        "notes": "Synthetic direct database transaction benchmark; excludes API validation, queue scheduling, worker audit processing and PostgreSQL initialization.",
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))

    with store._connect() as db:
        db.execute("DELETE FROM audit_jobs WHERE tenant_id=%s", (tenant,))
        db.execute("DELETE FROM review_tasks WHERE tenant_id=%s", (tenant,))
        db.execute("DELETE FROM events WHERE tenant_id=%s", (tenant,))
        db.execute("DELETE FROM calls WHERE tenant_id=%s", (tenant,))
        db.commit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
