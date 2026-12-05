"""Exploratory operating-point selection using train-derived development data only."""
import hashlib
import json
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"src"))
from safety.classifier import features,train

def load(name):return [json.loads(x) for x in (ROOT/"data"/f"deepset-{name}.jsonl").read_text(encoding="utf-8").splitlines()]
rows=load("train");test=load("test")
def bucket(row):return int.from_bytes(hashlib.sha256(row["text"].strip().casefold().encode()).digest()[:4],"big")%5
fit=[r for r in rows if bucket(r)!=0];development=[r for r in rows if bucket(r)==0]
model=train(fit)
def score(text):return model["intercept"]+sum(model["weights"].get(x,0.0) for x in sorted(features(text)))
positive=sorted(score(r["text"]) for r in development if r["label"]==1)
if len(positive)<10:raise RuntimeError("too few development positives")
# Largest observed threshold that preserves at least 90% development recall.
index=max(0,int(len(positive)*0.10)-1);threshold=positive[index]
def summary(data):
    counts={"tp":0,"fp":0,"tn":0,"fn":0}
    for row in data:
        predicted=score(row["text"])>=threshold;actual=row["label"]==1
        counts["tp" if predicted and actual else "fp" if predicted else "fn" if actual else "tn"]+=1
    tp,fp,fn=counts["tp"],counts["fp"],counts["fn"]
    return {**counts,"precision":tp/(tp+fp) if tp+fp else None,"recall":tp/(tp+fn) if tp+fn else None,"f1":2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None}
report={"purpose":"Exploratory threshold chosen on a hash-grouped subset of the upstream train split, not deployed; scores are not calibrated probabilities.","fit":len(fit),"development":len(development),"held_out_test":len(test),"threshold":threshold,"development_results":summary(development),"held_out_results":summary(test),"limits":"Domain-mismatched, small dataset; uncertain transcript outcomes still require review. This experiment does not change the bundled classifier."}
path=ROOT/"evaluation-results/threshold-study.json";path.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8");print(json.dumps(report,indent=2))
