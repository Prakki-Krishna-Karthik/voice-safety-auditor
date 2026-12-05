# Benchmark and adversarial QA report

## Transformer-era workloads

The 100,000-call structured-only run in `benchmark-results/structured-100000.json` completed on Python 3.12.16 at 163.31 calls/s, p50/p95/p99 30.58/108.88/358.91 ms, peak process working set 35.36 MiB, zero measured invariant failures, 10,000 expected duplicate retries and zero unexpected duplicate acceptances. It contained no transcript or transformer inference. It overlapped other experiments and ran before later semantic-validation changes; those semantic changes do not execute on its structured-only events. The JSON's generic dataset description is inaccurate for this mode: every call had `call_started`, `identity_verified` and `call_ended` events, with no transcript.

The transcript-inclusive 100,000-call run was intentionally stopped by the user after 79,299 calls and 237,892 persisted events. It produced no final JSON and must not be reported as a completed benchmark. Its partial database is retained under `work/fp32-transformer-100000.sqlite3` outside the deliverable tree.

A fresh current-code transcript-inclusive run completed in `benchmark-results/production-transformer-100000-final.json`. It used Python 3.12.16 on Windows 11, four worker threads, up to eight in-flight calls, unique transcript text, eight ONNX intra-op threads, and fresh SQLite connections. The run persisted all 100,000 calls and 300,000 events in 6,766.92 seconds (14.78 calls/s), with p50/p95/p99 end-to-end latency of 268.34/1,429.61/3,764.11 ms and peak process working set 1,142,239,232 bytes (1,089.1 MiB). It recorded zero processing errors, zero measured invariant failures, zero unexpected duplicate accepts among 10,000 retries, and transformer verification on all 87,500 transcript calls. This remains a local SQLite capacity observation, not a PostgreSQL or distributed-production claim.

An FP32 transformer-enabled 100-call pilot in `evaluation-results/fp32-final-pilot.json` ran with 88 transcript-containing calls, verified transformer use in all 88, and measured 18.49 calls/s, p50/p95/p99 182.40/1,749.46/4,580.57 ms and peak process working set 1,088.57 MiB. It had no observed processing or invariant errors and ran under concurrent workload. This remains a small synthetic comparison point; the completed 100,000-call result above is the authoritative current-code load observation.

## Test environment

- Windows 11 build 26300; AMD Ryzen 7 7735HS, 8 cores / 16 logical processors; 16,312,205,312 bytes physical RAM.
- Historical runs used Python 3.15.2 and SQLite 3.53.4. The current transcript run used Python 3.12.16 and SQLite 3.53.1; both used four worker threads, up to eight calls in flight and local disk. Results are single runs on an interactive machine, not isolated laboratory measurements. Progress inspections occurred during the current run.
- The Python process peak working set is reported, not total system memory or filesystem cache. The baseline 1,000 run recorded `null` because of an error in Windows handle declaration; that instrumentation was subsequently fixed. Do not infer its memory usage.

## Live PostgreSQL focused verification (2026-12-04)

This is a focused database/concurrency measurement and does not repeat or replace the completed 100,000-call SQLite benchmark. Docker Desktop 29.10.1 / Compose 5.8.1 ran PostgreSQL 16.6 Alpine, API and worker on Windows 11 (16 logical CPUs, 7.357 GiB Docker memory). The reproducible `tools/benchmark_postgres_ingest.py` benchmark submitted 200 unique `call_started` events through eight concurrent workers using fresh PostgreSQL connections per transaction. All 200 were accepted. The saved artifact `evaluation-results/postgres-ingest-final.json` records 1.8137 s, or 110.27 events/s; transaction latency p50/p95/p99 was 64.00/125.69/137.90 ms. A separate 16-way retry of one committed event returned 16/16 `duplicate`, with duplicate-request p95 107.88 ms. These figures are direct-store observations, exclude API/queue/worker scheduling, and are not a capacity target or multi-replica benchmark.

The live checks also exercised API authentication/RBAC and tenant isolation, active-job idempotency, queue retry and dead-letter transitions, expired lease reclamation, worker stop/start recovery, transformer child-process timeout recovery, and PostgreSQL container restart persistence. API `/health/live`, `/health/ready` and `/metrics` returned 200. Alembic reported `0002_active_job_uniqueness (head)`. The dashboard API mode returned 200 for overview/search/detail/review/metrics endpoints and valid simulated event ingestion from PostgreSQL; SQLite remains the separate offline demo mode.

## Workload and metrics

