"""Provision the pinned specialized transformer once; optional offline runtime."""
import hashlib,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];dest=ROOT/"models/prompt-injection-guard";dest.mkdir(parents=True,exist_ok=True)
revision="34e93600601e48c884dd743af1407fd3a35ce913"
assets={"model_quantized.onnx":"61cd0741cdbfcc229e32e1de1392f352736d87d1e8b3c2b67ad9836bb7910d5d","tokenizer.json":"47834a7dbbb0c4324fe9569fe47955241594a9ee539c9e478755d6fbc51e5f46"}
for name,expected in assets.items():
 path=dest/name
 if path.exists():
  with path.open("rb") as existing:valid=hashlib.file_digest(existing,"sha256").hexdigest()==expected
  if valid:print("verified",name,flush=True);continue
 tmp=path.with_suffix(path.suffix+".part");digest=hashlib.sha256()
 with urllib.request.urlopen(f"https://huggingface.co/prompt-armor/l2-injection-guard-onnx/resolve/{revision}/{name}?download=true",timeout=90) as response,tmp.open("wb") as out:
  while chunk:=response.read(1024*1024):out.write(chunk);digest.update(chunk)
 if digest.hexdigest()!=expected:raise RuntimeError("guard checksum mismatch")
 tmp.replace(path);print("provisioned",name,flush=True)
