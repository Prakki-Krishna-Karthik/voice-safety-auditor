import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

from auditor import audit_batch


def main():
    parser = argparse.ArgumentParser(description="Audit structured voice call records")
    parser.add_argument("input", type=Path, help="JSON file containing an array of calls")
    parser.add_argument("--output", type=Path, help="write JSON report to this path")
    args = parser.parse_args()
    try:
        calls = json.loads(args.input.read_text(encoding="utf-8"))
        if not isinstance(calls, list):
            raise ValueError("input must be a JSON array")
        start = time.perf_counter()
        results = audit_batch(calls)
        elapsed = time.perf_counter() - start
        report = {"summary": {"total": len(results), "statuses": dict(Counter(r["status"] for r in results)), "elapsed_seconds": round(elapsed, 6)}, "results": results}
        output = json.dumps(report, indent=2, ensure_ascii=False)
        if args.output:
            args.output.write_text(output + "\n", encoding="utf-8")
        else:
            print(output)
        return 2 if any(r["status"] == "error" for r in results) else 0
    except (OSError, ValueError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
