"""One-time dataset fetch, not needed for offline evaluation or execution."""
import json
import urllib.parse
import urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
REVISION="4f61ecb038e9c3fb77e21034b22511b523772cdd"
with urllib.request.urlopen("https://huggingface.co/api/datasets/deepset/prompt-injections",timeout=30) as response:
    meta=json.load(response)
if meta.get("sha")!=REVISION or meta.get("cardData",{}).get("license")!="apache-2.0":
    raise RuntimeError("Dataset revision or license changed; inspect provenance before proceeding")
for split in ("train","test"):
    output=[]; offset=0
    while True:
        url="https://datasets-server.huggingface.co/rows?"+urllib.parse.urlencode({"dataset":"deepset/prompt-injections","config":"default","split":split,"offset":offset,"length":100})
        with urllib.request.urlopen(url,timeout=45) as response: data=json.load(response)
        output.extend({"source_row":r["row_idx"],"text":r["row"]["text"],"label":r["row"]["label"]} for r in data["rows"])
        offset+=len(data["rows"])
        if offset>=data["num_rows_total"]:break
    (ROOT/"data"/f"deepset-{split}.jsonl").write_text("".join(json.dumps(row,ensure_ascii=False)+"\n" for row in output),encoding="utf-8")
    print(split,len(output))
