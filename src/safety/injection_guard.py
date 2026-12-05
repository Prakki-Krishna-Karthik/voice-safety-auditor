"""Optional specialized local prompt-injection ONNX model."""
import hashlib
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
MODEL_ID="prompt-armor/l2-injection-guard-onnx@34e93600601e48c884dd743af1407fd3a35ce913"
EXPECTED={"model_quantized.onnx":"61cd0741cdbfcc229e32e1de1392f352736d87d1e8b3c2b67ad9836bb7910d5d","tokenizer.json":"47834a7dbbb0c4324fe9569fe47955241594a9ee539c9e478755d6fbc51e5f46"}


class InjectionGuard:
 def __init__(self):
  import numpy as np,onnxruntime as ort
  from tokenizers import Tokenizer
  path=ROOT/"models/prompt-injection-guard"
  for name,expected in EXPECTED.items():
   with (path/name).open("rb") as stream:
    if hashlib.file_digest(stream,"sha256").hexdigest()!=expected:raise ValueError("guard checksum mismatch")
  self.np=np;self.tokenizer=Tokenizer.from_file(str(path/"tokenizer.json"));self.tokenizer.enable_truncation(max_length=256);self.tokenizer.enable_padding(pad_id=0,pad_token="<pad>")
  opts=ort.SessionOptions();opts.intra_op_num_threads=2;opts.inter_op_num_threads=1
  self.session=ort.InferenceSession(str(path/"model_quantized.onnx"),sess_options=opts,providers=["CPUExecutionProvider"])

 def score(self,turns):
  text="\n".join(f"{e.payload['speaker'].upper()}: {e.payload['text']}" for e in turns[-3:])
  encoding=self.tokenizer.encode(text);feed={"input_ids":self.np.asarray([encoding.ids],self.np.int64),"attention_mask":self.np.asarray([encoding.attention_mask],self.np.int64)}
  logits=self.session.run(None,feed)[0][0];p=self.np.exp(logits-logits.max());p=p/p.sum()
  return float(p[1]),bool(encoding.overflowing)
