# Implementation and acceptance plan

This is a proposed plan. Existing `src/`, tests and benchmark are an earlier prototype; they do not satisfy the design below merely because these documents exist. Do not describe planned functionality as implemented.

Implementation update: the separate `src/safety/` package supplies local SQLite event persistence, deterministic replay, bounded threaded ingestion, policy snapshots and review-task records. The optional production profile supplies FastAPI authentication/RBAC, request limits, redaction, PostgreSQL persistence, Alembic migration, atomic idempotency, database-backed job leases/retries with expired-lease recovery and a worker entry point. Live PostgreSQL/Docker integration, dashboard API mode, queue recovery and restart persistence have now been verified on this workstation; this remains single-host evidence, not production certification.

Hybrid update: deterministic checks, a default offline TF-IDF/logistic financial classifier, optional multilingual NLI, phrase/Bernoulli baselines, priority triage and authenticated PostgreSQL dashboard workflow are implemented. The 2,000-case synthetic financial corpus has grouped development/validation/test metadata, and a separate untouched 64-case v2 evaluation is recorded; labels remain pending external review and are not independent evidence. Validated safe clearance, durable historic model pinning and distributed deployment verification remain open; see `ENGINEERING_ASSESSMENT.md`, `TRANSFORMER_ASSESSMENT.md` and `data/DATA_SOURCES.md`.

## Phase 0 — Resolve scope and establish baseline

1. Confirm the actual Sunday calendar date, allowed tooling, expected data/interface, access requirements and whether the organization supplies policies or evaluation fixtures. Record answers as assumptions until confirmed.
2. Review the existing prototype, capture its behavior and known limitations, then decide which code to retain. Keep the current sample runnable during migration.
3. Fix a Python runtime, dependency lock strategy and sample-data license/provenance. Define representative synthetic call length, event mix and burst pattern before setting performance thresholds.

Exit: external challenge requirements are traceable to tests or deliverables; assumptions and unanswered questions are explicit.

## Phase 1 — Contracts and deterministic policy core

1. Implement schema validation, bounded payloads, canonicalization, event ordering, consent scopes and explicit terminal states from `ARCHITECTURE.md`.
2. Implement versioned policy interfaces and a small configurable set of defensible financial safety checks. Separate state invariants from linguistic classification; return evidence and review-required results as appropriate.
3. Add unit, property and adversarial tests for duplicates, conflicting identifiers/sequences, gaps, consent revocation, stop-contact scope, negation, paraphrases, oversized inputs and deterministic replay. Prevent use of evaluation-specific lookup tables.

Exit: tests demonstrate the stated core invariants and explicitly document known detection misses. No unsupported safety guarantee is made.

## Phase 2 — Durable processing and interface

1. Add storage schema/migrations, transactional ingestion and job creation, unique constraints, bounded leases/retries, worker checkpoints and idempotent findings.
2. Add tenant-scoped API endpoints and documented error responses. Wire the sample CLI through the same core. Implement an explicit incomplete state and re-audit revision behavior.
3. Test parallel duplicate submissions, rollback, worker crash/restart, lease expiry, database outage, late arrivals and tenant isolation using a real transactional database. Security controls suitable for local demo must be distinguished from production controls.

Exit: accepted events and jobs survive restart within the stated failure model; retries do not create duplicate logical findings; errors are observable. Evidence: repeatable integration tests and documented limitations. **Verified:** live PostgreSQL/Alembic, authenticated API, tenant isolation, idempotency, queue recovery and dashboard API mode were exercised in Compose; SQLite remains the explicit offline mode.

## Phase 3 — Quality, performance and operational verification

1. Construct a labeled held-out dataset covering each policy, benign lookalikes, indirect phrasing and transcription noise. Record data source, labeling and split. Calculate TP/FP/FN, precision, recall and indeterminate rate by category.
2. Benchmark at least 100,000 representative synthetic calls plus a defined burst scenario; report throughput, end-to-end latency percentiles, failures, backlog, event/text sizes, environment, concurrency and repeated-run variability. Include ingestion and storage for the end-to-end run; distinguish an in-memory microbenchmark.
3. Stress input limits and downstream outage. Measure actual bottlenecks and document 10x limits and specific mitigations. Capture logs and metrics without leaking sensitive data.

Exit: runnable benchmark and honest quantitative report with assumptions, failures and observed limits. Do not substitute average daily rate for peak-capacity evidence. **Verified:** 2,000-case grouped corpus comparison, untouched 64-case v2 evaluation, classifier microbenchmark and prior 100,000-call benchmark are recorded; the v2 labels remain synthetic/unreviewed.

## Phase 4 — Release packaging and handoff

1. Verify pinned runtime and dependencies and a clean, reproducible one-command build/run of sample data within three minutes. Run unit and integration tests from documented commands.
2. Complete `README.md`, an at-most-800-word `SUBMISSION.md` with all eight mandated sections, and a truthful AI audit. Include actual numbers only and retain a clear list of limitations.
3. Add candidate identity, roll number, college and accessible repository URL. Confirm deadline date, test reviewer access, commit before cutoff, and communicate the exact frozen SHA and problem number to the coordinator. Since a commit cannot contain its own final hash without changing it, ask the coordinator how to reconcile the document's hash field with the separately submitted final SHA; do not claim the two coincide without verifying.
4. Prepare a defense: event ordering, deduplication and transactional boundaries; consent assumptions; accuracy metrics; failure handling; scaling bottlenecks; and what the auditor cannot guarantee.

Exit: clean-room execution and tests pass, the engineering report meets the word limit and all release details are verified. **Current evidence:** the provisioned suite passed 71 tests with PostgreSQL enabled; the standalone release tree passed 64 and skipped 7 explicit ONNX-dependent tests, `pip check` passes, and the one-command sample completed in 0.617 seconds wall time. Candidate identity/repository details remain external to the codebase.

## Acceptance traceability

| Assignment criterion | Planned evidence | Phase |
| --- | --- | --- |
| 100,000 daily calls and continuous safety audit | Representative workload, durable processing, status/finding outputs and measured results | 2–3 |
| Invariants and unseen/adversarial inputs | Automated invariant, failure injection and held-out tests | 1–3 |
| Reproducible single command under 3 minutes | Clean-environment timed run, pinned dependencies | 4 |
| Repository structure and 800-word report | Repository inspection and word count | 4 |
| Quantitative depth and defensible trade-offs | Labeled evaluation, benchmarks, limitations and architecture notes | 3–4 |
| Frozen SHA, coordinator submission and deadline | Verified commit, access and submission confirmation | 4 |

## Open decisions

- Which policy categories, consent scopes, geographies and languages apply? Is an annotated dataset or sample event format provided?
- Are voice audio, near-real-time intervention, external integrations or a specific API expected? The initial scope assumes structured events and post-event auditing.
- What peak arrival pattern, audit-latency objective, retention period and infrastructure are acceptable? The assignment specifies daily volume, not these parameters.
- Is Docker available to evaluators? What exact calendar date and coordinator process apply, including the target SHA field?
