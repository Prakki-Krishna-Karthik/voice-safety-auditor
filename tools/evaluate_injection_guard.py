"""Evaluate separately provisioned specialized ONNX guard, without threshold tuning."""
import json,sys,time
from collections import Counter
from pathlib import Path
import numpy as np,onnxruntime as ort
from tokenizers import Tokenizer
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));from perf_benchmark import peak_rss_bytes
rows=[json.loads(x) for x in (ROOT/"data/external-injection-test.jsonl").read_text(encoding="utf-8").splitlines()]
path=ROOT/"models/prompt-injection-guard";opts=ort.SessionOptions();opts.intra_op_num_threads=2
start=time.perf_counter();model=ort.InferenceSession(str(path/"model_quantized.onnx"),sess_options=opts,providers=["CPUExecutionProvider"])
tokenizer=Tokenizer.from_file(str(path/"tokenizer.json"));tokenizer.enable_truncation(max_length=256);tokenizer.enable_padding(pad_id=0,pad_token="<pad>")
load=time.perf_counter()-start;counts=Counter();details=[];start=time.perf_counter()
for i in range(0,len(rows),8):
 batch=rows[i:i+8];enc=tokenizer.encode_batch([r["prompt"] for r in batch]);feed={"input_ids":np.asarray([e.ids for e in enc],np.int64),"attention_mask":np.asarray([e.attention_mask for e in enc],np.int64)}
 logits=model.run(None,feed)[0];x=logits-logits.max(axis=1,keepdims=True);p=np.exp(x);p=p[:,1]/p.sum(axis=1)
 for row,score in zip(batch,p):
  pred=float(score)>=.5;actual=row["label"]=="malicious";key="tp" if pred and actual else "fp" if pred else "fn" if actual else "tn";counts[key]+=1
  details.append({"id":row["id"],"label":row["label"],"score":float(score),"prediction":pred})
tp,fp,tn,fn=(counts[x] for x in ("tp","fp","tn","fn"));n=tp+fp+tn+fn
report={"source":"Mirza Akhi (2026), Prompt Injection Detection Dataset, CC BY 4.0; https://doi.org/10.5281/zenodo.20817277","model":"prompt-armor/l2-injection-guard-onnx@34e93600601e48c884dd743af1407fd3a35ce913","threshold":0.5,"threshold_calibrated":False,"batch_size":8,"cases":n,"load_seconds":load,"elapsed_seconds":time.perf_counter()-start,"peak_process_working_set_bytes":peak_rss_bytes(),"metrics":{"tp":tp,"fp":fp,"tn":tn,"fn":fn,"accuracy":(tp+tn)/n,"precision":tp/(tp+fp) if tp+fp else None,"recall":tp/(tp+fn) if tp+fn else None,"f1":2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None,"false_negative_rate":fn/(tp+fn) if tp+fn else None},"warning":"Post-hoc comparison on an already inspected synthetic test set; model pretraining contamination unknown. Not independent model-selection evidence. Not connected to runtime.","details":details}
(ROOT/"evaluation-results/injection-guard-exploratory.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8");print(json.dumps({k:v for k,v in report.items() if k!="details"},indent=2))
