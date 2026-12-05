"""Download pinned ONNX assets once; inference is offline after provisioning."""
import hashlib
import urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
MODEL=ROOT/"models"/"multilingual-minilm-nli"
REV="0a71e92a985b6e1ad1828cf67ce9c459639c1dca"
ASSETS={"onnx/model.onnx":"79f8cda2b1230585a95ea0514a6f1bd21c5c986ba0529bb3261213a3e195fa6e", "onnx/tokenizer.json":"b2116c05e7305eea30394284760789681c5b3440dd4cd9a8c77539da68f9e8a6"}
MODEL.mkdir(parents=True,exist_ok=True)
for remote,expected in ASSETS.items():
    dest=MODEL/Path(remote).name
    if dest.exists():
        with dest.open("rb") as existing:valid=hashlib.file_digest(existing,"sha256").hexdigest()==expected
        if valid:print("verified",dest.name,flush=True);continue
    temp=dest.with_suffix(dest.suffix+".part")
    url=f"https://huggingface.co/MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli/resolve/{REV}/{remote}?download=true"
    digest=hashlib.sha256()
    with urllib.request.urlopen(url,timeout=90) as response,temp.open("wb") as out:
        while chunk:=response.read(1024*1024):out.write(chunk);digest.update(chunk)
    if digest.hexdigest()!=expected:raise RuntimeError("model checksum mismatch")
    temp.replace(dest);print("provisioned",dest.name,flush=True)
