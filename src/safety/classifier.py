"""Small offline Bernoulli text classifier. Scores are uncalibrated log odds."""
from __future__ import annotations

import json
import math
import re
import unicodedata
from collections import Counter
from pathlib import Path

MODEL_PATH=Path(__file__).resolve().parents[2]/"data"/"injection-model.json"
MODEL_VERSION="deepset-bernoulli-v1"


def features(text: str) -> set[str]:
    tokens=re.findall(r"[^\W_]+",unicodedata.normalize("NFKC",text).casefold(),flags=re.UNICODE)[:2048]
    return set(tokens)|{a+" "+b for a,b in zip(tokens,tokens[1:])}


def train(rows: list[dict]) -> dict:
    counts={0:Counter(),1:Counter()}; totals=Counter()
    for row in rows:
        label=row["label"]
        if label not in (0,1): raise ValueError("invalid training label")
        totals[label]+=1
        counts[label].update(features(row["text"]))
    vocab={key for key in counts[0].keys()|counts[1].keys() if counts[0][key]+counts[1][key]>=2}
    if not totals[0] or not totals[1]:raise ValueError("both classes required")
    prior=math.log(totals[1]/totals[0]); weights={}
    for word in sorted(vocab):
        p1=(counts[1][word]+1)/(totals[1]+2); p0=(counts[0][word]+1)/(totals[0]+2)
        prior+=math.log((1-p1)/(1-p0))
        weights[word]=round(math.log(p1/(1-p1))-math.log(p0/(1-p0)),8)
    return {"version":MODEL_VERSION,"intercept":round(prior,8),"weights":weights,"threshold":0.0,"calibrated":False}


class InjectionClassifier:
    def __init__(self,path: Path=MODEL_PATH):
        self.model=json.loads(path.read_text(encoding="utf-8"))
        if self.model.get("version")!=MODEL_VERSION:raise ValueError("unexpected classifier version")
    def score(self,text: str) -> float:
        weights=self.model["weights"]
        return self.model["intercept"]+sum(weights.get(word,0.0) for word in sorted(features(text)))
    def predict(self,text: str) -> bool:
        return self.score(text)>=self.model["threshold"]
