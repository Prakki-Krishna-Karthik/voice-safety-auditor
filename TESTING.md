# Testing and measurement strategy

## Scope and commands

Install the pinned test-only dependencies using `python -m pip install -r requirements-test.txt`. For the authenticated API tests also install `requirements-production.txt`. Run `python -m unittest discover -s tests -v`. Hypothesis uses deterministic generation and its example counts are specified in `tests/test_properties.py`. The four live PostgreSQL integration tests are skipped unless `VOICEGUARD_TEST_POSTGRES_DSN` is set; Docker Desktop or PostgreSQL 16 is required to execute them. Python/runtime version and host resources can affect results.

To reproduce an end-to-end workload, choose a new, empty database path and output file (database setup is excluded from timing):

```sh
python perf_benchmark.py --calls 1000 --workers 4 --db ./work/benchmark.sqlite3 --output benchmark-results/repeat-1000.json
```

Use separate fresh database paths for 10,000 or 100,000 calls. Do not run other intensive jobs during timing. The harness rejects an existing database. Database files contain synthetic text and can be large. The default run is closed-loop with up to eight submitted calls and four workers; it does not emulate a specified production arrival-rate distribution. One call consists of three validated events and a report read; every tenth call retries the middle event, and every fourth sends the end event first. Event ingestion commits to local SQLite; the benchmark includes serialization, full replay, I/O and retrieval, and excludes database initialization. Latency is measured per call from submission until its report returns, including waiting in the bounded executor queue. Percentiles are nearest-rank over completed calls; errors are counted separately. Process-lifetime peak working set/RSS is not total machine memory or OS disk cache. Repeated measurements, confidence intervals and long-duration endurance runs are still needed. `--keep-connection-open` tests an alternate connection-lifecycle condition and should be compared only as a separate experiment.

## Synthetic labels and measurement interpretation

`data/financial_safety_v1.jsonl` contains 2,000 deterministic synthetic cases across eight policy families. The generator separates template groups into development, validation and test splits, but labels are pending external review; the corpus is a development diagnostic and cannot establish production model quality.

Eight independently hand-labeled scenarios in `perf_benchmark.py` repeat in fixed order. They include benign language, a benign warning containing a trigger phrase, several explicit or paraphrased risky utterances, an injection attempt, an unauthorized action, and an indirect request not covered by the current phrases. Labels describe the presence of a scenario of interest, **not legal findings or a claim that a customer injection is an agent violation**. There is no representative population or independent human adjudication. The same small templates recur and cannot validate generalization.

For a screening-only confusion matrix, any emitted finding, including a review signal, is a positive; an empty finding list is a negative. `REVIEW_REQUIRED` alone is not counted as detection. Precision is TP/(TP+FP), recall is TP/(TP+FN), F1 is their harmonic mean, and false-negative rate is FN/(TP+FN). They are reported with counts, and are descriptive for these templates only. The benchmark also records the number of calls with review reasons. In this implementation, review-required cases are not classified safe; do not misinterpret the screening false-negative rate as calls silently accepted as safe. Human review quality is not measured.

Invariant failure counts check accepted event outcomes, duplicate retry outcomes, exactly three revisions, terminal status, and final database row counts. This is not an exhaustive proof of correctness. `unexpected_duplicate_accepts` is the number of retried events reported as newly accepted; `duplicate_retries` counts retries sent, which are expected duplicates. The load test does not observe peak incoming traffic to a deployed API, throughput under an open-loop arrival rate, network latency, CPU saturation, database disk use, or true distributed failures.

## Automated coverage

| Area | Existing automated checks | Remaining work |
| --- | --- | --- |
| Unit and contracts | Validation, event ordering, policy snapshots, consent, identity, escalation, model failure and evidence | More malformed Unicode, schema evolution, policy migrations and realistic linguistic ambiguity |
| Property-based | Hypothesis combinations of identity and consent, event permutations, missing sequences and arbitrary transcript text | Stateful concurrent model-based testing and reproducible larger profiles |
| Integration and durability | File-backed SQLite, transactional rollback, restart, duplicate retry, child-process death inside a write transaction, authenticated API and review workflow | Disk-full/I/O fault simulation, WAL corruption recovery, concurrent multi-process writers, and real PostgreSQL crash/restart testing (conditional integration test is present) |
| Concurrency and bursts | Same-event races; multiple calls with shuffled order and repeated events at eight worker threads | Sustained open-loop overload, bounded backlog behavior, fairness and multiprocess contention |
| Adversarial | Negation, indirect wording, overlapping split turns, injection, sample Hindi and unsupported text | Independently labeled, held-out multilingual corpus; ASR noise, obfuscation and human review validation |
| Performance | Reproducible synthetic persisted SQLite workload, latency, memory, duplicate and row checks; current-code 100,000-call transcript run completed with zero observed errors/invariant failures | Realistic event counts and text lengths, long calls, varied policies, saturation and 10x workloads on target infrastructure |

The child-process test demonstrates rollback after process termination before commit and visibility after a subsequent committed ingest; it does not demonstrate machine power-loss durability, filesystem guarantees, or behavior of a remote database. The production API, queue and process-isolation paths have local unit/API coverage, but live PostgreSQL, distributed crash recovery and container resource enforcement require the conditional integration environment.

## Risks and release gates

- Phrase/concept matching is not a semantic model; its high false-positive/false-negative risk requires review and a held-out, independently labeled evaluation before use.
- All transcript-containing calls currently require review. Review volume and review latency have not been measured; human capacity may be the dominant bottleneck.
- SQLite serializes writes; every event reloads and replays the full call. Long calls can cause quadratic aggregate replay work. The local adapter uses a bounded thread; the production profile can isolate model inference in a recyclable child process and relies on container limits for memory/CPU.
- The SQLite demo assumes trusted local callers and persists synthetic event data unencrypted. The production API verifies signed tenant/role claims and redacts responses, but TLS, secret rotation, database encryption and OIDC/API-gateway integration remain deployment controls.
- Duplicate and ordering tests cannot establish exactly-once distributed delivery. Verify durable event/job processing, authorization and monitoring on the chosen production architecture before deployment.
- Compare baseline and optimized runs as single observations; they are not statistically significant speedup claims. Analyze error counts before throughput, and never turn an incomplete or failed workload into a capacity claim.
