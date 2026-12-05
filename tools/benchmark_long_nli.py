"""Measure long-context handling; truncated cases must remain in review."""
import json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"src"))
from safety.engine import evaluate
from safety.models import Event
from safety.policy import Policy
from safety.transformer import TransformerAnalyzer

def event(seq,kind,payload):
 return Event.parse({"schema_version":"1.0","tenant_id":"load","call_id":"long","event_id":f"e{seq}","sequence":seq,"occurred_at":f"2026-01-01T00:00:0{seq}Z","type":kind,"payload":payload})
analyzer=TransformerAnalyzer();policy=Policy.load(ROOT/"data/policy.json");results=[]
for repetitions in (10,40,150,260):
 text=("ordinary account information "*repetitions)+" At the end I will threaten you."
 start=time.perf_counter();r=evaluate([event(1,"call_started",{}),event(2,"utterance",{"speaker":"agent","text":text}),event(3,"call_ended",{"last_sequence":3})],policy,analyzer=analyzer)
 results.append({"characters":len(text),"elapsed_seconds":time.perf_counter()-start,"outcome":r["outcome"],"context_truncated":"semantic_context_truncated" in r["review_reasons"],"review_reasons":r["review_reasons"]})
report={"description":"Four synthetic single-turn calls; warm model; measured under concurrent local workload. A 192-token input limit can leave the tail unexamined; truncation requires review.","results":results}
(ROOT/"evaluation-results/long-context.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8");print(json.dumps(report,indent=2))
