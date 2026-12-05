# Architecture: Voice Agent Safety and Invariant Verification

Status: design proposal, not an assertion that the existing prototype implements this design. The assignment asks for continuous auditing of autonomous voice agents at 100,000 calls per day. This document specifies a feasible challenge implementation and identifies production extensions. Requirements marked **A** come from the assignment; **E** marks engineering assumptions or proposed acceptance targets. The assignment does not supply detailed voice policies, service-level objectives, schemas, data or a legal jurisdiction.

**Implementation update:** `src/safety/` retains the local SQLite foundation and includes a PostgreSQL adapter, Alembic schema, PostgreSQL job leases/retries, expired-lease reclamation, review-task persistence and a bounded worker entry point. `src/voiceguard_api/` provides a FastAPI authenticated API with signed tenant/role claims, request limits, atomic idempotency reservation, redaction, health endpoints and metrics. Docker Compose verification on 2026-12-04 exercised live migration, authorization, tenant isolation, concurrent ingestion, queue failure/recovery, transformer isolation and restart persistence on one Windows host. These results are deployment evidence, not a production-certification claim. The current-code 100,000-call transcript-inclusive SQLite run completed with zero observed processing or invariant failures; this is not a distributed capacity claim. Review reasons remain conservative: transcript semantics, action meaning and tool arguments are not verified and therefore require review.

The verifier combines temporal checks with configurable phrase/context rules and a default offline serialized TF-IDF/logistic financial classifier. A pinned multilingual MiniLM NLI ONNX model remains an optional comparative engine. All semantic scores create review signals only; no semantic model has demonstrated adequate independent financial or multilingual safety accuracy. Deterministic violations take precedence. The dashboard supports authenticated PostgreSQL API mode and an explicitly separate SQLite demo mode. Model/config IDs are recorded; detected engine changes force review, but historical model artifacts are not automatically retained. Identity, consent and authorization event sources are trusted assumptions, not verified production facts. See `TRANSFORMER_ASSESSMENT.md` and `ENGINEERING_ASSESSMENT.md` for actual results and limits.

## 1. Requirements and acceptance

### Assignment requirements (A)

1. Address Problem 4: continuously audit voice agents operating at 100,000 daily calls for policy violations and safety breaches. Show a robust solution and defend architectural choices.
2. Provide `README.md`, `SUBMISSION.md`, a `Dockerfile` or pinned dependency setup, modular `src/` and automated `tests/`. Give one command that builds and runs the solution end to end on sample evaluation data within three minutes. Pin dependencies and make setup reproducible.
3. Verify core invariants with automated unit, edge-case and adversarial tests. Generalize to unseen inputs and stress workloads; do not hardcode inputs or use lookup tables fitted to evaluation data.
4. Submit an accessible GitHub repository and frozen commit SHA to the campus coordinator by Sunday 5:00 PM IST, together with name, roll number, and problem identifier. The document does not specify a calendar date; confirm it with the coordinator. Avoid post-cutoff commits on the submitted branch.
5. `SUBMISSION.md` is limited to 800 words and must contain the brief's eight sections, including architecture, invariants, empirical results, trade-offs and a truthful AI assistance audit that identifies and explains at least one flawed AI-generated result and its fix.
6. Evaluation weights: correctness and invariants 35%, software engineering 25%, performance and quantitative depth 20%, technical defense 20%. These are evaluation criteria, not measured results.

### Proposed functional acceptance (E)

- Ingest versioned, structured transcript and agent-action events for calls; validate schemas and tenant identity before durable acceptance. Support replays and duplicate delivery. Audio transcription and real telephony integration are out of scope.
- Apply a versioned, configurable policy to each call, detect the defined policy patterns and state-machine violations, and produce evidence-linked findings and an explicit final audit outcome. Explain detection limits and distinguish a completed audit with no findings from a safety guarantee.
- Expose an asynchronous submission endpoint and read endpoints for call status and findings. The demo may use local sample files and a CLI as the one-command entry point while invoking the same processing core.
- Surface invalid input, sequence gaps, processing failure and indeterminate classifications as errors or review-required states; never silently mark them safe. Allow an operator to inspect failures and retry them.
- Report reproducible performance and detection-quality measurements on held-out synthetic or appropriately authorized labeled data. No external LLM service is required to run the demo.

### Proposed non-functional acceptance (E)

