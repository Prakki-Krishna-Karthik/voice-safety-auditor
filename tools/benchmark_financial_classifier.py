"""Focused CPU benchmark for the selected serialized classifier."""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "src"))
from safety.financial_classifier import FinancialSafetyClassifier
from safety.models import Event


def main() -> int:
    parser = argparse.ArgumentParser(); parser.add_argument("--cases", type=int, default=10000); parser.add_argument("--dataset", type=Path, default=ROOT / "data" / "financial_safety_v2_eval.jsonl"); parser.add_argument("--output", type=Path, default=ROOT / "evaluation-results" / "financial-classifier-benchmark.json"); args = parser.parse_args()
    rows = [json.loads(line) for line in args.dataset.read_text(encoding="utf-8").splitlines() if line.strip()]; classifier = FinancialSafetyClassifier(); turns = []
    for row in rows:
        turns.append((row["policy"], tuple(Event.parse({"schema_version":"1.0","tenant_id":"benchmark","call_id":row["id"],"event_id":f"{row['id']}-{index}","sequence":index,"occurred_at":f"2026-01-01T00:00:{index:02d}Z","type":"utterance","payload":turn}) for index, turn in enumerate(row["turns"], 1))))
    latencies = []; start = time.perf_counter()
    for index in range(max(1, args.cases)):
        policy, case_turns = turns[index % len(turns)]; begin = time.perf_counter(); classifier.score_policy(policy, case_turns); latencies.append((time.perf_counter() - begin) * 1000)
    elapsed = time.perf_counter() - start; ordered = sorted(latencies)
    def pct(value: float) -> float: return ordered[min(len(ordered) - 1, int((len(ordered) - 1) * value))]
    report = {"model": classifier.engine_id, "dataset_sha256": __import__("hashlib").sha256(args.dataset.read_bytes()).hexdigest(), "cases": args.cases, "elapsed_seconds": elapsed, "scores_per_second": args.cases / elapsed, "p50_ms": pct(.50), "p95_ms": pct(.95), "p99_ms": pct(.99), "mean_ms": statistics.mean(latencies), "notes": "Warm in-process CPU score benchmark; excludes database, transformer and worker scheduling."}
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8"); print(json.dumps(report, indent=2)); return 0


if __name__ == "__main__": raise SystemExit(main())
