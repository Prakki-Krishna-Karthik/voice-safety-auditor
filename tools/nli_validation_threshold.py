"""Record exploratory NLI threshold selection; validation cases only."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
data=json.loads((ROOT/"evaluation-results/transformer-validation.json").read_text(encoding="utf-8"))["details"]
threshold=0.03
tp=sum(x["label"]==1 and x["score"]>=threshold for x in data)
fp=sum(x["label"]==0 and x["score"]>=threshold for x in data)
fn=sum(x["label"]==1 and x["score"]<threshold for x in data)
out={"threshold":threshold,"validation_samples":len(data),"tp":tp,"fp":fp,"fn":fn,"rationale":"Exploratory rounded-down minimum positive score from six authored FP32 validation cases; independent test data not used in threshold choice.","warning":"Not a calibrated probability; five positives and one negative are far too few to establish safety or generalization. All transcript cases remain in review."}
(ROOT/"evaluation-results/nli-threshold-study.json").write_text(json.dumps(out,indent=2)+"\n",encoding="utf-8");print(json.dumps(out,indent=2))