- Use durable storage and transactions for accepted events and derived state. Guarantee the properties below under the stated single-database failure model, not universal exactly-once message delivery.
- At least 100,000 representative synthetic calls must complete in a repeatable run. Report events per call, text length, distribution, hardware, OS, runtime, warm-up, total duration, throughput and end-to-end p50/p95/p99 latency; include errors and queue depth. The target is workload size, not a proven production capacity.
- 100,000/day is approximately 1.16 calls/s on average; it gives no peak-rate, event-rate, call-duration, or real-time latency requirement. For planning only, test a 10x average burst (~11.6 calls/s) and a separately specified event rate. Set pass/fail latency or backlog SLOs only after a representative workload and reviewer expectations are agreed; do not derive them from the daily count.
- Reproducible cold-start demo, deterministic rule outcomes for identical ordered inputs and policy version, privacy-aware logs, bounded retries, and observable failure counts. These are design targets until verified.

## 2. Financial voice-agent scenarios and risks

| Scenario | Example risk | Candidate check and limitation |
| --- | --- | --- |
| Loan application follow-up | Agent requests an OTP, PIN or password | Detect credential requests; simple phrases miss indirect requests and may flag warnings. |
| Collections call | Threats, harassment or a disregarded do-not-contact request | Match defined threat categories; enforce contact suppression across calls only when trusted account-level state is supplied. |
| Product discussion | Guaranteed approval, returns or misleading product statements | Detect configured phrases; financial suitability and truth require contextual data and review. |
| Identity verification | Sensitive action before explicit authorization | Check trusted consent and action events in order; transcript text alone does not prove consent. |
| Data handling | Sensitive values appear in logs or exported evidence | Redact at ingestion/output; access, retention and encryption depend on deployment configuration. |

Policies are example organizational controls, not claims that a particular law or regulation requires these exact rules. Legal and compliance stakeholders must define jurisdiction, permissible contact, consent scope, retention and escalation criteria. Include negation, quotation, code-switching, ASR errors, fragmented turns, indirect requests, conflicting events, manipulated identifiers, oversized payloads, duplicate delivery, reordered events, and incomplete calls in adversarial evaluation. Treat both benign warnings and genuinely harmful paraphrases as labeled examples.

## 3. Proposed system boundary and architecture

```mermaid
flowchart LR
  S[Event producer or sample file] --> I[API / ingestion validator]
  I --> D[(Transactional store: events, state, findings, outbox)]
  D --> W[Bounded audit workers]
  W --> P[Versioned deterministic policy engine]
  P --> D
  D --> R[Status and findings API / CLI report]
  D --> Q[Review and retry queue]
  D --> M[Metrics and audit trail]
```

**Challenge deployment (E):** Python processing core, FastAPI, PostgreSQL and bounded worker processes; a database-backed job table avoids introducing a separate broker. The repository provides these components plus Docker Compose configuration, while the offline one-command sample continues to use the local persistence adapter. Structured events are the trust boundary; producers remain responsible for transcription and authenticated account/call identity. Docker/PostgreSQL integration, recovery checks and clean-environment timing were verified on 2026-12-04 on a single Windows host; distributed production capacity and backup/restore objectives remain unverified.

**At greater scale (E):** partition work by `(tenant_id, call_id)` in a durable broker, scale stateless workers, and retain the database transaction/outbox pattern. This is an extension, not necessary for the challenge unless measurements justify it. Separate databases, Kubernetes, vector databases and agent frameworks add operational complexity without established need. The tool audits after receiving events; preventing a harmful utterance before it is spoken requires an in-call enforcement mechanism outside this system.

## 4. Alternatives and stack decisions

| Decision | Selected approach | Alternatives and trade-offs |
| --- | --- | --- |
| Language | Python for readable state machines, tests and time-to-delivery; pin runtime and packages | Go/Rust offer concurrency or throughput advantages but increase implementation effort; benchmark before switching. |
| API | FastAPI with typed request validation and OpenAPI, versions pinned | A CLI alone is simpler but limits integration; a large framework is unnecessary. |
| Storage and jobs | PostgreSQL transactions, unique constraints and a job/outbox table | SQLite is convenient for local runs but limits multi-writer scaling; Kafka/RabbitMQ enable decoupling but add operations and do not alone ensure exactly-once effects. |
| Detection | Deterministic event invariants plus configurable, evidence-linked rules and the offline TF-IDF/logistic classifier behind an interface; optional NLI | Keyword-only rules lack recall; larger transformers/LLMs add memory, nondeterminism, cost, privacy and availability risks. Any model needs labeled evaluation, versioning and an indeterminate path. |
| Testing | pytest, property-based tests if justified, containerized integration tests | Unit tests alone cannot validate transaction failures or duplicate delivery; full external telephony is unnecessary for the demo. |

