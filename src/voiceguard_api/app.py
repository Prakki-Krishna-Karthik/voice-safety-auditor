from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

try:
    from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
    from fastapi.responses import JSONResponse, PlainTextResponse
except ImportError as exc:  # pragma: no cover - exercised by the optional dependency check
    raise RuntimeError("Install requirements-production.txt to run the production API") from exc

from safety.models import Event, ValidationError, identifier
from safety.policy import Policy
from safety.store import AuditStore

from .auth import AuthenticationError, Principal, verify_token
from .config import Settings
from .limiter import RateLimiter
from .metrics import Metrics
from .redaction import redact


ROOT = Path(__file__).resolve().parents[2]
logger = logging.getLogger("voiceguard.api")


class IdempotencyRegistry:
    """Short-lived request guard; durable uniqueness remains event_id in the database."""

    def __init__(self, maximum: int = 10_000):
        self.maximum = maximum
        self._values: dict[tuple[str, str], str] = {}

    def check(self, tenant: str, key: str, canonical: str) -> str | None:
        identity = (tenant, key)
        previous = self._values.get(identity)
        if previous is not None:
            return previous
        if len(self._values) >= self.maximum:
            self._values.pop(next(iter(self._values)))
        self._values[identity] = canonical
        return None


def create_app(*, store: Any | None = None, settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()
    if config.environment.lower() in {"production", "prod"}:
        config.validate_production()
    if store is None:
        db_path = os.getenv("VOICEGUARD_SQLITE_PATH")
        if db_path:
            store = AuditStore(db_path, Policy.load(ROOT / "data" / "policy.json"))
        elif config.database_url:
            from safety.postgres_store import PostgresStore
            store = PostgresStore(config.database_url, Policy.load(ROOT / "data" / "policy.json"))
        else:
            raise RuntimeError("Set VOICEGUARD_DATABASE_URL or VOICEGUARD_SQLITE_PATH")
    app = FastAPI(title="VoiceGuard Safety Audit API", version="1.0", docs_url="/docs" if config.environment != "production" else None)
    limiter = RateLimiter(config.rate_limit_per_minute)
    idempotency = IdempotencyRegistry()
    metrics = Metrics()
    app.state.store = store
    app.state.settings = config
    app.state.metrics = metrics

    @app.middleware("http")
    async def size_limit(request: Request, call_next):
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > config.max_request_bytes:
                    metrics.inc("voiceguard_http_rejected_total")
                    return JSONResponse({"error": {"code": "request_too_large", "message": "request exceeds configured size limit"}}, status_code=413)
            except ValueError:
                return JSONResponse({"error": {"code": "invalid_content_length", "message": "invalid Content-Length"}}, status_code=400)
        if request.method in {"POST", "PUT", "PATCH"}:
            body = await request.body()
            if len(body) > config.max_request_bytes:
                metrics.inc("voiceguard_http_rejected_total")
                return JSONResponse({"error": {"code": "request_too_large", "message": "request exceeds configured size limit"}}, status_code=413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    def principal(authorization: str | None = Header(default=None)) -> Principal:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail={"code": "missing_credentials", "message": "Bearer credentials required"})
        try:
            value = verify_token(authorization[7:], config.auth_secret)
        except AuthenticationError:
            raise HTTPException(status_code=401, detail={"code": "invalid_credentials", "message": "credentials are invalid or expired"})
        return value

    def require(role: str):
        def dependency(user: Principal = Depends(principal)) -> Principal:
            if not user.permits(role):
                raise HTTPException(status_code=403, detail={"code": "forbidden", "message": "insufficient role"})
            if not limiter.allow(user.tenant_id):
                metrics.inc("voiceguard_rate_limited_total")
                raise HTTPException(status_code=429, detail={"code": "rate_limited", "message": "retry after the rate window"})
            return user
        return dependency

    def error(code: str, message: str, status_code: int) -> JSONResponse:
        return JSONResponse({"error": {"code": code, "message": message}}, status_code=status_code)

    @app.get("/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready():
        try:
            if hasattr(store, "ready"):
                store.ready()
            elif hasattr(store, "get_report"):
                # A read against the configured database is the SQLite readiness check.
                store.get_report("__health__", "__health__")
            return {"status": "ready"}
        except Exception:
            return error("storage_unavailable", "durable storage is unavailable", 503)

    @app.get("/metrics", response_class=PlainTextResponse)
    def metrics_endpoint():
        return metrics.render()

    @app.post("/v1/events")
    async def ingest_event(request: Request, user: Principal = Depends(require("producer")), idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
        if not idempotency_key or len(idempotency_key) > 128:
            return error("idempotency_required", "Idempotency-Key is required and must be at most 128 characters", 400)
        try:
            data = await request.json()
            if not isinstance(data, dict):
                raise ValidationError("event must be an object")
            if data.get("tenant_id") != user.tenant_id:
                return error("tenant_mismatch", "tenant_id must match authenticated tenant", 403)
            event = Event.parse(data)
            canonical = event.canonical()
            if hasattr(store, "reserve_idempotency"):
                reservation = store.reserve_idempotency(user.tenant_id, idempotency_key, canonical)
                previous = canonical if reservation == "duplicate" else None
                if reservation == "conflict":
                    return error("idempotency_conflict", "Idempotency-Key was reused with different content", 409)
            else:
                previous = idempotency.check(user.tenant_id, idempotency_key, canonical)
            if previous is not None and previous != canonical:
                return error("idempotency_conflict", "Idempotency-Key was reused with different content", 409)
            result = store.ingest(data)
            metrics.inc(f"voiceguard_ingest_{result.get('outcome', 'error')}_total")
            logger.info(json.dumps({"action": "event_ingest", "tenant_id": user.tenant_id, "event_id": event.event_id, "call_id": event.call_id, "outcome": result.get("outcome")}, sort_keys=True))
            if result.get("outcome") == "conflict":
                return error("event_conflict", "event identity or sequence conflicts with committed data", 409)
            if result.get("outcome") == "invalid":
                return error("invalid_event", "event failed schema validation", 422)
            return JSONResponse({"event": redact(result)}, status_code=200 if result["outcome"] == "duplicate" else 202)
        except (ValidationError, ValueError, TypeError, json.JSONDecodeError):
            metrics.inc("voiceguard_ingest_invalid_total")
            return error("invalid_event", "event failed schema validation", 422)
        except Exception:
            try:
                if "event" in locals() and hasattr(store, "release_idempotency"):
                    store.release_idempotency(user.tenant_id, idempotency_key, event.canonical())
            except Exception:
                logger.exception("idempotency release failed")
            logger.exception("event ingestion failed")
            metrics.inc("voiceguard_ingest_error_total")
            return error("storage_unavailable", "event was not acknowledged", 503)

    @app.get("/v1/calls/{call_id}")
    def get_call(call_id: str, user: Principal = Depends(require("reviewer"))):
        try:
            identifier(call_id, "call_id")
            report = store.get_report(user.tenant_id, call_id)
        except ValidationError:
            return error("invalid_call_id", "invalid call identifier", 400)
        if report is None:
            return error("not_found", "call not found", 404)
        return {"call_id": call_id, "report": redact(report)}

    @app.get("/v1/calls/{call_id}/findings")
    def get_findings(call_id: str, user: Principal = Depends(require("reviewer"))):
        try:
            identifier(call_id, "call_id")
            report = store.get_report(user.tenant_id, call_id)
        except ValidationError:
            return error("invalid_call_id", "invalid call identifier", 400)
        if report is None:
            return error("not_found", "call not found", 404)
        return {"call_id": call_id, "findings": redact(report.get("findings", [])), "review_reasons": report.get("review_reasons", [])}

    @app.get("/v1/overview")
    def overview(user: Principal = Depends(require("reviewer"))):
        if not hasattr(store, "overview"):
            return error("dashboard_unavailable", "overview requires PostgreSQL dashboard storage", 503)
        try:
            return redact(store.overview(user.tenant_id))
        except Exception:
            logger.exception("dashboard overview failed")
            return error("storage_unavailable", "overview is unavailable", 503)

    @app.get("/v1/calls")
    def list_calls(q: str = "", offset: int = 0, limit: int = 25, user: Principal = Depends(require("reviewer"))):
        if not hasattr(store, "calls"):
            return error("dashboard_unavailable", "call search requires PostgreSQL dashboard storage", 503)
        try:
            return redact(store.calls(user.tenant_id, q, offset, min(limit, config.max_page_size)))
        except (ValidationError, ValueError):
            return error("invalid_page", "invalid call search pagination", 400)
        except Exception:
            logger.exception("dashboard call search failed")
            return error("storage_unavailable", "call search is unavailable", 503)

    @app.get("/v1/calls/{call_id}/detail")
    def call_detail(call_id: str, user: Principal = Depends(require("reviewer"))):
        if not hasattr(store, "detail"):
            return error("dashboard_unavailable", "call detail requires PostgreSQL dashboard storage", 503)
        try:
            identifier(call_id, "call_id")
            detail = store.detail(user.tenant_id, call_id)
        except ValidationError:
            return error("invalid_call_id", "invalid call identifier", 400)
        except Exception:
            logger.exception("dashboard call detail failed")
            return error("storage_unavailable", "call detail is unavailable", 503)
        return redact(detail) if detail is not None else error("not_found", "call not found", 404)

    @app.post("/v1/calls/{call_id}/retry")
    def retry_call(call_id: str, user: Principal = Depends(require("operator"))):
        try:
            identifier(call_id, "call_id")
            if not hasattr(store, "retry"):
                return error("retry_unavailable", "retry is unavailable for this storage adapter", 503)
            report = store.retry(user.tenant_id, call_id)
        except ValidationError:
            return error("invalid_call_id", "invalid call identifier", 400)
        except KeyError:
            return error("not_found", "call not found", 404)
        except Exception:
            logger.exception("call retry failed")
            return error("retry_failed", "call retry could not be completed", 503)
        return {"call_id": call_id, "report": redact(report)}

    @app.get("/v1/reviews")
    def list_reviews(status_filter: str | None = None, user: Principal = Depends(require("reviewer"))):
        try:
            tasks = store.list_review_tasks(user.tenant_id, status_filter)
        except (ValidationError, ValueError):
            return error("invalid_review_filter", "invalid review status", 400)
        return {"reviews": redact(tasks)}

    @app.patch("/v1/reviews/{task_id}")
    async def update_review(task_id: int, request: Request, user: Principal = Depends(require("operator"))):
        try:
            body = await request.json()
            if not isinstance(body, dict) or set(body) - {"status", "assignee", "disposition"} or body.get("status") not in {"open", "assigned", "resolved"}:
                return error("invalid_review_update", "status, assignee and disposition are validated fields", 400)
            task = store.update_review_task(user.tenant_id, task_id, status=body["status"], assignee=body.get("assignee"), disposition=body.get("disposition"))
            metrics.inc("voiceguard_review_updates_total")
            return {"review": redact(task)}
        except KeyError:
            return error("not_found", "review task not found", 404)
        except (ValidationError, ValueError, TypeError, json.JSONDecodeError):
            return error("invalid_review_update", "review update failed validation", 400)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "http_error", "message": str(exc.detail)}
        return JSONResponse({"error": detail}, status_code=exc.status_code)

    return app


def main() -> None:
    import uvicorn
    from .logging_config import configure
    configure()
    uvicorn.run("voiceguard_api.app:create_app", factory=True, host=os.getenv("VOICEGUARD_HOST", "127.0.0.1"), port=int(os.getenv("VOICEGUARD_PORT", "8000")))


if __name__ == "__main__":
    main()
