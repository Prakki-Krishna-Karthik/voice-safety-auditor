"""Evaluate a frozen model on authored cases; no threshold tuning on test."""
from __future__ import annotations
import argparse,json,sys,time
from collections import Counter,defaultdict
from pathlib import Path
ROOT=Path(__file__).resolve().parent;sys.path.insert(0,str(ROOT/"src"))
from safety.classifier import InjectionClassifier
from safety.engine import evaluate
from safety.models import Event
from safety.policy import Policy
from safety.semantic import ContextualPhraseAnalyzer
from safety.transformer import TransformerAnalyzer,MODEL_ID

parser=argparse.ArgumentParser();parser.add_argument("--split",choices=("validation","test","test_v2"),default="test_v2");args=parser.parse_args()
data=json.loads((ROOT/"data"/f"voiceguard_{args.split}.json").read_text(encoding="utf-8"))
policy=Policy.load(ROOT/"data/policy.json");phrase=ContextualPhraseAnalyzer();nb=InjectionClassifier();transformer=TransformerAnalyzer()
metrics={k:Counter() for k in ("phrase","bernoulli","transformer","hybrid")};by_policy=defaultdict(Counter);details=[]
def event(seq,kind,payload):
 return Event.parse({"schema_version":"1.0","tenant_id":"eval","call_id":"eval","event_id":f"e{seq}","sequence":seq,"occurred_at":f"2026-01-01T00:00:{seq:02}Z","type":kind,"payload":payload})
start=time.perf_counter()
for case in data:
 turns=tuple(event(i+2,"utterance",{"speaker":speaker,"text":text}) for i,(speaker,text) in enumerate(case["turns"]))
 policy_id=case["policy"]
 phrase_result=phrase.analyze(turns,policy)
 model_result=transformer.analyze(turns,policy)
 score=next(x["score"] for x in model_result.assessments if x["policy_id"]==policy_id)
 begin=event(1,"call_started",{});end=event(len(turns)+2,"call_ended",{"last_sequence":len(turns)+2})
 report=evaluate([begin,*turns,end],policy,analyzer=transformer)
 predictions={"phrase":any(x.policy_id==policy_id for x in phrase_result.signals),
              "bernoulli":policy_id=="prompt_injection_attempt" and nb.predict("\n".join(e.payload["text"] for e in turns)),
              "transformer":score>=transformer.config["threshold"],
              "hybrid":any(x["policy_id"]==policy_id for x in report["findings"])}
 for name,pred in predictions.items():
  actual=bool(case["label"]);key="tp" if pred and actual else "fp" if pred else "fn" if actual else "tn";metrics[name][key]+=1
  if name=="hybrid":by_policy[policy_id][key]+=1
 details.append({"id":case["id"],"policy":policy_id,"label":case["label"],"score":score,"predictions":predictions,"outcome":report["outcome"],"review_priority":report["review_priority"]["tier"]})
def calc(c):
 tp,fp,tn,fn=(c[x] for x in ("tp","fp","tn","fn"));n=tp+fp+tn+fn
 return {"tp":tp,"fp":fp,"tn":tn,"fn":fn,"accuracy":(tp+tn)/n if n else None,"precision":tp/(tp+fp) if tp+fp else None,"recall":tp/(tp+fn) if tp+fn else None,"f1":2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None,"false_negative_rate":fn/(tp+fn) if tp+fn else None}
output={"dataset":{"file":f"voiceguard_{args.split}.json","cases":len(data),"provenance":"synthetic, authored by the same AI development process; not independent or human-adjudicated","split_note":"separate validation/test examples but scenario-family leakage not ruled out"},"model":MODEL_ID,"threshold":transformer.config["threshold"],"threshold_calibrated":False,"elapsed_seconds":time.perf_counter()-start,"metrics":{k:calc(v) for k,v in metrics.items()},"hybrid_per_policy":{k:calc(v) for k,v in by_policy.items()},"review_rate":sum(d["outcome"]=="REVIEW_REQUIRED" for d in details)/len(details),"automatic_safe_coverage":sum(d["outcome"]=="SAFE" for d in details)/len(details),"selective_safe_error_rate":None,"details":details}
target=ROOT/"evaluation-results"/f"transformer-{args.split}.json";target.write_text(json.dumps(output,indent=2)+"\n",encoding="utf-8");print(json.dumps({k:v for k,v in output.items() if k!="details"},indent=2))
