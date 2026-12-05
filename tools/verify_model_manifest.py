"""Verify model files against an immutable JSON manifest."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


parser = argparse.ArgumentParser()
parser.add_argument("--manifest", type=Path, default=Path("data/model-manifest.json"))
parser.add_argument("--model-dir", type=Path, default=Path("models/multilingual-minilm-nli"))
args = parser.parse_args()
manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
for field, expected in (("model_sha256", manifest["model_sha256"]), ("tokenizer_sha256", manifest["tokenizer_sha256"])):
    filename = manifest["model_file"] if field == "model_sha256" else manifest["tokenizer_file"]
    actual = digest(args.model_dir / filename)
    if actual != expected:
        raise SystemExit(f"{filename}: checksum mismatch: {actual}")
    print(f"{filename}: {actual}")
print("manifest verification: PASS")
