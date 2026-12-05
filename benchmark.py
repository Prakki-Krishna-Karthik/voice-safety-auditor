import argparse
import platform
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from auditor import audit_batch

parser = argparse.ArgumentParser()
parser.add_argument("--calls", type=int, default=100000)
args = parser.parse_args()
if args.calls <= 0:
    parser.error("--calls must be positive")
events = [{"type":"utterance", "speaker":"agent", "text":"Hello, may I discuss your account?"}, {"type":"consent", "granted":True}, {"type":"sensitive_action"}]
calls = [{"call_id":str(i), "events":events} for i in range(args.calls)]
start = time.perf_counter()
results = audit_batch(calls)
elapsed = time.perf_counter() - start
assert len(results) == args.calls and all(r["status"] == "no_findings" for r in results)
print(f"Python: {platform.python_version()}; platform: {platform.platform()}")
print(f"Synthetic calls: {args.calls}; events per call: {len(events)}; sequential in-memory evaluation")
print(f"Elapsed: {elapsed:.3f}s; throughput: {args.calls / elapsed:.0f} calls/s")
