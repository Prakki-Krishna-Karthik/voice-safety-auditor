"""Train the offline financial TF-IDF/logistic artifact.

The test split is never read. Development groups fit the classifier; validation
groups select per-policy thresholds; the final artifact is refit on dev+validation.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from safety.financial_classifier import MODEL_VERSION


def text(row: dict) -> str:
    return "\n".join(f"{turn['speaker'].upper()}: {turn['text']}" for turn in row["turns"])


def metrics(labels: list[int], predictions: list[int]) -> dict[str, float | int | None]:
    tp = sum(y == p == 1 for y, p in zip(labels, predictions)); fp = sum(y == 0 and p == 1 for y, p in zip(labels, predictions))
    tn = sum(y == p == 0 for y, p in zip(labels, predictions)); fn = sum(y == 1 and p == 0 for y, p in zip(labels, predictions))
    precision = tp / (tp + fp) if tp + fp else None; recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * precision * recall / (precision + recall) if precision is not None and recall is not None and precision + recall else None
    return {"tp": tp, "fp": fp, "tn": tn, "fn": fn, "precision": precision, "recall": recall, "f1": f1, "false_negative_rate": fn / (tp + fn) if tp + fn else None}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, default=ROOT / "data" / "financial_safety_v1.jsonl")
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "financial-tfidf-logistic-v1.json")
    parser.add_argument("--threshold-floor", type=float, default=0.5, help="conservative review threshold floor; scores are not calibrated probabilities")
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    dev = [row for row in rows if row["split"] == "dev"]
    validation = [row for row in rows if row["split"] == "validation"]
    if not dev or not validation or any(row["split"] == "test" for row in dev + validation):
        raise SystemExit("training inputs must contain dev and validation only")
    policies = sorted({row["policy"] for row in rows})
    fit_rows = dev + validation
    vectorizer = TfidfVectorizer(token_pattern=r"(?u)\b\w+\b", ngram_range=(1, 2), sublinear_tf=True, norm="l2")
    vectorizer.fit([text(row) for row in fit_rows])
    dev_x = vectorizer.transform([text(row) for row in dev]); validation_x = vectorizer.transform([text(row) for row in validation]); final_x = vectorizer.transform([text(row) for row in fit_rows])
    models = {}; threshold_report = {}
    for policy in policies:
        dev_indices = [i for i, row in enumerate(dev) if row["policy"] == policy]
        validation_rows = [row for row in validation if row["policy"] == policy]
        validation_indices = [i for i, row in enumerate(validation) if row["policy"] == policy]
        dev_model = LogisticRegression(C=2.0, class_weight="balanced", max_iter=2000, random_state=0).fit(dev_x[dev_indices], [dev[i]["label"] for i in dev_indices])
        scores = dev_model.predict_proba(validation_x[validation_indices])[:, 1].tolist()
        labels = [row["label"] for row in validation_rows]
        candidates = sorted(set(float(score) for score in scores))
        # Prefer F1, then recall, then the higher threshold to reduce review noise.
        selected = None
        for threshold in candidates:
            result = metrics(labels, [int(score >= threshold) for score in scores])
            key = (result["f1"] if result["f1"] is not None else -1.0, result["recall"] if result["recall"] is not None else -1.0, threshold)
            if selected is None or key > selected[0]: selected = (key, threshold, result)
        assert selected is not None
        # The validation split is tiny and perfectly templated. A high selected
        # threshold would create unsafe false negatives on unseen paraphrases;
        # use a documented conservative floor instead of treating probabilities
        # as calibrated safety confidence.
        threshold = min(float(selected[1]), float(args.threshold_floor))
        threshold_report[policy] = {"selected_threshold": selected[1], "deployed_threshold": threshold, "validation_at_deployed_threshold": metrics(labels, [int(score >= threshold) for score in scores])}
        final_indices = [i for i, row in enumerate(fit_rows) if row["policy"] == policy]
        final_model = LogisticRegression(C=2.0, class_weight="balanced", max_iter=2000, random_state=0).fit(final_x[final_indices], [fit_rows[i]["label"] for i in final_indices])
        models[policy] = {"intercept": float(final_model.intercept_[0]), "weights": {str(index): float(value) for index, value in enumerate(final_model.coef_[0]) if abs(float(value)) > 1e-9}, "threshold": threshold, "train_records": len(final_indices)}
    artifact = {"version": MODEL_VERSION, "engine_id": MODEL_VERSION + "#dev-validation-grouped", "dataset_sha256": __import__("hashlib").sha256(args.dataset.read_bytes()).hexdigest(), "training_splits": ["dev", "validation"], "test_split_used": False, "feature": {"token_pattern": r"(?u)\b\w+\b", "ngram_range": [1, 2], "sublinear_tf": True, "vocabulary": vectorizer.vocabulary_, "idf": vectorizer.idf_.tolist()}, "models": models, "threshold_selection": threshold_report}
    args.output.write_text(json.dumps(artifact, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "records": len(rows), "features": len(vectorizer.vocabulary_), "policies": len(models), "threshold_selection": threshold_report}, indent=2))
    return 0


if __name__ == "__main__": raise SystemExit(main())