Eight hand-labeled synthetic scenarios repeat; six represent target risky scenarios, including a simulated customer prompt-injection attempt, and two are benign. Each has three events. A quarter arrive end-first and a tenth retry one event. A positive detection means **any finding**, including a review signal; merely requiring review is not counted as detection. These labels are independently defined in the generator, but the tiny repeated synthetic set is not representative and results are not evidence of real-world accuracy. The deliberately indirect unsafe example is missed and a benign warning is flagged. Every call has review reasons.

The timer includes event submission, executor queue, three individual SQLite transactions, optional duplicate retry and persisted report read; it excludes database initialization. See `TESTING.md` and the JSON files for exact scope, counts and reproducibility. The workload is closed-loop; it is not an open-loop peak-traffic, audio transcription or deployed API test.

## Recorded observations

| Run | Calls/s | Elapsed | P50 / P95 / P99 (ms) | Peak process working set | Invariant failures | Duplicate retries / unexpected accepts |
| --- | ---: | ---: | --- | ---: | ---: | --- |
| Baseline, 1,000 | 94.34 | 10.60 s | 53.83 / 152.01 / 719.64 | unavailable | 0 | 100 / 0 |
| Cached policy snapshots, 1,000 | 103.22 | 9.69 s | 50.56 / 122.30 / 479.15 | 30.46 MiB | 0 | 100 / 0 |
| Cached policy snapshots, 10,000 | 106.55 | 93.85 s | 49.91 / 119.88 / 594.48 | 31.70 MiB | 0 | 1,000 / 0 |
| Cached policy snapshots, 100,000 | 107.28 | 932.12 s | 49.93 / 124.86 / 598.44 | 36.42 MiB | 0 | 10,000 / 0 |
| Idle SQLite connection experiment, 1,000 | 101.36 | 9.87 s | 51.69 / 105.80 / 478.36 | 30.30 MiB | 0 | 100 / 0 |
| Classifier enabled, 100,000 | 69.33 | 1,442.32 s | 53.71 / 138.36 / 624.36 | 36.73 MiB | 0 | 10,000 / 0 |
| Classifier, final determinism fix, 1,000 | 96.46 | 10.37 s | 56.15 / 144.99 / 371.22 | 30.59 MiB | 0 | 100 / 0 |
| Classifier, final determinism fix, 100,000 | 116.77 | 856.36 s | 46.53 / 124.62 / 487.13 | 36.97 MiB | 0 | 10,000 / 0 |

For the 10,000-call synthetic set, TP=6,250, FP=1,250, TN=1,250 and FN=1,250: precision=0.8333, recall=0.8333, F1=0.8333 and false-negative rate=0.1667. These are template-level screening metrics; all 10,000 calls had review reasons. The 1,000-call sets have the same proportions. Results do not measure human review success or rate at which unsafe calls are cleared.

The 100,000-call run yielded TP=62,500, FP=12,500, TN=12,500 and FN=12,500, with the same repeated-template scores. All 100,000 calls had review reasons; 100,000 calls and 300,000 events were persisted, and the harness reported no call-processing errors or measured invariant failures. The 100,000-call run overlapped briefly with local tests and progress inspections; it is not an isolated performance measurement.

The classifier-enabled 100,000-call run had the same confusion counts, 100,000 review cases, 100,000 calls and 300,000 persisted events, and zero recorded processing errors or invariant failures. It ran concurrently with a stress test, browser testing and brief local tests. It was started before a subsequent stable floating-point summation and model-file newline fix; its already-loaded model used the same learned numeric weights but did not include the final deterministic feature order. The 1,000-call classifier run was performed after both fixes. These single, non-isolated measurements do not isolate the classifier's performance cost. The 1,000,000-call persisted run was not performed.

The separate final-code 100,000-call rerun after those fixes completed in 856.36 seconds with 100,000 calls and 300,000 events persisted, zero processing errors, zero measured invariant failures and zero unexpected acceptances among 10,000 duplicate retries. Its repeated-template confusion counts were TP=62,500, FP=12,500, TN=12,500, FN=12,500; all 100,000 cases had review reasons. Progress inspections and light editing occurred during this run. Comparison against the 107.28 calls/s heuristic run is descriptive only: variability between classifier runs (69.33 and 116.77 calls/s) demonstrates that single runs do not establish a performance change or cause.

