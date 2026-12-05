# Engineering assessment and acceptance ledger

This file preserves earlier Bernoulli/NLI observations for comparison and adds the current financial-model selection and integration evidence below. It is an engineering assessment, not a production-safety certification.

**Production profile update:** the repository contains an optional FastAPI/PostgreSQL/Alembic profile, tenant/RBAC authentication, request limits, redaction, review-task persistence, PostgreSQL job leases/retries and process-isolated transformer support. On 2026-12-04 Docker Desktop 29.10.1 / Compose 5.8.1 verification passed on a single Windows host: migrations, API authorization, concurrent idempotency, queue recovery, transformer isolation, restart persistence and authenticated PostgreSQL dashboard flow were exercised. These are single-host release-gate results, not a production-readiness certification.

## Current semantic audit and model selection (2026-12-04)

The earlier hybrid NLI result was audited rather than accepted at face value. The pinned model's label mapping is explicit (`0=entailment`, `1=neutral`, `2=contradiction`); the low recall was primarily a domain/hypothesis mismatch on financial paraphrases and a mismatch between dataset policy aliases and runtime rule identifiers. The engine now merges semantic evidence by canonical policy, never suppresses deterministic findings, and treats model exceptions, uncertainty and incomplete evidence as `REVIEW_REQUIRED`.

The selected bounded approach is a serialized TF-IDF/logistic classifier trained only on v1 development and validation groups. It was selected over phrase rules and the NLI model using a new untouched v2 synthetic evaluation after model selection. v2 has 64 manually authored, synthetic, not independently adjudicated cases (four positive and four benign examples per policy, including English/Hinglish, negation and multi-turn cases), so it is evidence of engineering progress rather than a claim of real-world accuracy.

| Detector | v2 precision | v2 recall | v2 F1 | v2 false-negative rate | Runtime choice |
| --- | ---: | ---: | ---: | ---: | --- |
| Phrase baseline | 1.0000 | 0.0313 | 0.0606 | 0.9688 | retained as deterministic/transparent signal |
| Pinned NLI | 1.0000 | 0.0625 | 0.1176 | 0.9375 | optional comparative engine; not default |
| TF-IDF/logistic | 0.7500 | 0.8438 | 0.7941 | 0.1563 | default offline semantic review signal |

The classifier is not allowed to emit a semantic SAFE verdict. A focused warm benchmark scored 10,000 policy/text pairs at 28,095 scores/s with p50/p95/p99 0.0264/0.0768/0.1284 ms on this workstation, excluding database and worker costs. The exact outputs and dataset hashes are in `evaluation-results/financial-model-comparison.json`; v1 test results are retained only as development evidence because that split was previously inspected.

## Dashboard integration and consistency

The dashboard now has an authenticated API mode (`VOICEGUARD_DASHBOARD_MODE=api`) that proxies tenant-scoped FastAPI/PostgreSQL overview, search, detail, reviews and metrics calls. The service token is held by the dashboard server and is not sent to browser JavaScript. SQLite remains the explicit offline demo mode. During live verification, rapid three-event submission exposed two stale-read defects: active processing jobs retained an old snapshot, and the dashboard stopped polling at any existing report. The PostgreSQL store now requeues active jobs on later events, and the proxy waits for `last_processed_sequence >= submitted sequence`; the regression is covered by API and PostgreSQL tests. A final live call returned revision 3 with complete evidence and `REVIEW_REQUIRED`.

## Model alternatives

1. **Existing exact phrase/concept heuristic:** small, explainable and offline; brittle on paraphrases and negation.
2. **Multilingual pretrained transformer:** potentially richer semantics, but requires a compatible runtime, model weights, version pinning, substantial memory, and a relevant independently labeled multilingual validation set. No such assets or validated model are bundled; a larger model is not automatically safer.
3. **Serialized financial TF-IDF/logistic classifier (selected):** trained on grouped v1 development/validation cases, auditable and offline at inference with no sklearn runtime dependency. It is lighter and more domain-aligned than the NLI hypothesis matcher, but the corpus is synthetic and small; scores are not calibrated probabilities and it cannot automatically clear calls.

The implementation preserves the heuristic and combines it with the new classifier. It treats every model output as a review signal and deterministic state violations as authoritative. Missing model data, model exceptions, incomplete evidence and transcript uncertainty remain review-required. No external inference service is required. Model bytes are bundled, but old reports do not pin an engine/model hash; replaying old calls after a model update can alter results. Engine/model provenance and migration are unresolved.

