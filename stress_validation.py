"""Measure bounded synthetic burst and long-call costs on local SQLite."""
import argparse
import json
import platform
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"src"))
from safety.store import AuditStore
from safety.policy import Policy
from perf_benchmark import peak_rss_bytes, percentile

parser=argparse.ArgumentParser();parser.add_argument("--db",type=Path,required=True);parser.add_argument("--output",type=Path,required=True);args=parser.parse_args()
if args.db.exists():parser.error("database already exists")
store=AuditStore(args.db,Policy.load(ROOT/"data/policy.json"))
def event(call,seq,kind,payload):
    stamp=(datetime(2026,1,1,tzinfo=timezone.utc)+timedelta(seconds=seq)).isoformat().replace("+00:00","Z")
    return {"schema_version":"1.0","tenant_id":"stress","call_id":call,"event_id":f"{call}-{seq}","sequence":seq,"occurred_at":stamp,"type":kind,"payload":payload}
def short(i):
    call=f"burst-{i}";start=time.perf_counter()
    results=[store.ingest(event(call,1,"call_started",{})),store.ingest(event(call,2,"call_ended",{"last_sequence":2}))]
    return (time.perf_counter()-start)*1000,all(r["outcome"]=="accepted" for r in results)
start=time.perf_counter()
with ThreadPoolExecutor(max_workers=16) as pool: burst=list(pool.map(short,range(128)))
elapsed=time.perf_counter()-start
long=[]
for count in (10,50,100):
    call=f"long-{count}";start=time.perf_counter();outcomes=[]
    outcomes.append(store.ingest(event(call,1,"call_started",{}))["outcome"])
    for seq in range(2,count):outcomes.append(store.ingest(event(call,seq,"utterance",{"speaker":"agent","text":"I can explain the account details."}))["outcome"])
    outcomes.append(store.ingest(event(call,count,"call_ended",{"last_sequence":count}))["outcome"])
    long.append({"events":count,"elapsed_seconds":time.perf_counter()-start,"errors":sum(x!="accepted" for x in outcomes),"outcome":store.get_report("stress",call)["outcome"]})
lat=[x[0] for x in burst]
report={"environment":{"python":platform.python_version(),"os":platform.platform()},"burst":{"calls":128,"workers":16,"submission":"all tasks submitted at once to ThreadPoolExecutor; no production ingress queue","seconds":elapsed,"calls_per_second":len(burst)/elapsed,"p50_ms":percentile(lat,50),"p95_ms":percentile(lat,95),"p99_ms":percentile(lat,99),"errors":sum(not x[1] for x in burst)},"long_calls":long,"peak_process_working_set_bytes":peak_rss_bytes(),"limitations":"Closed-loop local experiment, worker-pool queue is not bounded, timed concurrently with the 100,000-call benchmark; not an isolated peak capacity or 1,000,000-call measurement."}
args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8");print(json.dumps(report,indent=2))