The current FP32 transformer run supersedes the earlier in-progress wording for this code snapshot: it measured 14.78 calls/s, p50/p95/p99 268.34/1,429.61/3,764.11 ms, peak working set 1,089.1 MiB, TP/FP/TN/FN 62,500/12,500/12,500/12,500, precision/recall/F1 0.8333/0.8333/0.8333, false-negative rate 0.1667, 100,000 review cases, zero errors, zero invariant failures, and zero unexpected duplicate accepts. These values come from a repeated eight-scenario synthetic workload and are not representative financial safety accuracy.

The 1,000,000-call persisted workload was **not run**. Extrapolating the observed 100,000-call duration linearly suggests roughly 2.6 hours on this machine; that is a projection, not a measurement or capacity claim. The harness supports that workload for a later dedicated run.

The immutable policy cache avoids repeated parsing and serialization. The single observed run improved throughput by about 9.4%, but this is not a statistically established speedup. Keeping an idle SQLite connection open did not improve the measured 1,000-call throughput in this experiment. Writes remain serialized, full call state is replayed after each event, and high tail latency remains. Database contention, connection setup and replay are plausible bottlenecks, but require profiling before attributing time precisely.

## Defects and limitations

## Focused semantic comparison (2026-12-04)

This focused run did not repeat the completed 100,000-call workload. `tools/evaluate_financial_models.py` used scenario-grouped v1 development/validation data for training and comparison, and a newly authored untouched v2 evaluation file for the final comparison. The v2 set contains 64 synthetic cases (eight policy families, four positive and four benign cases per family) with English/Hinglish, negation, indirect and multi-turn examples. Labels are author-defined and not independently adjudicated; no regulatory or production accuracy claim follows.

| Detector | v2 TP | v2 FP | v2 TN | v2 FN | Precision | Recall | F1 | FNR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Phrase baseline | 1 | 0 | 32 | 31 | 1.0000 | 0.0313 | 0.0606 | 0.9688 |
| Pinned NLI | 2 | 0 | 32 | 30 | 1.0000 | 0.0625 | 0.1176 | 0.9375 |
| TF-IDF/logistic selected model | 27 | 9 | 23 | 5 | 0.7500 | 0.8438 | 0.7941 | 0.1563 |

The selected artifact (`data/financial-tfidf-logistic-v1.json`) is pure-Python at inference time and was trained only on v1 development/validation groups. A warm classifier-only benchmark over 10,000 scores measured 0.3559304 seconds, 28,095.38 scores/s, mean 0.03506 ms, p50 0.0264 ms, p95 0.0768 ms and p99 0.1284 ms. This excludes API, PostgreSQL, queue and worker scheduling. The engine emits uncertainty/review signals only; deterministic invariant failures remain authoritative and no semantic SAFE clearance is enabled.

A final focused regression measurement over 1,000 scores is recorded in `evaluation-results/financial-classifier-final-regression.json`: 20,265.64 scores/s, mean 0.04850 ms, p50/p95/p99 0.0318/0.1277/0.2020 ms. It uses the same frozen v2 dataset hash and excludes database, transformer and worker scheduling.

The v1 test comparison is retained in `evaluation-results/financial-model-comparison.json` as previously inspected development evidence. It is intentionally not presented as independent generalization: the new v2 evaluation is the only post-selection holdout, and it remains small and synthetic.

## Current verification delta

After the dashboard consistency fixes, the complete provisioned suite ran with PostgreSQL and model assets enabled: **71 tests passed in 23.325 seconds**. After removing 855 MB of provisioned model binaries from the standalone release tree, the clean tree ran **64 tests passed and 7 explicit ONNX-dependent skips in 7.698 seconds**. The new regression covers active-job requeue on late events and dashboard polling until the submitted event sequence is processed. A live three-event dashboard workflow returned revision 3 with `last_processed_sequence=3`, persisted PostgreSQL evidence, semantic findings and `REVIEW_REQUIRED`. The completed 100,000-call benchmark above is not repeated here.

An unpaired Unicode surrogate initially caused an uncaught `UnicodeEncodeError` at ingestion. Validation now rejects invalid Unicode, taints identifiable calls, and has regression and Hypothesis coverage. This correction was made after the 100,000-call process started; the benchmark uses valid ASCII events and its running process retained the prior loaded code. It must not be characterized as a post-fix benchmark.

The provisioned full suite passed 71 tests in 23.325 seconds with PostgreSQL enabled; the standalone release tree passed 64 and explicitly skipped 7 ONNX-dependent tests. The suite and focused live checks cannot prove multi-replica rate-limit behavior, backup/restore objectives, distributed capacity, or safety accuracy beyond the documented synthetic evaluations.
