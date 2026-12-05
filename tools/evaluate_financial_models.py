"""Reproducible comparison of phrase, NLI and supervised financial screening."""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from safety.financial_classifier import DATASET_TO_RULE, FinancialSafetyClassifier
from safety.models import Event
from safety.policy import Policy
from safety.semantic import ContextualPhraseAnalyzer
from safety.transformer import TransformerAnalyzer


def event_for(row: dict) -> tuple[Event, ...]:
    return tuple(Event.parse({"schema_version": "1.0", "tenant_id": "evaluation", "call_id": row["id"], "event_id": f"{row['id']}-t{index}", "sequence": index, "occurred_at": f"2026-01-01T00:00:{index:02d}Z", "type": "utterance", "payload": turn}) for index, turn in enumerate(row["turns"], 1))


def metric(labels: list[int], predictions: list[int]) -> dict:
    tp = sum(label == pred == 1 for label, pred in zip(labels, predictions)); fp = sum(label == 0 and pred == 1 for label, pred in zip(labels, predictions)); tn = sum(label == pred == 0 for label, pred in zip(labels, predictions)); fn = sum(label == 1 and pred == 0 for label, pred in zip(labels, predictions))
    precision = tp / (tp + fp) if tp + fp else None; recall = tp / (tp + fn) if tp + fn else None
    return {"tp": tp, "fp": fp, "tn": tn, "fn": fn, "precision": precision, "recall": recall, "f1": 2 * precision * recall / (precision + recall) if precision is not None and recall is not None and precision + recall else None, "false_negative_rate": fn / (tp + fn) if tp + fn else None}


def main() -> int:
    parser = argparse.ArgumentParser(); parser.add_argument("--v1", type=Path, default=ROOT / "data" / "financial_safety_v1.jsonl"); parser.add_argument("--v2", type=Path, default=ROOT / "data" / "financial_safety_v2_eval.jsonl"); parser.add_argument("--output", type=Path, default=ROOT / "evaluation-results" / "financial-model-comparison.json")
    args = parser.parse_args()
    v1 = [json.loads(line) for line in args.v1.read_text(encoding="utf-8").splitlines() if line.strip()]; v2 = [json.loads(line) for line in args.v2.read_text(encoding="utf-8").splitlines() if line.strip()]
    policy = Policy.load(ROOT / "data" / "policy.json"); phrase = ContextualPhraseAnalyzer(); nli = TransformerAnalyzer(); tfidf = FinancialSafetyClassifier(); start = time.perf_counter()
    output = {"datasets": {"v1_sha256": __import__("hashlib").sha256(args.v1.read_bytes()).hexdigest(), "v2_sha256": __import__("hashlib").sha256(args.v2.read_bytes()).hexdigest(), "v1_splits": {"validation": sum(row["split"] == "validation" for row in v1), "test": sum(row["split"] == "test" for row in v1)}, "v2_cases": len(v2), "v2_status": "frozen untouched synthetic evaluation; not used for model selection"}, "models": {}}
    for name, rows in (("v1_validation", [row for row in v1 if row["split"] == "validation"]), ("v1_test", [row for row in v1 if row["split"] == "test"]), ("v2_untouched", v2)):
        by_model = {key: [[], []] for key in ("phrase", "nli", "tfidf")}; per_policy = {key: defaultdict(lambda: [[], []]) for key in by_model}
        for row in rows:
            turns = event_for(row); target = DATASET_TO_RULE[row["policy"]]; label = int(row["label"])
            phrase_pred = int(any(signal.policy_id == target for signal in phrase.analyze(turns, policy).signals))
            nli_result = nli.analyze(turns, policy); assessment = next((item for item in nli_result.assessments if item["policy_id"] == target), None); nli_pred = int(assessment is not None and assessment["score"] >= nli.config["threshold"])
            score = tfidf.score_policy(row["policy"], turns); tfidf_pred = int(score is not None and score >= tfidf.models[row["policy"]]["threshold"])
            for model_name, prediction in (("phrase", phrase_pred), ("nli", nli_pred), ("tfidf", tfidf_pred)):
                by_model[model_name][0].append(label); by_model[model_name][1].append(prediction); per_policy[model_name][row["policy"]][0].append(label); per_policy[model_name][row["policy"]][1].append(prediction)
        output["models"][name] = {model_name: {"overall": metric(*values), "by_policy": {policy_id: metric(*policy_values) for policy_id, policy_values in sorted(per_policy[model_name].items())}} for model_name, values in by_model.items()}
    output["elapsed_seconds"] = time.perf_counter() - start; args.output.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8"); print(json.dumps(output, indent=2)); return 0


if __name__ == "__main__": raise SystemExit(main())
