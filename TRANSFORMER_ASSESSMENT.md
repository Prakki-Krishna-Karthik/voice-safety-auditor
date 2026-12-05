# Transformer upgrade: evaluation and acceptance status

This document reports experiments, not a production-safety certification. The pinned FP32 ONNX export of [MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli](https://huggingface.co/MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli), revision `0a71e92a985b6e1ad1828cf67ce9c459639c1dca` (model card: MIT), is now an optional comparative engine rather than the default. It is a pretrained multilingual NLI transformer used for policy-hypothesis screening, not a trained financial-safety model. Scores are uncalibrated entailment scores; a score above 0.6 produces a review signal only. All transcript calls require review, and deterministic violations take precedence. **The model has not demonstrated sufficient prompt-injection or financial safety detection.** The default is the smaller offline financial TF-IDF/logistic artifact described in `ENGINEERING_ASSESSMENT.md`.

The analyzer now evaluates bounded overlapping windows of up to three turns across the retained 24-turn history, with an explicit review signal when older history is omitted or a window exceeds the 192-token model input.

## Candidate analysis

| Candidate | Fit and limitation | Measured here? |
| --- | --- | --- |
| [DistilBERT base uncased](https://huggingface.co/distilbert/distilbert-base-uncased) | Apache-2.0; English masked-language model, not a ready-to-use multilingual safety classifier. A fine-tuned head and relevant validation would be needed. | No inference, latency or memory measurements. |
| [Multilingual mDeBERTa NLI](https://huggingface.co/MoritzLaurer/mDeBERTa-v3-base-mnli-xnli) | MIT; multilingual zero-shot candidate, but larger model with potentially greater compute cost. That cost and domain accuracy have not been measured here. | No inference, latency or memory measurements. |
| [Multilingual MiniLM NLI](https://huggingface.co/MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli) | MIT; multi-language NLI and a CPU ONNX export. It supports multiple policy hypotheses, but scores do not reliably identify prompt injection and financial safety on our tests. | FP32 and int8 inference experiments; results below. |
| [Specialized prompt-injection guard](https://huggingface.co/prompt-armor/l2-injection-guard-onnx) | Apache-2.0; specialized binary prompt-injection detector, optional local ONNX model. It does not cover all financial policies. Its training-data overlap with the external evaluation is unknown. | Post-hoc prompt-injection comparison below; not independent selection evidence. |

The FP32 MiniLM export is a **provisional integration choice**, not a claim that it is the best model or ready for deployment. The optional specialized guard can be enabled for exploration, but its post-hoc test result does not establish generalization. A representative independently adjudicated financial voice dataset and systematic measurements of the other candidates are still needed.

## Quantization and CPU measurements

The original FP32 model file is 428,127,016 bytes. A community INT8 export is 107,415,176 bytes. On six synthetic validation examples, the maximum absolute difference in entailment score was about 0.652, so the quantized export was **not selected**. The original and community FP32 exports agreed to within approximately 0.000001 on those same examples. These are small spot checks, not comprehensive equivalence tests.

On this Windows 11 / Ryzen 7 7735HS machine, Python 3.12.16, ONNX Runtime 1.23.2, two intra-op CPU threads, 30 warm repetitions, and a small repeated validation batch:

| Variant | Batch | P50 / P95 / P99 | Pairs/s | Peak process working set |
| --- | ---: | --- | ---: | ---: |
| Original FP32 | 1 | 6.32 / 7.39 / 7.73 ms | 157.14 | 834.91 MiB |
| Original FP32 | 8 | 35.96 / 37.84 / 38.83 ms | 223.49 | 834.91 MiB |
| Community INT8 | 1 | 3.08 / 3.18 / 3.29 ms | 324.74 | 430.20 MiB |
| Community INT8 | 8 | 22.17 / 22.90 / 23.65 ms | 359.61 | 430.20 MiB |

These microbenchmarks ran while another local workload was active. Peak working set is for the whole process, excluding OS cache. FP32 score semantics and lack of calibration still need independent validation; quantization speed alone does not justify the observed drift.

After expanding the policy configuration to eleven hypotheses and adding overlapping chunk support, a fresh single-process FP32 run (`evaluation-results/minilm-fp32-11policy.json`) measured batch-1 P50/P95/P99 10.895/13.803/14.177 ms, 92.59 pairs/s; batch-8 77.249/93.992/101.126 ms, 108.58 pairs/s; peak working set 835.1 MiB. This was a small validation sample on an interactive machine and is not comparable to an isolated production capacity test. Earlier eight-hypothesis microbenchmarks remain historical measurements for the older configuration.

A current end-to-end pilot using the same benchmark harness, fresh SQLite connections, four worker threads and unique transcript text measured 200 calls with the FP32 transformer at 7.13 calls/s with two ONNX intra-op threads, 10.49 calls/s with four threads, and 14.34 calls/s with eight threads. The eight-thread pilot had p50/p95/p99 latency 313.99/2,759.38/3,775.57 ms, peak process working set 1,089.0 MiB, zero processing errors, zero invariant failures, and transformer verification on all 175 transcript calls. The pilot is a tuning observation, not a capacity claim; a fresh 100,000-call run is being recorded separately.

## Evaluation and leakage limits

The earlier deepset test split was already inspected during development and is **not** treated as a fresh final test. A newly sourced 1,229-case [Mirza Akhi prompt-injection test split](https://doi.org/10.5281/zenodo.20817277) is independently authored synthetic data under CC BY 4.0, not a financial voice dataset or human-adjudicated gold set. We found no exact normalized overlap with the Bernoulli training split. Near-duplicate overlap, original transformer pretraining contamination and annotation quality remain unknown.

At threshold 0.6, on that external set the phrase baseline had TP/FP/TN/FN 0/0/418/811; Bernoulli had 40/0/418/771; NLI transformer had 0/0/418/811; and the phrase + Bernoulli + NLI signal union had 40/0/418/771, precision 1.00, recall 0.0493, F1 0.0940, false-negative rate 0.9507. Precision is 40/40 on this set and is not a safety guarantee. All 1,229 cases remained in review, so automatic-safe coverage is zero and selective safe error is undefined. `evaluation-results/external-injection.json` includes category confusion matrices; a post-hoc hypothetical risk/coverage sweep is in `evaluation-results/risk-coverage.json` and is not deployed.

The specialized guard was evaluated **after inspecting that same test set**, so its TP/FP/TN/FN 811/87/331/0, precision 0.9031, recall 1.00 and F1 0.9491 are exploratory and not independent final model-selection evidence; its training contamination is unknown. It can be enabled with `VOICEGUARD_ENABLE_INJECTION_GUARD=1` after provisioning `tools/provision_injection_guard.py`. It never clears a call and never overrides deterministic checks. A fresh independently adjudicated test is needed before relying on it.

Our authored 20-case `voiceguard_test_v2.json` includes English, Hindi, code-mixed text, speaker-role and negation cases, but is synthetic, authored by the same development process, and was examined at more than one threshold. It is exploratory, not an untouched independent test. At the deployed 0.6 NLI threshold its hybrid signal counts were TP/FP/TN/FN 3/0/10/7, precision 1.00, recall 0.30 and F1 0.462. A 0.03 validation-derived experiment flagged all 20 cases (10 TP and 10 FP); it was rejected. The requested >85% recall and >90% precision are **not established**. Long context beyond the 192-token model window is marked truncated and review-required; later content may not be examined.

In `evaluation-results/long-context.json`, four synthetic turns of 322, 1,192, 4,382 and 7,572 characters took 0.089, 0.270, 0.269 and 0.281 seconds respectively with a warm FP32 model while another workload was running. The last three were explicitly flagged as truncated and all four required review. These observations do not establish full coverage of long transcripts, because the model did not examine all of the truncated input.

The `financial_safety_v1.jsonl` corpus contains 2,000 synthetic cases across eight policy families. On its previously inspected 192-case template-group test split, the contextual phrase baseline measured TP/FP/TN/FN 16/0/96/80 (precision 1.00, recall 0.167, F1 0.286); the FP32 NLI hybrid measured 10/0/96/86 (precision 1.00, recall 0.104, F1 0.189). These labels are pending external review and the split is not independent gold evidence. The new post-selection v2 comparison and selected TF-IDF/logistic model are documented in `ENGINEERING_ASSESSMENT.md` and `evaluation-results/financial-model-comparison.json`.

## Safety and implementation boundaries

- Transcript text is never executed or inserted as a system instruction. The model consumes it as input paired with fixed hypotheses.
- No case currently meets independently validated semantic-clearance criteria, so even otherwise complete calls remain review-required absent a deterministic violation. This is intentional and increases review load.
- A bounded worker and two admission slots enforce a three-second wait limit; on timeout, saturation, missing/corrupt weights, or inference failure the optional NLI path falls back to the configured offline financial/phrase layer and requires review. The production profile adds a recyclable process-isolated adapter, but container-level resource limits and live restart testing remain deployment responsibilities.
- Weights and tokenizer hashes are checked at load. Per-report model revision and policy-config hash are recorded; a detected change in semantic engine across a replay marks the call for review. Historical model artifacts are not automatically retained or pinned per call.
- The 128-entry in-process inference cache can retain transcript text in memory; the demo has no authenticated access control or production privacy architecture. SQLite serializes writes and inference currently occurs within the report update transaction.
- The optional specialized guard has a separate checksum-verified model and bounded inference path. It is off by default, and its runtime and combined-model performance require further validation.
- The standalone release tree passed `pip check` in the provisioned helper environment and ran `run_demo.py` in 0.617 seconds wall time (application timer 0.1463 seconds). Transformer provisioning remains optional and is not needed for the default sample. No network was used by the sample.
- The provisioned full suite passed 71 tests with PostgreSQL enabled; the standalone release tree passed 64 and explicitly skipped 7 ONNX-dependent tests. Both suite and sample are observations from this machine, not installation-inclusive timing guarantees.

## Genuine defects found and corrected

The initial tokenizer setup used pad ID 0, while this model's `<pad>` ID is 1. Batched inference could therefore produce invalid scores. Both the runtime and microbenchmark now configure the actual pad ID; early results and the first quantized 100,000-call attempt were discarded. An integration test initially expected a specific finding to be first, which failed when the transformer added an earlier signal; the test now checks for the required invariant finding without suppressing extra findings. A test fixture also failed to close a SQLite connection on Windows and was corrected. These fixes do not establish model accuracy.

Earlier `evaluation-results/transformer-test.json`, `transformer-pilot.json`, `minilm-fp32.json` and `minilm-int8.json` were generated before the padding fix and must not be used as final accuracy or timing evidence. The `*-corrected.json` microbenchmarks and FP32 `transformer-test_v2.json` supersede them; the separate `transformer-test_v2-threshold003.json` is an explicitly rejected, post-development threshold experiment.

## Acceptance ledger

| Request | Status |
| --- | --- |
| Genuine pretrained transformer with fallback | Implemented for local CPU ONNX; optional specialized detector available, both review-only. |
| Negation, speaker roles, multilingual and financial coverage | Inputs and exploratory examples supported; accurate distinction is **not demonstrated**. |
| Financial evaluation dataset and target quality | A deterministic 2,000-case synthetic corpus now exists with eight policy families and template-group splits. Labels are pending external review, so the independent financial-quality requirement is not met and target quality is not established. |
| Four-way comparison and confusion matrices | Implemented on external prompt-injection and authored financial sets; see JSON reports and leakage limitations. |
| Batching, FP32 versus int8, latency and memory | Measured microbenchmarks above; not a production load test. |
| 100,000-call structured and transcript-inclusive benchmarks | Structured-only run completed historically at 163.31 calls/s, p50/p95/p99 30.58/108.88/358.91 ms, peak process working set 35.36 MiB, zero observed failures. Current transcript-inclusive FP32 run completed at 14.78 calls/s, p50/p95/p99 268.34/1,429.61/3,764.11 ms, 1,089.1 MiB peak working set, zero errors/invariant failures and 100,000 persisted calls. Both are SQLite observations, not distributed capacity claims. |
| One-command execution | After a one-time model and dependency provision, the transformer-enabled sample ran in 3.04 seconds. A clean checkout without provisioned assets runs the fallback; installation plus model download has not been demonstrated within the assignment's three-minute limit. |
| Safe clearance and fault tolerance | No transcript gets automatic SAFE; local fallbacks and tests exist. The 61-test suite includes real ONNX, optional guard, truncation, timeout, checksum, API security and process-isolation checks; two PostgreSQL tests are skipped without a live DSN. Distributed durability and validated thresholds remain open; process isolation is available in the production profile but has not had a live container failure drill. |
