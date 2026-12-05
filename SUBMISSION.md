# Problem 4 — AI Voice Agent Safety & Invariant Verification

Candidate Name: Prakki Krishna Karthik
Institution & Roll Identifier: VIT Chennai | 23BCE1294
GitHub Repository Link: https://github.com/Prakki-Krishna-Karthik/voice-safety-auditor
Target Commit Hash: Pending final review (this preparation intentionally creates no commit)

## 1. Problem Definition

Audit autonomous financial voice-agent calls at 100,000 calls per day. The auditor validates events and transcripts, detects policy violations, preserves evidence, and never treats incomplete or uncertain evidence as safe. Real telephony, identity proof and regulatory certification are outside scope.

## 2. Solution Approach with Use Case

An authenticated producer submits versioned call events. PostgreSQL transactionally stores events and an audit job; a bounded worker replays contiguous sequences through deterministic policy/state checks and an offline TF-IDF/logistic semantic reviewer. A collections call with an unverified sensitive action produces an evidence-linked finding; a benign but ambiguous transcript remains `REVIEW_REQUIRED`. Duplicate and late events are idempotent and trigger a fresh audit revision when needed. The lightweight classifier was selected over phrase rules and the NLI hypothesis matcher on a separate untouched synthetic evaluation; semantic output never clears a call. SQLite remains the one-command offline adapter.

## 3. User Interface Design

The dashboard has authenticated PostgreSQL mode and separate SQLite demo mode. It displays outcomes, policy/severity breakdowns, searchable calls, evidence, state transitions, invariants, reviews, metrics and benchmarks. Simulated event submission is labeled; the service token stays server-side.

## 4. System Architecture & Technical Approach

FastAPI validates bounded JSON events and derives tenant identity from signed role claims. PostgreSQL/Alembic stores immutable events, idempotency reservations, audit revisions, findings and leased jobs. Workers use deterministic sequence replay and policy snapshots. For each policy, the classifier computes TF-IDF features and a logistic score from a serialized artifact trained only on grouped development/validation data; inference needs no sklearn runtime. Optional ONNX NLI inference is isolated and review-only. Evidence contains policy ID, severity, explanation, event IDs and disposition. Docker Compose runs PostgreSQL, API, worker and dashboard.

## 5. Invariants, Concurrency & Edge Conditions

For tenant `t`, event identity `e` and canonical payload `R(e)`: retries preserve one `(t,e,R(e))`; conflicts are rejected. A terminal audit requires exactly sequences `1..N`, where `N` is the end marker. Each sensitive action at sequence `i` must have preceding trusted identity and scoped consent, or a deterministic finding is mandatory. A risk signal without escalation remains review-required. Findings, checkpoints and jobs commit atomically. Leases, bounded retries and dead-letter handling recover crashes. Deterministic findings cannot be suppressed; model failure, uncertainty, gaps and incomplete evidence fail closed. Tests cover adversarial text, multilingual input, injection, duplicates, reordering, conflicts, concurrency, Unicode, process failure and tenant isolation.

## 6. Empirical Benchmarks & Performance Metrics

Environment: Windows 11, Ryzen 7 7735HS (16 logical CPUs), Docker Desktop 29.10.1, PostgreSQL 16.6; SQLite artifacts used Python 3.12.16 and the final direct-Postgres helper used Python 3.12.10. The historical structured-only SQLite workload measured 163.31 calls/s, p95 108.88 ms and p99 358.91 ms, with zero measured invariant failures; it had no transcript inference. The earlier transformer-inclusive SQLite run measured 14.78 calls/s with 1,089.1 MiB peak working set and is not a PostgreSQL capacity claim. The reproducible direct-Postgres benchmark accepted 200 events at 110.27 events/s, p50/p95/p99 64.00/125.69/137.90 ms. The selected classifier scored 10,000 warm pairs at 28,095/s, p50/p95/p99 0.0264/0.0768/0.1284 ms. On an untouched 64-case synthetic v2 set: precision 0.750, recall 0.844, F1 0.794, FNR 0.156. Labels are not independently adjudicated. With provisioned model assets, 71 tests passed in 23.325 seconds; the standalone release tree passed 64 and explicitly skipped 7 ONNX-dependent tests. The standalone sample completed in 0.617 seconds wall time after dependencies were provisioned.

## 7. Trade-Off Analysis & Scalability Limits

SQLite is simple and reproducible but serializes writes and replays call history. PostgreSQL removes that single-writer limit, but the current queue is database-backed and single-host validated; multi-replica rate limiting, backup/restore and distributed capacity require deployment work. The linear classifier is fast and auditable but has synthetic-data and multilingual-generalization limits. At 10× traffic, queue age, database contention, transcript size and review workload are bottlenecks; partitioned jobs, connection pooling, horizontal workers and independently labeled data are the remediation path. No automatic semantic SAFE decision is enabled.

## 8. AI Assistance Audit Log (Mandatory)

OpenAI Codex assisted implementation and review. Defects included policy-ID mismatches, duplicate/suppressed semantic evidence, an active-job uniqueness constraint blocking re-enqueue, and stale dashboard reports. Source inspection, database traces and regression tests led to explicit aliases, evidence unioning, a partial active-job index, active-snapshot requeue and sequence-aware polling. An early NLI tokenizer used the wrong padding ID; it was corrected and affected measurements discarded. No certification or perfect-detection claim is made.
