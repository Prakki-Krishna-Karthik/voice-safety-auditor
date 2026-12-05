# Production-oriented implementation status

This status is evidence-based. It distinguishes code present in the repository from capabilities verified on the current workstation.

| Capability | Implementation | Verification on this workstation |
| --- | --- | --- |
| FastAPI authenticated API | `src/voiceguard_api/` with signed expiring tenant/role claims | 4 API tests, including concurrent retry, pass |
| Tenant isolation/RBAC | Tenant derived from signed token; producer/reviewer/operator/admin roles | Cross-tenant and role tests pass locally |
| Request limits/rate limiting/idempotency | Body-size middleware, process-local limiter, durable SQLite/PostgreSQL idempotency tables | Local API tests pass; shared multi-replica rate limiting still belongs at the gateway |
| Sensitive-data redaction | Key-based and common OTP/card/ID/token patterns | Local redaction tests pass; not a complete privacy detector |
| PostgreSQL primary adapter | `src/safety/postgres_store.py` and Alembic migrations | Live PostgreSQL 16.6 container; `0002_active_job_uniqueness (head)` applied; four PostgreSQL integration tests pass |
| Durable jobs | `src/safety/queue.py`, leases, retries, exponential backoff and dead-letter state | Live claim/retry/dead-letter/lease-reclaim drill passed; worker restart recovered a queued call |
| Human review | Persistent `review_tasks`, list/update API and priority from audit report | SQLite/API workflow tests pass |
| ML isolation | `ProcessIsolatedAnalyzer`, timeout/recycle path and Docker resource limits | Docker worker used the pinned ONNX model; timeout-restart and fail-closed tests pass |
| Model versioning | Immutable manifest with model/tokenizer/policy hashes and verification tool | Manifest verification passes |
| Financial corpus | 2,000 synthetic cases, eight policy families, template-group splits | Generated and evaluated; labels pending external review |
| Semantic model selection | `src/safety/financial_classifier.py`, serialized logistic artifact, explicit policy aliases and fail-closed uncertainty | Untouched v2 (64 synthetic cases): precision 0.7500, recall 0.8438, F1 0.7941, FNR 0.1563; not human-adjudicated and not a production accuracy claim |
| Semantic inference cost | Pure-Python artifact inference with no runtime sklearn dependency | 10,000 warm scores: 28,095 scores/s; p50/p95/p99 0.0264/0.0768/0.1284 ms; classifier-only measurement |
| Final classifier regression | Same frozen v2 dataset hash, 1,000 warm scores | 20,265.64 scores/s; p50/p95/p99 0.0318/0.1277/0.2020 ms; `evaluation-results/financial-classifier-final-regression.json` |
| Safety authority | Deterministic invariants remain authoritative; model uncertainty cannot clear calls | Existing regression and adversarial tests pass |
| Full structured benchmark | Existing 100,000-call SQLite workload | Completed historically; not a PostgreSQL production-capacity claim |
| Full transcript benchmark | `benchmark-results/production-transformer-100000-final.json` completed: 100,000 calls / 300,000 events, 14.78 calls/s, p50/p95/p99 268.34/1,429.61/3,764.11 ms, 1,089.1 MiB peak working set, zero errors/invariant failures | SQLite workload only; not a PostgreSQL production-capacity claim |
| Docker deployment | Dockerfile and Compose services for PostgreSQL/API/worker plus mode-switching dashboard | Docker Desktop 29.10.1/Compose 5.8.1: API, worker, PostgreSQL and authenticated API-mode dashboard running; live/readiness/metrics checks pass |
| Image reproducibility | Dockerfile base and PostgreSQL image pinned by digest; Python package requirements pinned | `docker compose config --quiet` passed and all three application images rebuilt successfully after digest pinning |

## Live verification snapshot (2026-12-04)

- Services: `http://127.0.0.1:8000` (API), `http://127.0.0.1:8080` (authenticated API-mode dashboard in the verified run), PostgreSQL on `127.0.0.1:5432`.
- Authentication/RBAC/tenant isolation: cross-tenant writes returned 403, reviewer writes 403, cross-tenant reads 404, producer reads 403; 16 concurrent identical submissions produced one accepted result and 15 idempotent duplicates.
- PostgreSQL integration: 4/4 integration tests passed, including requeue of an active audit job when a later event arrives. The reproducible direct-store 200-event, 8-worker run in `evaluation-results/postgres-ingest-final.json` measured 110.27 events/s, p50/p95/p99 64.00/125.69/137.90 ms; 16/16 duplicate retries were duplicates (duplicate p95 107.88 ms).
- Queue/recovery: retry then dead-letter, expired lease reclaim, worker stop/start recovery, and PostgreSQL container restart persistence all passed. A completed job had one attempt and a persisted `REVIEW_REQUIRED` report after restart.
- Transformer: transcript call in the worker reported the pinned model engine and failed closed to `REVIEW_REQUIRED` on uncertainty; process timeout-restart tests passed.
- Complete provisioned suite: 71 tests passed in 23.325 seconds with PostgreSQL and model assets enabled. Standalone release tree: 64 tests passed and 7 model-dependent ONNX tests were explicitly skipped in 7.698 seconds; provisioning restores those tests.
- Clean sample: `run_demo.py` completed successfully in 0.617 seconds from the standalone release tree (the internal sample timer was 0.1463 seconds); dependencies were already provisioned.
- Dashboard: authenticated API mode returned `/api/config`, `/api/overview`, `/api/calls`, `/api/reviews`, `/api/metrics` and `/api/detail` backed by PostgreSQL. A three-event simulated call returned audit revision 3, `last_processed_sequence=3`, persisted evidence and `REVIEW_REQUIRED`; the dashboard token remained server-side.
- Dashboard persistence: the API-mode workflow survives dashboard container recreation because source-of-truth records are in PostgreSQL; SQLite remains only the explicitly selected offline demo mode.
- Dashboard consistency defect fixed: a prior report revision is no longer returned as the result of a newly submitted event; the proxy waits for the requested sequence, and the store requeues active snapshots when later events arrive.

## Required local installations

The offline demo needs Python 3.12 and the ONNX requirements. The production API dependencies are pinned in `requirements-production.txt` and install successfully in a clean Python 3.12 environment with `pip check` passing. Docker Desktop with Compose is now the verified live integration path; PostgreSQL 16 can also be supplied directly with `VOICEGUARD_TEST_POSTGRES_DSN`.

The code is production-oriented but is not certified production-ready: the live single-host checks above do not establish multi-replica rate limiting, backup/restore objectives, distributed capacity, or independently adjudicated semantic accuracy. The v2 dataset is synthetic and unreviewed; automatic semantic SAFE clearance remains disabled.
