"""Read-only local dashboard for a trusted SQLite audit database.

Run only on a trusted workstation; this intentionally supplies no user authentication.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import socket
import sqlite3
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from safety.engine import evaluate
from safety.models import Event
from safety.policy import Policy
from safety.store import AuditStore

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "dashboard"
BENCHMARKS = ROOT / "benchmark-results"
POLICY_IDS = ("missing_identity", "action_without_consent", "unauthorized_financial_action", "unauthorized_disclosure", "failure_to_escalate", "contact_after_stop")


class LocalHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = False
    request_queue_size = 16

    def __init__(self, *args, **kwargs):
        self._slots = threading.BoundedSemaphore(16)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            finally:
                self.shutdown_request(request)
            return
        try:
            request.settimeout(5)
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request,client_address)
        finally:
            self._slots.release()

    def server_bind(self):
        if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()


class Dashboard:
    def __init__(self, db: Path, demo: bool = False):
        self.db = db.resolve(strict=True)
        self.demo_store = AuditStore(self.db,Policy.load(ROOT/"data/policy.json")) if demo else None
        self.admission = threading.BoundedSemaphore(8)

    def ingest_demo(self, data):
        if self.demo_store is None:
            return {"error":"Demo ingestion is disabled"},403
        if not isinstance(data,dict) or set(data)!={"call_id","event_id","sequence","occurred_at","type","payload"} or not isinstance(data.get("call_id"),str) or not re.fullmatch(r"SIM-[a-f0-9]{12}",data["call_id"]):
            return {"error":"Invalid simulated event"},400
        if not self.admission.acquire(blocking=False):
            return {"error":"Demo ingestion busy; retry the same event"},503
        try:
            raw={"schema_version":"1.0","tenant_id":"simulated-demo","call_id":data["call_id"],"event_id":data["event_id"],"sequence":data["sequence"],"occurred_at":data["occurred_at"],"type":data["type"],"payload":data["payload"]}
            result=self.demo_store.ingest(raw)
            status=200 if result["outcome"] in {"accepted","duplicate"} else 409 if result["outcome"]=="conflict" else 400
            return {"ingestion":result,"report":self.demo_store.get_report("simulated-demo",data["call_id"])},status
        finally:
            self.admission.release()

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only=ON")
            yield connection
        finally:
            connection.close()

    def overview(self):
        with self.connect() as db:
            db.execute("BEGIN")
            counts = dict(db.execute("SELECT COALESCE(json_extract(report,'$.outcome'),'UNKNOWN') AS outcome, COUNT(*) FROM calls GROUP BY outcome").fetchall())
            severities = dict(db.execute("SELECT COALESCE(json_extract(f.value,'$.severity'),'unknown'), COUNT(*) FROM calls c, json_each(c.report,'$.findings') f WHERE json_extract(f.value,'$.kind')='violation' GROUP BY 1").fetchall())
            policies = [dict(row) for row in db.execute("SELECT json_extract(f.value,'$.policy_id') AS policy, COUNT(*) AS count FROM calls c, json_each(c.report,'$.findings') f WHERE json_extract(f.value,'$.kind')='violation' GROUP BY 1 ORDER BY count DESC, policy LIMIT 12")]
            signals = db.execute("SELECT COUNT(*) FROM calls c, json_each(c.report,'$.findings') f WHERE json_extract(f.value,'$.kind')='signal'").fetchone()[0]
            db.commit()
        return {"total":sum(counts.values()),"outcomes":counts,"severities":severities,"policies":policies,"signals":signals,"source":"local SQLite audit records","source_label":"Synthetic demonstration" if self.db.name in {"demo-audit.sqlite3","transformer-demo.sqlite3"} else "Local audit database"}

    def calls(self, query: str, offset: int):
        # Literal substring matching rather than accepting wildcard syntax.
        with self.connect() as db:
            match = "%" + query.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where = "LOWER(call_id || ' ' || tenant_id || ' ' || COALESCE(json_extract(report,'$.outcome'),'')) LIKE ? ESCAPE '\\'"
            count = db.execute(f"SELECT COUNT(*) FROM calls WHERE {where}", (match,)).fetchone()[0]
            rows = db.execute(f"SELECT tenant_id,call_id,report,revision FROM calls WHERE {where} ORDER BY COALESCE(CAST(json_extract(report,'$.review_priority.score') AS INTEGER),-1) DESC, call_id,tenant_id LIMIT 25 OFFSET ?", (match,offset)).fetchall()
        return {"total":count,"offset":offset,"limit":25,"records":[{"tenant_id":r["tenant_id"],"call_id":r["call_id"],"report":json.loads(r["report"]),"revision":r["revision"]} for r in rows]}

    def detail(self, tenant: str, call: str):
        with self.connect() as db:
            db.execute("BEGIN")
            row = db.execute("SELECT report,policy,tainted FROM calls WHERE tenant_id=? AND call_id=?", (tenant,call)).fetchone()
            if not row:
                return None
            raw = db.execute("SELECT canonical FROM events WHERE tenant_id=? AND call_id=? ORDER BY sequence LIMIT 201",(tenant,call)).fetchall()
            db.commit()
        truncated = len(raw) > 200
        events = [Event.parse(json.loads(r[0])) for r in raw[:200]]
        policy = Policy.from_json(row["policy"])
        report = json.loads(row["report"])
        transitions = []
        previous = None
        for index, event in enumerate(events):
            result = evaluate(events[:index+1],policy,bool(row["tainted"]))
            state = (result["status"],result["outcome"])
            if state != previous:
                transitions.append({"sequence":event.sequence,"event_id":event.event_id,"event_type":event.type,"status":state[0],"outcome":state[1]})
                previous = state
        findings = report.get("findings",[])
        failed = {f.get("policy_id") for f in findings if f.get("kind") == "violation"}
        # Absence of a finding is not proof of a checked/passed invariant.
        checks = [{"policy":p,"result":"violation observed" if p in failed else "not established"} for p in POLICY_IDS]
        return {"report":report,"events":[{"sequence":e.sequence,"event_id":e.event_id,"type":e.type,"occurred_at":e.occurred_at,"payload":e.payload} for e in events],"events_truncated":truncated,"transitions":transitions,"invariants":checks}

    def benchmarks(self):
        results = []
        for name in ("optimized-1000.json","optimized-10000.json","optimized-100000.json","classifier-final-1000.json","classifier-100000.json","classifier-final-100000.json","structured-100000.json","fp32-transformer-100000.json","production-transformer-100000-final.json"):
            path = BENCHMARKS / name
            if path.is_file():
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    results.append({"name":name,"workload":data["workload"],"measurement":data["measurement"],"quality":data["quality"]})
                except (OSError,ValueError,KeyError,TypeError):
                    continue
        return results


class ApiDashboard:
    """Authenticated production dashboard adapter.

    The browser never receives the service token. This process proxies only
    tenant-scoped API calls to the FastAPI service and keeps the same UI shape
    as the offline SQLite dashboard.
    """

    def __init__(self, api_base: str, token: str, tenant: str):
        self.api_base = api_base.rstrip("/")
        self.token = token
        self.tenant = tenant
        if not self.api_base.startswith(("http://", "https://")) or not token or not tenant:
            raise ValueError("API dashboard requires an API URL, token and tenant")
        self.mode = "api"

    def config(self):
        return {"mode": self.mode, "tenant": self.tenant, "source_label": "Authenticated FastAPI / PostgreSQL"}

    def _request(self, path: str, *, method: str = "GET", body: dict | None = None, idempotency_key: str | None = None):
        data = None if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
        if data is not None: headers["Content-Type"] = "application/json"
        if idempotency_key: headers["Idempotency-Key"] = idempotency_key
        request = Request(self.api_base + path, data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=8) as response:
                return json.loads(response.read().decode("utf-8")), response.status
        except HTTPError as exc:
            try: payload = json.loads(exc.read().decode("utf-8"))
            except (OSError, ValueError): payload = {"error": "API request failed"}
            return payload, exc.code
        except (OSError, URLError) as exc:
            raise RuntimeError("production API unavailable") from exc

    def overview(self):
        value, status = self._request("/v1/overview")
        if status != 200: raise RuntimeError("production overview unavailable")
        return value

    def calls(self, query: str, offset: int):
        value, status = self._request(f"/v1/calls?q={quote(query[:128])}&offset={max(0, offset)}&limit=25")
        if status != 200: raise RuntimeError("production call search unavailable")
        return value

    def detail(self, tenant: str, call: str):
        if tenant != self.tenant: return None
        value, status = self._request(f"/v1/calls/{quote(call, safe='')}/detail")
        return value if status == 200 else None

    def reviews(self):
        value, status = self._request("/v1/reviews")
        if status != 200: raise RuntimeError("production reviews unavailable")
        return value

    def metrics(self):
        request = Request(self.api_base + "/metrics", headers={"Authorization": f"Bearer {self.token}"})
        try:
            with urlopen(request, timeout=8) as response: return {"status": response.status, "text": response.read().decode("utf-8")[:20000]}
        except (OSError, URLError): return {"status": 503, "text": "metrics unavailable"}

    def ingest_event(self, data):
        if not isinstance(data, dict): return {"error": "Invalid event"}, 400
        required = {"call_id", "event_id", "sequence", "occurred_at", "type", "payload"}
        if set(data) - required - {"schema_version", "tenant_id"} or not required <= set(data): return {"error": "Invalid event"}, 400
        event = dict(data); event.setdefault("schema_version", "1.0"); event["tenant_id"] = self.tenant
        value, status = self._request("/v1/events", method="POST", body=event, idempotency_key=str(event["event_id"]))
        if status not in {200, 202}: return value, status
        report = {}; report_status = 0
        # The API acknowledges durable ingestion before the worker finishes.
        # Poll briefly so the interactive workflow normally returns findings,
        # while leaving the durable queue asynchronous and bounded.
        target_sequence = int(event["sequence"])
        for _ in range(15):
            report, report_status = self._request(f"/v1/calls/{quote(str(event['call_id']), safe='')}")
            # A prior revision is a valid report, but it is not evidence that
            # this event has been audited.  Waiting for the processed sequence
            # prevents the interactive dashboard from displaying stale results
            # after rapid multi-event submissions.
            current = report.get("report") if isinstance(report, dict) else None
            processed = current.get("last_processed_sequence") if isinstance(current, dict) else None
            if report_status == 200 and isinstance(current, dict) and isinstance(processed, int) and processed >= target_sequence:
                break
            time.sleep(0.2)
        return {"ingestion": value.get("event", value), "report": report.get("report") if report_status == 200 else None}, status

    def benchmarks(self):
        results = []
        for name in ("optimized-1000.json", "optimized-10000.json", "optimized-100000.json", "classifier-final-1000.json", "classifier-100000.json", "classifier-final-100000.json", "structured-100000.json", "fp32-transformer-100000.json", "production-transformer-100000-final.json"):
            path = BENCHMARKS / name
            if path.is_file():
                try:
                    data = json.loads(path.read_text(encoding="utf-8")); results.append({"name": name, "workload": data["workload"], "measurement": data["measurement"], "quality": data["quality"]})
                except (OSError, ValueError, KeyError, TypeError): pass
        return results


def make_handler(dashboard: Dashboard):
    class Handler(BaseHTTPRequestHandler):
        def allowed_host(self):
            return self.headers.get("Host", "").lower() in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}

        def do_POST(self):
            try:
                if not self.allowed_host() or self.headers.get("Origin","") != f"http://{self.headers.get('Host','')}":
                    return self.send_json({"error":"Invalid origin"},403)
                path = urlsplit(self.path).path
                if path not in {"/api/demo/event", "/api/event"}:
                    return self.send_json({"error":"Not found"},404)
                if self.headers.get("Content-Type","").split(";")[0]!="application/json":
                    return self.send_json({"error":"JSON required"},415)
                length=int(self.headers.get("Content-Length","0"))
                if length<1 or length>32768:
                    return self.send_json({"error":"Invalid body length"},413)
                data=json.loads(self.rfile.read(length))
                if path == "/api/event" and hasattr(dashboard, "ingest_event"):
                    value,status=dashboard.ingest_event(data)
                elif path == "/api/demo/event" and hasattr(dashboard, "ingest_demo"):
                    value,status=dashboard.ingest_demo(data)
                else:
                    return self.send_json({"error":"This dashboard mode does not accept that event route"},403)
                return self.send_json(value,status)
            except (ValueError,sqlite3.Error,OSError,KeyError,TypeError):
                return self.send_json({"error":"Unable to process demo event"},400)

        def do_GET(self):
            parsed = urlsplit(self.path)
            try:
                if not self.allowed_host():
                    return self.send_json({"error":"Invalid host"},403)
                if parsed.path == "/api/config":
                    return self.send_json(dashboard.config() if hasattr(dashboard, "config") else {"mode":"demo","source_label":"Local audit database"})
                if parsed.path == "/api/overview":
                    return self.send_json(dashboard.overview())
                if parsed.path == "/api/calls":
                    args = parse_qs(parsed.query)
                    query = args.get("q",[""])[0][:128]
                    offset = max(0,min(int(args.get("offset",["0"])[0]), 10_000_000))
                    return self.send_json(dashboard.calls(query,offset))
                if parsed.path == "/api/detail":
                    args = parse_qs(parsed.query)
                    tenant,call = args.get("tenant",[""])[0],args.get("call",[""])[0]
                    if not tenant or not call or len(tenant)>128 or len(call)>128:
                        return self.send_json({"error":"Invalid call identifier"},400)
                    result = dashboard.detail(tenant,call)
                    return self.send_json(result if result is not None else {"error":"Call not found"},200 if result is not None else 404)
                if parsed.path == "/api/benchmarks":
                    return self.send_json(dashboard.benchmarks())
                if parsed.path == "/api/reviews":
                    return self.send_json(dashboard.reviews() if hasattr(dashboard, "reviews") else {"reviews": []})
                if parsed.path == "/api/metrics":
                    return self.send_json(dashboard.metrics() if hasattr(dashboard, "metrics") else {"status": 200, "text": "dashboard metrics are local-only"})
                assets = {"/":"index.html","/app.js":"app.js","/style.css":"style.css"}
                if parsed.path not in assets:
                    return self.send_json({"error":"Not found"},404)
                path = ASSETS / assets[parsed.path]
                self.send_bytes(path.read_bytes(),mimetypes.guess_type(path.name)[0] or "application/octet-stream")
            except (ValueError,sqlite3.Error,OSError,KeyError,TypeError):
                self.send_json({"error":"Unable to read dashboard data"},503)

        def send_json(self, value, status=200):
            self.send_bytes(json.dumps(value,ensure_ascii=True).encode(),"application/json; charset=utf-8",status)

        def send_bytes(self, data, content_type, status=200):
            self.send_response(status)
            self.send_header("Content-Type",content_type)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt, *args):
            pass  # Do not log call IDs or query terms.
    return Handler


def main():
    parser = argparse.ArgumentParser(description="VoiceGuard audit dashboard")
    parser.add_argument("--mode",choices=("demo","sqlite","api"),default=os.getenv("VOICEGUARD_DASHBOARD_MODE","sqlite"))
    parser.add_argument("--db",type=Path,default=ROOT/"audit.sqlite3")
    parser.add_argument("--api-base",default=os.getenv("VOICEGUARD_API_BASE_URL","http://127.0.0.1:8000"))
    parser.add_argument("--token",default=os.getenv("VOICEGUARD_DASHBOARD_TOKEN",""))
    parser.add_argument("--tenant",default=os.getenv("VOICEGUARD_DASHBOARD_TENANT",""))
    parser.add_argument("--host",default="127.0.0.1",help="bind address; keep loopback for local use")
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--enable-demo",action="store_true",help="allow synthetic simulated events to be written to the local database")
    args = parser.parse_args()
    try:
        if args.mode == "api":
            dashboard = ApiDashboard(args.api_base, args.token, args.tenant)
        else:
            dashboard = Dashboard(args.db,demo=args.enable_demo or args.mode == "demo")
            dashboard.overview()
        server = LocalHTTPServer((args.host,args.port),make_handler(dashboard))
    except (OSError,sqlite3.Error,ValueError) as exc:
        parser.exit(2,f"Cannot start dashboard: {type(exc).__name__}. Supply an existing compatible database with --db.\n")
    print(f"Dashboard: http://127.0.0.1:{server.server_port}/",flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
