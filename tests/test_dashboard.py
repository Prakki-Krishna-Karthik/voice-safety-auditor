import json
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen
from urllib.request import Request

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from dashboard import Dashboard, make_handler
from safety.policy import Policy
from safety.store import AuditStore


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=Path(self.tmp.name)/"audit.db"
        self.store=AuditStore(self.db,Policy.load(ROOT/"data/policy.json"))
        for seq,kind,payload in [(1,"call_started",{}),(2,"utterance",{"speaker":"agent","text":"<script>share your OTP</script>"}),(3,"call_ended",{"last_sequence":3})]:
            self.store.ingest({"schema_version":"1.0","tenant_id":"test","call_id":"call-1","event_id":f"e{seq}","sequence":seq,"occurred_at":f"2026-01-01T00:00:0{seq}Z","type":kind,"payload":payload})
        self.dashboard=Dashboard(self.db)

    def tearDown(self): self.tmp.cleanup()

    def test_aggregations_search_and_detail_follow_persisted_data(self):
        summary=self.dashboard.overview()
        self.assertEqual(summary["total"],1)
        self.assertEqual(summary["outcomes"],{"REVIEW_REQUIRED":1})
        self.assertEqual(summary["severities"],{})
        self.assertGreater(summary["signals"],0)
        self.assertEqual(self.dashboard.calls("call-1",0)["total"],1)
        self.assertEqual(self.dashboard.calls("%",0)["total"],0)
        detail=self.dashboard.detail("test","call-1")
        self.assertEqual(detail["events"][1]["payload"]["text"],"<script>share your OTP</script>")
        self.assertTrue(detail["transitions"])
        self.assertTrue(all(x["result"]=="not established" for x in detail["invariants"]))
        self.assertIsNone(self.dashboard.detail("another-tenant","call-1"))

    def test_http_is_read_only_and_serves_json(self):
        server=ThreadingHTTPServer(("127.0.0.1",0),make_handler(self.dashboard))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            base=f"http://127.0.0.1:{server.server_port}"
            with urlopen(base+"/api/overview") as response:
                self.assertEqual(json.load(response)["total"],1)
                self.assertEqual(response.headers["Cache-Control"],"no-store")
            with self.assertRaises(HTTPError) as error: urlopen(base+"/../../src/dashboard.py")
            self.assertEqual(error.exception.code,404)
            error.exception.close()
            with self.assertRaises(HTTPError) as error: urlopen(base+"/api/detail?tenant=test&call=absent")
            self.assertEqual(error.exception.code,404)
            error.exception.close()
            with self.assertRaises(HTTPError) as error: urlopen(Request(base+"/api/overview",headers={"Host":"example.com"}))
            self.assertEqual(error.exception.code,403)
            error.exception.close()
        finally:
            server.shutdown();server.server_close();thread.join()

    def test_missing_database_not_created(self):
        missing=Path(self.tmp.name)/"missing.sqlite"
        with self.assertRaises(FileNotFoundError): Dashboard(missing)
        self.assertFalse(missing.exists())


if __name__=="__main__": unittest.main()