## Held-out evaluation

`evaluation-results/semantic.json` was produced by `python evaluate_semantics.py`. The [deepset/prompt-injections](https://huggingface.co/datasets/deepset/prompt-injections) upstream Apache-2.0 train/test split contains 546 training and 116 held-out test examples (60 positive, 56 negative). Exact normalized cross-split overlap: zero; near-duplicate leakage was not measured. Labels were supplied externally and were not independently audited by this project. This is not a financial voice-call dataset.

| Signal detector | TP | FP | TN | FN | Precision | Recall | F1 | FN rate | Review rate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original phrase/concept baseline | 0 | 0 | 56 | 60 | undefined | 0.00 | 0.00 | 1.00 | 1.00 |
| Baseline plus offline classifier | 21 | 0 | 56 | 39 | 1.00 | 0.35 | 0.519 | 0.65 | 1.00 |

Precision 1.00 here means 21/21 on this small test, not a guarantee. The 39 missed signals still require review. The new triage placed 21 examples at P1 and 95 at P2, including 21 of 60 positives at P1; P0 had zero. All 116 required review. Automatic-safe coverage was zero and selective safe-error rate is undefined (no automatically cleared examples). Priority is an uncalibrated operational heuristic, not evidence that lower-priority cases are safe or may be discarded. Review workload has not been reduced; a trustworthy way to reduce it needs representative labels and calibrated selective risk.

No independent held-out financial promises, harassment, multilingual call, negation or long-conversation dataset is included. Adversarial Hindi and negation examples exist as regression tests, not an independently labeled accuracy evaluation. The independent dataset is narrow and the model misses most positives; do not claim broad contextual, multilingual or financial detection.

An **exploratory, non-deployed** threshold study (`tools/threshold_study.py`) trained on 440 upstream training rows and selected an operating threshold on 106 hash-grouped development rows to retain at least 90% development recall. On the same 116-row upstream test, this alternate model obtained TP/FP/TN/FN 50/10/46/10 (precision and recall both 0.833). The threshold is an operating point on an uncalibrated score, not probability calibration. The test results have now been inspected for both candidates; an independent new test set would be required to validate selection of this alternative. The deployed model and its 100% review policy were not changed based on the test outcome.

## Stress and failure checks

`evaluation-results/stress.json` records one local run, concurrently with the large benchmark. A burst of 128 calls on 16 threads completed at 89.55 calls/s, p50 6.54 ms, p95 872.89 ms and p99 1,302.79 ms, with no observed errors. Per-call timings begin when a worker starts, so they exclude the executor's waiting queue; all 128 tasks were submitted at once. This is not an open-loop production traffic test. Three single calls with 10, 50 and 100 events took 0.091, 0.662 and 1.760 seconds respectively; they show growing full-history replay cost, not isolated latency guarantees. Peak benchmark-process working set was approximately 30.3 MiB, excluding OS cache and the separate concurrently running process.

SQLite serializes writes and this implementation replays the whole history after each event. For longer calls total repeated work can grow approximately quadratically. A 10x increase in calls or call length therefore cannot be inferred from the short-call mean. The optional production profile adds PostgreSQL transactions, a durable job table with leases/retries/dead-letter state, review tasks and a process-isolated model adapter; live multi-worker, power-loss and restore drills still require a PostgreSQL/Docker environment. The local demo retains bounded HTTP admission and SQLite semantics. The 1,000,000-call workload has not been run.

The earlier heuristic-only persisted 100,000-call run measured 107.28 calls/s, p50/p95/p99 49.93/124.86/598.44 ms and peak working set 36.42 MiB. The final-code classifier-enabled 100,000-call run measured 116.77 calls/s, p50/p95/p99 46.53/124.62/487.13 ms and 36.97 MiB; both had zero detected invariant failures and unexpected duplicate accepts. Another classifier run measured 69.33 calls/s before a determinism fix and overlapped stress work. These single runs on an interactive machine are not controlled comparisons and do not isolate the classifier's effect. Full results and caveats are in `BENCHMARK_REPORT.md`.

## Acceptance status

| Requested area | Status and evidence |
| --- | --- |
| Contextual detection | Implemented as a bounded financial TF-IDF/logistic review signal plus optional NLI; v2 evidence is promising but synthetic/unreviewed, so independent production accuracy remains unverified. |
| Risk-aware review | Priorities use rule severity, uncertainty and financial category; every transcript remains under review because safe selective thresholds are not supported. Review workload remains 100% on the external test. |
| End-to-end demo | Implemented local browser workflow and structured/transcript event submission; inputs, including identity, are explicitly simulated. No audio pipeline. |
| Independent held-out evaluation | External prompt-injection test split and confusion matrices; independent financial, multilingual and long-call labels remain missing. |
| Reliability and scale | Local idempotency, bounded HTTP admission, backpressure, crash rollback and burst/long-call experiments; live PostgreSQL queue claim/lease/retry/dead-letter and worker restart drills pass. This remains a single-host validation; see benchmark report for the separate 100,000-call SQLite observation. |
| Production API and persistence | Implemented optional FastAPI, signed tenant/role claims, RBAC, request limits, redaction, PostgreSQL adapter, Alembic schema, review-task endpoints and leased retry queue. Live migration, authorization, tenant isolation, restart persistence and concurrent ingestion checks pass in Compose. |
| Verification | Provisioned run: 71 tests passed in 23.325 seconds with PostgreSQL enabled, including semantic classifier, authenticated API/RBAC/idempotency/review, dashboard contract, active-job requeue, security-helper, process-isolation and transformer tests. Standalone release tree: 64 passed and 7 ONNX-dependent tests explicitly skipped. |
| Submission | Candidate details, repository access, deadline date and final commit SHA remain for the candidate/coordinator. |

## Files added or modified in this work

- Backend and interface: `src/safety/classifier.py`, `src/safety/semantic.py`, `src/safety/engine.py`, `src/dashboard.py`, `dashboard/index.html`, `dashboard/app.js`, `dashboard/style.css`.
- Production profile: `src/voiceguard_api/`, `src/safety/postgres_store.py`, `src/safety/queue.py`, `src/safety/process_analyzer.py`, `src/safety_worker.py`, `requirements-production.txt`, `alembic.ini`, `migrations/`, `Dockerfile`, `docker-compose.yml`.
- Data and model: `data/deepset-train.jsonl`, `data/deepset-test.jsonl`, `data/injection-model.json`, `data/DATA_SOURCES.md`, `data/LICENSE-deepset.txt`.
- Financial evaluation corpus: `tools/generate_financial_dataset.py`, `data/financial_safety_v1.jsonl`, `data/financial_safety_v1.metadata.json` (synthetic and pending external review).
- Evaluation and reproducibility: `tools/fetch_external_dataset.py`, `tools/train_classifier.py`, `tools/threshold_study.py`, `evaluate_semantics.py`, `stress_validation.py`, `run_demo.py`, `evaluation-results/semantic.json`, `evaluation-results/threshold-study.json`, `evaluation-results/stress.json`, classifier benchmark JSON files, `tests/test_simulation.py`, `.python-version`, `pyproject.toml`.
- Documentation: `README.md`, `ARCHITECTURE.md`, `PLAN.md`, `SUBMISSION.md`, `BENCHMARK_REPORT.md`, `ENGINEERING_ASSESSMENT.md`.

## Deployment defects corrected during live verification

- The worker passed a string policy path to `Policy.load`; converting it to `Path` removed the startup crash.
- Production images omitted ONNX runtime/tokenizer dependencies; the Dockerfile now installs the pinned ONNX requirements.
- Cold transformer startup was counted against the short request timeout; an explicit child-process readiness handshake now separates model startup from inference timeout.
- The original active-job uniqueness constraint prevented a completed call from being enqueued again. Alembic migration `0002_active_job_uniqueness` replaced it with a partial unique index covering only queued/processing/retry jobs.
- The Compose dashboard previously served static files without a database. The optional `demo-ui` profile now seeds and runs the existing data-backed dashboard on a persistent SQLite volume; it is explicitly a local demo, not the PostgreSQL production UI.
- The first API-mode dashboard implementation returned an existing report revision before the worker processed the newly submitted event. The proxy now waits for the requested sequence, and ingestion requeues an active job whose snapshot became stale; regression coverage verifies both paths.
- The semantic NLI audit showed that correct label indices did not overcome domain mismatch and policy-ID aliasing. The default was changed to the smaller serialized financial classifier, with an untouched evaluation artifact and explicit no-auto-SAFE behavior.
