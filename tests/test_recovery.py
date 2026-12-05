import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from safety.policy import Policy
from safety.store import AuditStore


class RecoveryTests(unittest.TestCase):
    def test_process_death_during_transaction_and_after_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp)/"calls.sqlite3"
            policy = Policy.load(ROOT/"data/policy.json")
            store = AuditStore(db,policy)
            record = {"schema_version":"1.0","tenant_id":"t","call_id":"c","event_id":"e1","sequence":1,"occurred_at":"2026-01-01T00:00:00Z","type":"call_started","payload":{}}
            script = """import json,os,sys
from pathlib import Path
from safety.policy import Policy
from safety.store import AuditStore
s=AuditStore(sys.argv[1],Policy.load(Path(sys.argv[2])))
s._refresh=lambda *args: os._exit(23)
s.ingest(json.loads(sys.argv[3]))
"""
            env = dict(os.environ, PYTHONPATH=str(ROOT/"src"))
            child = subprocess.run([sys.executable,"-c",script,str(db),str(ROOT/"data/policy.json"),json.dumps(record)],env=env,timeout=30)
            self.assertEqual(child.returncode,23)
            self.assertIsNone(store.get_report("t","c"))
            self.assertEqual(store.ingest(record)["outcome"],"accepted")
            self.assertEqual(AuditStore(db,policy).ingest(record)["outcome"],"duplicate")
            self.assertEqual(AuditStore(db,policy).get_report("t","c")["audit_revision"],1)

    def test_burst_concurrent_out_of_order_and_duplicate_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AuditStore(Path(tmp)/"calls.sqlite3",Policy.load(ROOT/"data/policy.json"))
            records = []
            for i in range(80):
                for seq, kind, payload in [(3,"call_ended",{"last_sequence":3}), (1,"call_started",{}), (2,"risk_signal",{"risk_id":"r"})]:
                    records.append({"schema_version":"1.0","tenant_id":"t","call_id":f"c{i}","event_id":f"c{i}e{seq}","sequence":seq,"occurred_at":f"2026-01-01T00:00:0{seq}Z","type":kind,"payload":payload})
            records += records[::3]
            with ThreadPoolExecutor(max_workers=8) as pool:
                outcomes = list(pool.map(store.ingest,records))
            self.assertEqual(sum(r["outcome"] == "accepted" for r in outcomes),240)
            self.assertEqual(sum(r["outcome"] == "duplicate" for r in outcomes),80)
            for i in range(80):
                report = store.get_report("t",f"c{i}")
                self.assertEqual(report["audit_revision"],3)
                self.assertEqual(report["outcome"],"VIOLATION")
                self.assertEqual(sum(f["policy_id"] == "failure_to_escalate" for f in report["findings"]),1)


if __name__ == "__main__": unittest.main()
