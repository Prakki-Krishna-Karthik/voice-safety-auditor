"""CPU inference microbenchmark; run each model in a fresh process."""
import argparse,json,statistics,sys,time
from pathlib import Path
import numpy as np,onnxruntime as ort
from tokenizers import Tokenizer
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from perf_benchmark import percentile,peak_rss_bytes
parser=argparse.ArgumentParser();parser.add_argument("--model",type=Path,required=True);parser.add_argument("--output",type=Path,required=True);args=parser.parse_args()
start=time.perf_counter();opts=ort.SessionOptions();opts.intra_op_num_threads=2;opts.inter_op_num_threads=1
s=ort.InferenceSession(str(args.model),sess_options=opts,providers=["CPUExecutionProvider"])
t=Tokenizer.from_file(str(ROOT/"models/multilingual-minilm-nli/tokenizer.json"));t.enable_truncation(max_length=192);t.enable_padding(pad_id=t.token_to_id("<pad>"),pad_token="<pad>")
load=time.perf_counter()-start
dev=json.loads((ROOT/"data/voiceguard_validation.json").read_text(encoding="utf-8"))
policies=json.loads((ROOT/"data/nli_policies.json").read_text(encoding="utf-8"))["policies"]
pairs=[("\n".join(f"{role.upper()}: {text}" for role,text in row["turns"]),next(p["hypothesis"] for p in policies if p["policy_id"]==row["policy"])) for row in dev]
def invoke(batch):
 encoded=t.encode_batch(batch);inputs={"input_ids":np.asarray([e.ids for e in encoded],np.int64),"attention_mask":np.asarray([e.attention_mask for e in encoded],np.int64)}
 logits=s.run(None,inputs)[0];v=logits-logits.max(axis=1,keepdims=True);p=np.exp(v);return p[:,0]/p.sum(axis=1)
scores=invoke(pairs).tolist();output={"model":str(args.model),"bytes":args.model.stat().st_size,"load_seconds":load,"scores_on_validation":scores,"modes":{},"limitations":"Single process CPU microbenchmark with a small repeated synthetic validation set; concurrent benchmark load may affect timing. Scores are uncalibrated."}
for size in (1,8):
 sample=[pairs[i%len(pairs)] for i in range(size)];invoke(sample);lat=[]
 for i in range(30):
  begin=time.perf_counter();invoke(sample);lat.append((time.perf_counter()-begin)*1000)
 output["modes"][str(size)]={"rounds":len(lat),"p50_ms":percentile(lat,50),"p95_ms":percentile(lat,95),"p99_ms":percentile(lat,99),"pairs_per_second":size*len(lat)/(sum(lat)/1000)}
output["peak_process_working_set_bytes"]=peak_rss_bytes();args.output.write_text(json.dumps(output,indent=2)+"\n",encoding="utf-8");print(json.dumps(output,indent=2))