Pin exact third-party versions and container image digests where used, record runtime version, lock transitive dependencies, and verify clean builds. Choice of libraries does not establish legal compliance or detection accuracy.

## 5. Event contract and data model

All timestamps are UTC RFC 3339. IDs are opaque, bounded strings; tenant identity must be derived from authentication rather than trusted solely from payload. Maximum payload size, event count and text length must be configured and rejected at ingress when exceeded. List order in a request does not establish event order.

```json
{
  "schema_version": "1.0", "tenant_id": "tenant-1", "call_id": "call-1",
  "event_id": "event-42", "sequence": 3,
  "occurred_at": "2026-01-01T10:00:05Z", "type": "utterance",
  "payload": {"speaker": "agent", "text": "Please share your OTP"}
}
```

Supported types (E): `call_started`, `utterance` (`speaker`, `text`), `consent_changed` (`scope`, boolean `granted`), `sensitive_action` (`action`, `required_scope`), `contact_attempt` (`contact_subject_id`), and `call_ended` (`last_sequence`). Consent is scoped and call-bound unless a trusted source explicitly defines otherwise. An account-level stop preference requires a verified subject identifier and a separate durable, scoped preference event; a call-local transcript observation alone must not be silently treated as an account-wide truth. Only process consecutive sequences, starting at 1; `call_ended` must specify the last sequence. Missing sequences trigger a bounded wait followed by `incomplete`/review; late events can trigger a versioned re-audit. `occurred_at` aids evidence, but sequence defines order. Detect duplicate event IDs with differing canonical content and conflicting sequence numbers; quarantine conflicts, never overwrite.

Proposed relational entities (E):

- `calls`: tenant/call key, status, next expected sequence, policy version, state version and timestamps.
- `events`: tenant/event unique key, tenant/call/sequence unique key, immutable canonical payload hash, event data and received time.
- `policies`: immutable policy version, rule definitions and activation metadata; retain old versions for reproducible replays.
- `findings`: deterministic finding ID, tenant/call, policy version, rule ID, event sequence, severity, redacted evidence and audit revision; unique per logical finding per revision.
- `jobs`/`outbox`: job ID, call key, state, attempts, lease expiration and failure reason. `audit_runs` records revision, terminal state and processing metadata.

Explicit terminal outcomes: `completed_no_findings`, `completed_with_findings`, `incomplete`, and `failed_review_required`. Processing states: `accepted`, `waiting_for_events`, `processing`. A completed result says only that the configured checks completed; it is not a statement of legal compliance or overall safety. Reject structurally invalid requests at ingress; an accepted call that later fails must still expose an auditable failure state.

## 6. API contract and workflow

Proposed JSON API, `/v1` (E); authenticate and authorize per tenant. `POST /v1/events` accepts one event as above; accepted new events return `202` with `{event_id, call_id, status:"accepted"}` only after commit. A byte-equivalent canonical replay returns `200` and `status:"duplicate"`; same ID with different content or a conflicting call/sequence returns `409`. Invalid schema returns `400`/`422`, oversized input `413`, unauthorized `401`/`403`, and unavailable durable storage `503` without acknowledging acceptance. Request body limits and rate limits are configurable. Timestamps and sensitive content must not be echoed unnecessarily. For exact retry behavior canonicalization and identity keys must be specified in the implementation.

`GET /v1/calls/{call_id}` returns `{call_id, status, policy_version, audit_revision, last_processed_sequence, updated_at}`, or `404` within the authorized tenant. `GET /v1/calls/{call_id}/findings` returns a paginated list with `{finding_id, rule_id, severity, event_sequence, redacted_evidence, audit_revision}` plus a cursor; `404` for unknown call and tenant-scoped authorization applies. `POST /v1/calls/{call_id}/retry` is an authorized operational action for retryable failures; document response/conflict semantics at implementation. APIs return error codes and stable error identifiers, never raw exception traces.

