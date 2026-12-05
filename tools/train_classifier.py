"""Train only on the upstream train split; no test data is read here."""
import json
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from safety.classifier import train
rows=[json.loads(x) for x in (ROOT/"data/deepset-train.jsonl").read_text(encoding="utf-8").splitlines()]
model=train(rows)
(ROOT/"data/injection-model.json").write_bytes((json.dumps(model,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode("utf-8"))
print("training examples",len(rows),"features",len(model["weights"]))
