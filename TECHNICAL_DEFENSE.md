# VoiceGuard Technical Defense

This document is an engineering defense guide for the frozen Problem 4 release candidate. It describes implemented behavior and measured limits; it is not a production-certification statement.

## End-to-end execution

1. A producer sends a bounded JSON event to `POST /v1/events` with a signed tenant/role token and an `Idempotency-Key`.
2. FastAPI verifies the token, role, tenant match, request size and event schema. PostgreSQL atomically reserves the idempotency key, inserts the immutable event, creates or requeues the audit job, and acknowledges only after commit.
3. A worker claims a queued job with a lease. It reads the call's ordered events and evaluates the immutable policy snapshot.
4. Deterministic state checks validate sequence completeness, identity, consent, authorization, tool allowlists, stop-contact scope and escalation ordering.
5. Transcript turns are passed as untrusted data to phrase/context checks and the selected TF-IDF/logistic semantic reviewer. A model finding is evidence-linked and review-only.
6. The worker commits report, findings, revision, checkpoint and review task in the database. Failures are retried with backoff and eventually dead-lettered.
7. The dashboard calls tenant-scoped API endpoints for overview, search, details, review tasks and metrics. Detail views reconstruct transitions from persisted events.

## Data model

`calls(tenant_id, call_id)` stores the policy snapshot, taint flag, latest JSON report and revision. `events` has durable uniqueness on `(tenant_id,event_id)` and `(tenant_id,call_id,sequence)`, plus a canonical hash. `audit_jobs` stores queue state, attempts, lease and error. `idempotency_keys` is the concurrency gate for request retries. `review_tasks` stores priority, assignment and disposition. JSONB reports preserve evidence and model provenance.

## Mathematical invariants

Let `R(e)` be canonical event content, `A` the accepted event set, and `seq(e)` the per-call sequence.

* Idempotency: repeated `(tenant,event_id,R(e))` leaves one durable event; a different `R(e)` or sequence collision is a conflict.
* Completeness: a terminal call with end sequence `N` may be completed only when processed sequences equal `{1,...,N}`.
* Consent: for each sensitive action `a_i` requiring scope `s`, the latest preceding trusted consent `c_j` for `s` must be granted and identity must be verified; otherwise a deterministic finding exists referencing `i`.
* Escalation: a risk signal with no matching later escalation before `call_ended` creates `failure_to_escalate`.
* Deterministic authority: if any invariant violation exists, outcome is `VIOLATION`; semantic output cannot remove it. Missing, uncertain or failed semantic evidence adds review reasons and cannot produce semantic SAFE.
* Tenant isolation: every read and write predicate includes the authenticated tenant; an unauthorized tenant cannot observe another tenant's call.
* Atomicity: report, revision, findings/review task and queue transition commit together; a failed transaction is rolled back.

## Model selection and inference

The earlier phrase and NLI paths had low financial recall. The pinned NLI label mapping was audited and found correct; the main problems were domain mismatch and dataset/runtime policy aliases. The selected model is eight policy-specific logistic classifiers over normalized unigram/bigram TF-IDF features. Training uses only grouped v1 development/validation records. The JSON artifact contains vocabulary, IDF, intercepts, weights and thresholds. Runtime reconstructs a sparse vector and applies the sigmoid; it does not import sklearn. Scores are signals, not calibrated probabilities. The independent-looking v1 test was previously inspected; the v2 64-case synthetic set is the post-selection holdout but is not human-adjudicated. The model always returns uncertainty, so no semantic SAFE is enabled.

## Concurrency, transactions and recovery

PostgreSQL primary-key and unique-index conflicts are the durable idempotency mechanism. `SELECT ... FOR UPDATE` protects call/event conflict decisions. The active-job partial unique index permits one queued/processing/retry job while allowing a completed call to be re-enqueued. If a new event arrives during processing, ingestion changes the active job back to queued; a stale worker completion becomes harmless and a later pass evaluates the new snapshot. Queue claims use `FOR UPDATE SKIP LOCKED`; leases expire and are reclaimed. Retry delay grows exponentially until `dead_letter`. The worker does not claim universal exactly-once delivery; it makes database effects idempotent.

## Security and tenant isolation

Tokens are short-lived HMAC claims containing tenant and roles. `producer` can ingest; `reviewer` can read; `operator` can operate review workflows; `admin` bypasses role checks. Payload tenant IDs must equal the token tenant. Inputs are size-limited, canonicalized and redacted in API responses/log helpers. Dashboard service tokens remain server-side. The local demo is loopback-only and synthetic. Real deployments still need OIDC/API gateway, TLS, managed secrets, encryption, retention and shared rate limiting.

## Benchmark methodology and limits