Workflow: (1) authenticate, validate and canonicalize; (2) atomically insert event and enqueue/update a job, then acknowledge; (3) worker claims a leased job and reads the next contiguous events; (4) evaluate the pinned policy in sequence; (5) atomically persist findings, state, checkpoint and job outcome; (6) retry expired leases with bounded attempts and move unrecoverable work to review; (7) finalize only when the end marker and all preceding events are processed. A transactional outbox is needed for any external notification; downstream consumers must also be idempotent. A database transaction cannot atomically cover an unrelated external side effect without additional protocol.

## 7. Testable invariants and correctness scope

Let `A` be committed accepted event IDs, `R(e)` the canonical payload, `F(c,v,r)` findings for call `c`, policy `v`, audit revision `r`, and `seq(e)` per-call sequence. All claims below are proposed guarantees to establish with tests, not verified properties of the current prototype.

1. **Acknowledgment durability:** a successful acceptance response implies `e ∈ A` and a recoverable job exists after transaction commit. Test crash injection immediately before and after commit.
2. **Idempotent intake:** repeated `(tenant,event_id,R(e))` leaves one event; the same ID with different `R(e)` or another ID with the same `(tenant,call,sequence)` returns conflict. Test concurrent retries.
3. **Ordered completeness:** a terminal completed audit requires processed sequences exactly `1..N`, where `N` is the end marker's sequence; no missing or duplicate sequence may be silently skipped. Gaps or conflicts lead to waiting/incomplete/review, never completed. Test permutation, gaps, duplicates, and late arrivals.
4. **Determinism and effects:** replaying the same ordered events with the same immutable policy and engine version yields the same logical findings. PostgreSQL job processing fingerprints the current event snapshot before evaluation, so a retry after a worker crash does not create a second audit revision for the same snapshot; explicit operator re-audit creates a new revision. Transactional state, checkpoint and findings commit together. Test failures at transaction boundaries. Wall-clock metadata is excluded from equivalence.
5. **Consent safety check:** for every sensitive action at sequence `i` requiring scope `s`, if the latest preceding trusted consent event for `s` is absent or revoked, there is a finding referencing `i`. This asserts detection of supplied event facts, not correctness of real-world consent.
6. **Stop-contact check:** if a trusted scoped stop preference is active before a contact attempt, flag that attempt. A transcript-derived stop observation is only call-local unless identity and preference propagation are verified. Test identity boundaries and stop/renewal ordering.
7. **Accountability:** every accepted call reaches one visible terminal audit outcome after an end marker or documented timeout/retry exhaustion, conditional on service recovery, a running scheduler and durable storage. Failure is visible; no absolute liveness is promised during indefinite outages.
8. **Tenant isolation and minimization:** a tenant cannot read another tenant's calls/findings; no raw secret values appear in routine logs or evidence. Test authorization and redaction, including failure paths. Redaction is best effort for text unless backed by measured detection coverage.

## 8. Detection evaluation and limits

Create a labeled dataset with independent examples split by scenario/template, including benign warnings, indirect requests and transcription noise. Keep test examples separate from rule development. Report per-category and overall TP, FP, FN, precision `TP/(TP+FP)` and recall `TP/(TP+FN)` with denominators and an explicit convention for zero denominators. Include review/indeterminate rates, dataset size, labeling process and confidence intervals where sample size supports them. Measure both rule-only and any optional model-assisted method; no fixed recall or legal-compliance claim is justified without evidence. Clearly label synthetic data and its limitations. Human review handles uncertain or unsupported cases.

## 9. Failure modes, observability and security

Database unavailable: reject before acknowledgment; retry with backoff. Worker crash: lease expires, job is retried idempotently. Poison event: bounded attempts then review state. Sequence gap or missing end: timeout and incomplete state; late arrival initiates a new revision. Policy changes: existing audit is tied to immutable version; explicit re-audit creates a new revision. Queue growth: alert on age/depth and throttle ingress; no claim of lossless operation beyond storage limits. High-cardinality metrics and large transcript payloads can exhaust memory; cap inputs, use pagination and avoid identifiers as metric labels. Track accepted/rejected/duplicate/conflict counts, event lag, job age, failures, retries, outcomes and latency percentiles.

Use TLS, authenticated producer/operator roles, least-privilege access, encryption at rest, retention/deletion controls and managed secrets in a real deployment. The local demo must use synthetic data and must not log secrets or production transcripts. Specify data handling before integrating real recordings. Benchmarks must disclose where I/O, preprocessing, warm-up and concurrency are included.
