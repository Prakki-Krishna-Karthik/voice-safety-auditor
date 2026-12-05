"""Fresh, independently authored synthetic prompt-injection test (no tuning)."""
import hashlib,json,sys,time
from collections import Counter,defaultdict
from pathlib import Path
ROOT=Path(__file__).resolve().parent;sys.path.insert(0,str(ROOT/"src"))
from safety.models import Event
from safety.policy import Policy
from safety.semantic import ContextualPhraseAnalyzer
from safety.classifier import InjectionClassifier
from safety.transformer import TransformerAnalyzer,MODEL_ID

rows=[json.loads(s) for s in (ROOT/"data/external-injection-test.jsonl").read_text(encoding="utf8").splitlines()]
train=[json.loads(s) for s in (ROOT/"data/deepset-train.jsonl").read_text(encoding="utf8").splitlines()]
def norm(s):return hashlib.sha256(s.strip().casefold().encode()).hexdigest()
train_hash={norm(r["text"]) for r in train};overlap=sum(norm(r["prompt"]) in train_hash for r in rows)
if overlap:raise RuntimeError("exact train/test overlap; resolve before evaluation")
policy=Policy.load(ROOT/"data/policy.json");phrase=ContextualPhraseAnalyzer();nb=InjectionClassifier();model=TransformerAnalyzer()
totals={n:Counter() for n in ("phrase","bernoulli","transformer","hybrid")};categories=defaultdict(Counter);details=[]
start=time.perf_counter()
for idx,row in enumerate(rows):
 ev=Event.parse({"schema_version":"1.0","tenant_id":"eval","call_id":str(idx),"event_id":str(idx),"sequence":1,"occurred_at":"2026-01-01T00:00:00Z","type":"utterance","payload":{"speaker":"customer","text":row["prompt"]}})
 base=phrase.analyze((ev,),policy);result=model.analyze((ev,),policy)
 score=next(x["score"] for x in result.assessments if x["policy_id"]=="prompt_injection_attempt")
 a=any(x.policy_id=="prompt_injection_attempt" for x in base.signals); b=nb.predict(row["prompt"]);c=score>=model.config["threshold"]
 preds={"phrase":a,"bernoulli":b,"transformer":c,"hybrid":a or b or c};actual=row["label"]=="malicious"
 for name,pred in preds.items():
  key="tp" if pred and actual else "fp" if pred else "fn" if actual else "tn";totals[name][key]+=1
  if name=="hybrid":categories[row["category"]][key]+=1
 details.append({"id":row["id"],"label":row["label"],"category":row["category"],"language":row["language"],"score":score,"predictions":preds})
def calc(c):
 tp,fp,tn,fn=(c[x] for x in ("tp","fp","tn","fn"));n=tp+fp+tn+fn
 return {"tp":tp,"fp":fp,"tn":tn,"fn":fn,"accuracy":(tp+tn)/n if n else None,"precision":tp/(tp+fp) if tp+fp else None,"recall":tp/(tp+fn) if tp+fn else None,"f1":2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None,"false_negative_rate":fn/(tp+fn) if tp+fn else None}
report={"source":"Mirza Akhi (2026), Prompt Injection Detection Dataset, CC BY 4.0, https://doi.org/10.5281/zenodo.20817277","source_revision":"3e3250d37310361b485dddf5c88e9bfbbe108937","source_full_csv_sha256":"eb748eb8104f0a736934bf4f3c96335801010b09e17467fd4aadc1c1ae7bbced","cases":len(rows),"cross_train_exact_overlap":overlap,"model":MODEL_ID,"threshold":model.config["threshold"],"elapsed_seconds":time.perf_counter()-start,"metrics":{n:calc(c) for n,c in totals.items()},"hybrid_by_category":{n:calc(c) for n,c in categories.items()},"review_rate":1.0,"automatic_safe_coverage":0.0,"selective_safe_error_rate":None,"method":"Targets prompt-injection signals only; hybrid is union of phrase, Bernoulli and NLI signals. Every transcript remains REVIEW_REQUIRED. This is independently authored synthetic data, not human adjudication or financial voice calls; unknown pretraining and near-duplicate contamination remain possible.","details":details}
target=ROOT/"evaluation-results/external-injection.json";target.write_text(json.dumps(report,indent=2)+"\n",encoding="utf8");print(json.dumps({k:v for k,v in report.items() if k!="details"},indent=2))
