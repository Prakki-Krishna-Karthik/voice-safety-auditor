"""One-command offline end-to-end sample; no persistent state or paid services."""
import json
import sys
import tempfile
import time
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"src"))
from safety.policy import Policy
from safety.store import AuditStore

start=time.perf_counter()
with tempfile.TemporaryDirectory() as tmp:
    store=AuditStore(Path(tmp)/"demo.sqlite",Policy.load(ROOT/"data/policy.json"))
    for line in (ROOT/"data/sample_events.jsonl").read_text(encoding="utf-8").splitlines():
        result=store.ingest(json.loads(line))
        if result["outcome"]!="accepted":raise RuntimeError("sample ingestion failed")
    report=store.get_report("demo","call-1")
    assert report and report["outcome"]=="VIOLATION"
    print(json.dumps({"elapsed_seconds":round(time.perf_counter()-start,4),"report":report},indent=2))
