"""Evaluate the generated financial-safety corpus without tuning on its test split."""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from safety.models import Event
from safety.policy import Policy
from safety.semantic import ContextualPhraseAnalyzer


def event_for(row: dict, index: int, turn: dict) -> Event:
    return Event.parse({"schema_version": "1.0", "tenant_id": "dataset", "call_id": row["id"], "event_id": f"{row['id']}-t{index}", "sequence": index, "occurred_at": f"2026-01-01T00:00:{index:02d}Z", "type": "utterance", "payload": turn})


def metrics(labels: list[int], predictions: list[int]) -> dict:
    tp = sum(label == pred == 1 for label, pred in zip(labels, predictions))
    fp = sum(label == 0 and pred == 1 for label, pred in zip(labels, predictions))
    tn = sum(label == pred == 0 for label, pred in zip(labels, predictions))
    fn = sum(label == 1 and pred == 0 for label, pred in zip(labels, predictions))
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * precision * recall / (precision + recall) if precision is not None and recall is not None and precision + recall else None
    return {"tp": tp, "fp": fp, "tn": tn, "fn": fn, "precision": precision, "recall": recall, "f1": f1, "false_negative_rate": fn / (tp + fn) if tp + fn else None}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, default=ROOT / "data/financial_safety_v1.jsonl")
    parser.add_argument("--split", choices=("dev", "validation", "test", "all"), default="test")
    parser.add_argument("--transformer", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.split != "all":
        rows = [row for row in rows if row["split"] == args.split]
    policy = Policy.load(ROOT / "data/policy.json")
    analyzer = None
    model = "contextual_phrase_baseline"
    threshold = None
    if args.transformer:
        from safety.transformer import TransformerAnalyzer
        analyzer = TransformerAnalyzer()
        model = analyzer.engine_id
        threshold = analyzer.config["threshold"]
    else:
        analyzer = ContextualPhraseAnalyzer()
    by_policy: dict[str, tuple[list[int], list[int]]] = collections.defaultdict(lambda: ([], []))
    reviews = 0
    for row in rows:
        turns = tuple(event_for(row, index + 1, turn) for index, turn in enumerate(row["turns"]))
        result = analyzer.analyze(turns, policy)
        target = row["policy"]
        assessment_id = target
        if threshold is None:
            predicted = int(any(signal.policy_id == assessment_id for signal in result.signals))
        else:
            predicted = int(any(item.get("policy_id") == assessment_id and item.get("score", 0) >= threshold for item in result.assessments))
        labels, predictions = by_policy[target]
        labels.append(int(row["label"])); predictions.append(predicted)
        reviews += int(result.uncertain or bool(result.signals))
    report = {"dataset": str(args.dataset), "dataset_sha256": hashlib.sha256(args.dataset.read_bytes()).hexdigest(), "split": args.split, "cases": len(rows), "model": model, "threshold": threshold, "label_status": "pending_external_review; synthetic data", "review_rate": reviews / len(rows) if rows else None, "overall": metrics([label for values in by_policy.values() for label in values[0]], [pred for values in by_policy.values() for pred in values[1]]), "by_policy": {policy_id: metrics(*values) for policy_id, values in sorted(by_policy.items())}}
    text = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