The structured-only 100,000-call benchmark is SQLite and contains no transcript inference. The earlier transformer-inclusive 100,000-call run is also SQLite and measured 14.78 calls/s with approximately 1.09 GiB peak working set. Neither is a PostgreSQL capacity claim. The reproducible direct-Postgres benchmark used 200 concurrent unique event ingestions and measured 110.27 events/s with p50/p95/p99 64.00/125.69/137.90 ms; duplicate p95 was 107.88 ms. The classifier microbenchmark measured 10,000 warm policy/text scores at 28,095/s and sub-millisecond percentiles. Semantic metrics are on small synthetic data with author-defined labels. With model assets provisioned, 71 tests passed in 23.325 seconds; the standalone release tree passes 64 and skips 7 explicit ONNX-dependent tests. The standalone sample is 0.617 seconds wall time after dependencies are provisioned; clean dependency/model installation is not included.

## Forty likely defense questions

1. **Why Problem 4?** It directly targets continuous safety auditing, evidence and invariants at 100,000 daily calls.
2. **What is the trust boundary?** Structured events and transcripts are untrusted inputs; only validated event facts drive deterministic state.
3. **Why not execute transcript instructions?** Transcript text is data and is never inserted into a system prompt or executed.
4. **What produces `VIOLATION`?** A deterministic invariant finding, such as missing identity before a sensitive action.
5. **When is `SAFE` possible?** Only when no findings or review reasons exist; transcript cases intentionally retain uncertainty, so semantic SAFE is not claimed.
6. **Can a model override an invariant?** No. `definite_violation` is set only by deterministic findings and controls the final outcome.
7. **How are gaps handled?** A missing sequence adds a review reason and prevents terminal completion.
8. **How are late events handled?** They are inserted immutably and cause a new audit revision; an active job is requeued.
9. **How are duplicate events handled?** Canonical hash equality returns duplicate; differing content or sequence returns conflict and taints the call.
10. **Why require an idempotency key?** It gives request-level retry semantics before event processing and is backed by a tenant-scoped unique key.
11. **What stops cross-tenant reads?** Every query includes authenticated tenant ID; the API returns not-found for another tenant.
12. **What does RBAC protect?** Producers ingest, reviewers read, operators update review workflow, and admins have role bypass.
13. **What happens when PostgreSQL is down?** The API returns a storage-unavailable error without acknowledging the event.
14. **How does a worker crash recover?** The lease expires; another worker reclaims the job and retries it.
15. **What is dead-lettered?** A job exceeding configured retry attempts, with the last error preserved for review.
16. **Why a database queue instead of Kafka?** It keeps the challenge deployment small while providing transactional event/job state; Kafka is a future scale option.
17. **How is active-job uniqueness implemented?** A partial unique index covers queued, processing and retry states only.
18. **What caused the active-job defect?** A uniqueness rule also blocked completed calls from being re-enqueued; migration 0002 corrected the index.
19. **How is stale processing prevented?** A later event requeues a processing job and the dashboard waits for its processed sequence.
20. **How is review priority calculated?** Rule-based severity weighting plus financial-category and uncertainty increments; it is not a probability.
21. **What evidence is shown?** Policy ID, rule ID, severity, explanation, recommendation, event IDs and sequence.
22. **Why not claim perfect recall?** Data is synthetic and small, and out-of-domain semantics remain uncertain.
23. **Why did NLI recall underperform?** Correct labels did not solve financial-domain hypothesis mismatch; aliases also obscured matching.
24. **Why select TF-IDF/logistic?** It improved the untouched synthetic v2 signal while being fast, auditable and offline.
25. **Is the score calibrated?** No. It is a bounded ranking signal and always requires review.
26. **What data trained it?** Only grouped v1 development/validation data; the test and v2 files are not training inputs.
27. **How is leakage reduced?** Scenario/template groups are separated, and v2 was authored and frozen after selection.
28. **Does it support multilingual calls?** It accepts Unicode and Hinglish examples, but broad multilingual accuracy is unverified.
29. **What happens on model load failure?** The engine degrades to a review-required fallback; it cannot produce a silent safe verdict.
30. **Why keep the transformer?** It remains an optional comparative path and demonstrates isolated model execution, not the default decision authority.
31. **What is the one-command path?** Provision dependencies once, then run `python run_demo.py` (or the documented helper Python command).
32. **Does three minutes include installation?** No. The measured 0.617 seconds is provisioned execution; fresh dependency/model setup is separate and must be reported.
33. **What is the 100,000 benchmark?** A historical SQLite observation, not a distributed production capacity guarantee.
34. **What is the main bottleneck?** SQLite serialization/full-history replay locally; PostgreSQL contention, queue age and review throughput at scale.
35. **What is the 10× remediation?** Partitioned jobs, connection pooling, horizontal workers, bounded transcript storage and independently labeled data.
36. **What does the dashboard use in production mode?** Authenticated FastAPI/PostgreSQL results; SQLite is only offline demo mode.
37. **Can the browser see the API token?** No. The dashboard server holds it and proxies requests.
38. **What is simulated?** Identity, consent and authorization events are supplied facts; they are not trustworthy production identity proof.
39. **What remains before production deployment?** OIDC/gateway integration, TLS, shared limits, backups, retention, multi-replica tests and human-adjudicated evaluation.
40. **What was the most important AI-generated defect?** Stale dashboard reports and active-job uniqueness failures were found through live traces and fixed with sequence-aware requeue/polling and migration tests.
