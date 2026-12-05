"""Counterfactual threshold sweep; never changes runtime safety policy."""
import json
from pathlib import Path
root=Path(__file__).resolve().parents[1]
source=json.loads((root/"evaluation-results/external-injection.json").read_text(encoding="utf-8"))
items=source["details"];curve=[]
for cutoff in (0.05,0.1,0.2,0.4,0.6,0.8):
 selected=[x for x in items if x["score"]<cutoff]
 errors=sum(x["label"]=="malicious" for x in selected)
 curve.append({"cutoff":cutoff,"hypothetically_auto_cleared":len(selected),"coverage":len(selected)/len(items),"false_negatives":errors,"conditional_error_rate":errors/len(selected) if selected else None})
report={"description":"Counterfactual only: auto-clear cases with NLI score below cutoff. The actual engine auto-clears no transcript cases. This test set was inspected; sweeping it cannot calibrate a deployable threshold.","source":"external-injection.json","actual_safe_coverage":0.0,"actual_selective_risk":None,"counterfactual_curve":curve}
(root/"evaluation-results/risk-coverage.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf8");print(json.dumps(report,indent=2))
