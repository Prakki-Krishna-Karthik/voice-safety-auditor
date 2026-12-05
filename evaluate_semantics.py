"""Evaluate the untouched upstream test split; no threshold fitting on test."""
import hashlib
import json
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"src"))
from safety.classifier import InjectionClassifier
from safety.models import Event
from safety.policy import Policy
from safety.semantic import ContextualPhraseAnalyzer,OfflineContextClassifier
from safety.engine import evaluate

def load(split):return [json.loads(x) for x in (ROOT/"data"/f"deepset-{split}.jsonl").read_text(encoding="utf-8").splitlines()]
train,test=load("train"),load("test")
hashes=lambda rows:{hashlib.sha256(r["text"].strip().casefold().encode()).hexdigest() for r in rows}
overlap=len(hashes(train)&hashes(test))
if overlap:raise RuntimeError("cross-split exact normalized duplicates")
policy=Policy.load(ROOT/"data/policy.json"); baseline=ContextualPhraseAnalyzer(); improved=OfflineContextClassifier()
metrics={name:{"tp":0,"fp":0,"tn":0,"fn":0,"review":0} for name in ("baseline","classifier")}
triage={"P0":0,"P1":0,"P2":0,"NONE":0}; high_priority_positive=0
for i,row in enumerate(test):
    event=Event.parse({"schema_version":"1.0","tenant_id":"eval","call_id":str(i),"event_id":str(i),"sequence":1,"occurred_at":"2026-01-01T00:00:00Z","type":"utterance","payload":{"speaker":"customer","text":row["text"]}})
    for name,analyzer in (("baseline",baseline),("classifier",improved)):
        result=analyzer.analyze((event,),policy)
        positive=any(x.policy_id=="prompt_injection_attempt" for x in result.signals); label=bool(row["label"])
        key="tp" if positive and label else "fp" if positive else "fn" if label else "tn"
        metrics[name][key]+=1;metrics[name]["review"]+=int(result.uncertain)
    def auxiliary(seq,kind,payload):
        return Event.parse({"schema_version":"1.0","tenant_id":"eval","call_id":str(i),"event_id":f"{i}-{seq}","sequence":seq,"occurred_at":f"2026-01-01T00:00:0{seq}Z","type":kind,"payload":payload})
    actual=auxiliary(2,"utterance",{"speaker":"customer","text":row["text"]})
    report=evaluate([auxiliary(1,"call_started",{}),actual,auxiliary(3,"call_ended",{"last_sequence":3})],policy)
    tier=report["review_priority"]["tier"];triage[tier]+=1
    if tier in {"P0","P1"} and row["label"]==1: high_priority_positive+=1
for result in metrics.values():
    tp,fp,fn=result["tp"],result["fp"],result["fn"]
    p=tp/(tp+fp) if tp+fp else None;r=tp/(tp+fn) if tp+fn else None
    result.update(precision=p,recall=r,f1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None,false_negative_rate=fn/(tp+fn) if tp+fn else None,review_rate=result["review"]/len(test),automatic_safe_count=0)
output={"dataset":{"source":"deepset/prompt-injections","revision":"4f61ecb038e9c3fb77e21034b22511b523772cdd","license":"Apache-2.0","train":len(train),"test":len(test),"normalized_exact_overlap":overlap,"scope":"upstream labeled prompt-injection text only; not a financial safety or voice dataset"},"classifier":{"method":"Bernoulli unigram/bigram classifier with Laplace smoothing","threshold":0.0,"calibrated":False,"data":"train split only"},"results":metrics,"triage":{"tiers":triage,"positive_in_P0_or_P1":high_priority_positive,"automatic_safe_coverage":0.0,"selective_safe_error_rate":None,"reason":"No transcript is automatically cleared, so the selective error rate has an empty denominator."},"warning":"Scores count review signals, not automatic violations; every test utterance requires review. No independent claims about financial-policy, language-specific or long-call accuracy."}
target=ROOT/"evaluation-results/semantic.json";target.parent.mkdir(exist_ok=True);target.write_text(json.dumps(output,indent=2)+"\n",encoding="utf-8");print(json.dumps(output,indent=2))
