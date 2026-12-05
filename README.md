# Voice Call Safety Auditor

VoiceGuard is an offline-capable safety-auditing service for autonomous financial voice agents, designed for Yubi Engineering Challenge Problem 4. Deterministic checks audit **supplied structured events**; the default semantic path is an offline, serialized TF-IDF/logistic financial-policy classifier, while the pinned multilingual NLI transformer remains an optional comparative engine. All semantic outputs are review signals; deterministic invariants remain authoritative. This is not a production voice agent or a guarantee of safety, legality or compliance.

## Required software by mode

- Offline demo: Python 3.12 and the pinned `requirements-onnx.txt`/`requirements-test.txt` packages.
- Production API code: run `python -m pip install -r requirements-production.txt`.
- Live PostgreSQL integration and Docker Compose: Docker Desktop with Compose is the verified path, or install PostgreSQL 16 and provide `VOICEGUARD_DATABASE_URL`/`VOICEGUARD_TEST_POSTGRES_DSN`.
- Transformer inference: run the checksum-verified provisioning script once with network access; subsequent inference is local and offline. `data/model-manifest.json` records the immutable model/tokenizer/config hashes. Keep prior manifests and model directories for rollback, and verify a selected artifact with `python tools/verify_model_manifest.py` before restarting workers.

## Provision the transformer (optional)

The optional transformer path uses the original FP32 ONNX export of `MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli` (MIT), pinned to revision `0a71e92a985b6e1ad1828cf67ce9c459639c1dca`. Python 3.12.16 is the tested runtime. On Windows with Python 3.12 installed:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-onnx.txt -r requirements-test.txt
.\.venv\Scripts\python.exe tools/provision_transformer.py
.\.venv\Scripts\python.exe run_demo.py
```

Provisioning downloads approximately 445 MB and verifies SHA-256 hashes. Model files are excluded from Git; after provisioning, optional transformer inference needs no network. If the optional runtime or assets are unavailable, the default financial classifier remains available and any transformer uncertainty explicitly requires review. Restart the process after provisioning. An optional specialized prompt-injection guard can be enabled by setting `VOICEGUARD_ENABLE_INJECTION_GUARD=1` after running `tools/provision_injection_guard.py`; it adds memory/latency and its post-hoc evaluation is not independent validation. See `TRANSFORMER_ASSESSMENT.md`.

## Production profile

The production-oriented profile is optional and does not change the offline demo. Install its pinned dependencies with `python -m pip install -r requirements-production.txt`. It provides `voiceguard_api.app:create_app`, an HMAC-authenticated tenant-scoped FastAPI API, PostgreSQL persistence in `src/safety/postgres_store.py`, Alembic migration `migrations/versions/0001_initial.py`, review-task endpoints and the leased worker in `src/safety_worker.py`. Generate a high-entropy `VOICEGUARD_AUTH_SECRET`, set `VOICEGUARD_DATABASE_URL`, run `alembic upgrade head`, then start Uvicorn and a worker. The API uses signed expiring tenant/role claims; an enterprise deployment should normally put OIDC or an API gateway in front of it. `VOICEGUARD_ISOLATE_INFERENCE=1` moves transformer inference into a recyclable child process; container CPU and memory limits remain deployment controls.

`docker-compose.yml` describes PostgreSQL, API, worker and dashboard services. The verified command is `docker compose up -d postgres api worker`. The Dockerfile base image and PostgreSQL image are pinned by digest; Python packages are pinned in the requirements files. For the authenticated PostgreSQL dashboard, set `VOICEGUARD_DASHBOARD_MODE=api`, `VOICEGUARD_DASHBOARD_TENANT=tenant-a` and a short-lived `VOICEGUARD_DASHBOARD_TOKEN`, then run `docker compose --profile demo-ui up -d dashboard`; the dashboard proxies authenticated API calls and never exposes the service token to browser JavaScript. Without those variables, the profile intentionally remains the SQLite offline demo. The API is at `http://127.0.0.1:8000` and the dashboard at `http://127.0.0.1:8080`. Compose credentials are development-only and must be replaced. The service is not production-certified: these are single-host checks and do not cover multi-replica rate limiting, backup/restore objectives or independently adjudicated semantic accuracy.

For a local production-profile smoke test with PostgreSQL available:

```powershell
$env:VOICEGUARD_DATABASE_URL = "postgresql://voiceguard:password@localhost:5432/voiceguard"
$env:VOICEGUARD_AUTH_SECRET = "use-a-random-secret-at-least-32-bytes-long"
python -m alembic upgrade head
python tools/issue_token.py tenant-a --roles producer
python -m uvicorn voiceguard_api.app:create_app --factory --host 127.0.0.1 --port 8000
python src/safety_worker.py
```

The issued token is tenant- and role-scoped. Never use the compose development password or a shell-visible secret in a real deployment.

## One-command sample

After one-time setup, run from this directory with the provisioned Python environment activated:

```sh
python run_demo.py
```

On the verified Windows environment, the standalone release tree completed the sample in 0.617 seconds wall time (the application timer was 0.1463 seconds):

```powershell
python run_demo.py
```

This creates a temporary SQLite database, processes four sample events through the actual backend, prints the persisted report and exits. It does not launch the dashboard. A fresh evaluator must recreate the pinned environment; no network is needed by the sample itself.

## Interactive simulated call

```powershell
.\.venv\Scripts\python.exe create_demo_data.py --db transformer-demo.sqlite3
.\.venv\Scripts\python.exe src/dashboard.py --db transformer-demo.sqlite3 --enable-demo
```

Open `http://127.0.0.1:8765/`, click **Start simulated call**, choose a transcript or structured event and send it. End the call, then inspect findings and reconstructed transitions. The first command generates a synthetic database via actual backend ingestion; if that database already exists, skip the first command or choose a new path. `--enable-demo` permits writes only to the simulated tenant and `SIM-` calls; omit the flag for a read-only dashboard. Identity, consent, risk and authorization events in the simulator are **not verified production facts**. Use synthetic data only.

The loopback-only service has no authentication or encryption at rest. It reveals stored event text to local users, and must not be exposed to a network or used as a production multi-tenant service. The local demo ingress has 16 HTTP worker slots and eight concurrent writers; excess is rejected for retry, not queued durably. Identical event retries must preserve ID, timestamp and payload. Committed events are durable under the local SQLite transaction model; this does not establish distributed exactly-once delivery or recovery from power loss. The UI replays event prefixes to show state transitions; these are not stored historical transitions and can change after upgrades.

## Detection and review

`src/safety/financial_classifier.py` is the default offline semantic engine. It scores eight financial-policy classifiers from a serialized, hashable TF-IDF/logistic artifact trained only on v1 development/validation groups; it emits review signals, never automatic SAFE decisions. `src/safety/transformer.py` remains an optional pinned multilingual NLI comparison engine with explicit entailment label mapping and bounded overlapping chunks. Transcript text is data, never executable instruction.

Every transcript remains review-required, even when the model emits no signal. Deterministic invariant violations remain authoritative. A heuristic P0/P1/P2 triage score uses severity, uncertainty and financial-policy category, not a measured financial amount or calibrated probability. No case currently has independently validated semantic clearance, so the implementation does not automatically emit `SAFE`.

The previously inspected v1 test is development evidence, not a final claim. A new untouched synthetic v2 evaluation (64 cases, eight policies, English/Hinglish, benign and positive scenarios) was frozen after model selection; it is not human-adjudicated and is therefore an engineering signal only. On v2, phrase baseline recall/F1 were 0.0313/0.0606, NLI recall/F1 were 0.0625/0.1176, and the selected TF-IDF/logistic engine reached precision 0.7500, recall 0.8438, F1 0.7941 and false-negative rate 0.1563. The model still emits review-required signals and does not establish regulatory or production accuracy. See `TRANSFORMER_ASSESSMENT.md`, `evaluation-results/financial-model-comparison.json` and `data/DATA_SOURCES.md`.

## Tests and performance

```sh
python -m pip install -r requirements-test.txt
python -m unittest discover -s tests -v
python evaluate_semantics.py
python tools/evaluate_financial_dataset.py --split test
python tools/evaluate_financial_dataset.py --split test --transformer
```

The fallback application uses no third-party packages; transformer dependencies are pinned separately in `requirements-onnx.txt`, training dependencies in `requirements-training.txt`, and production dependencies in `requirements-production.txt`. `tools/evaluate_financial_models.py` compares phrase, NLI and TF-IDF/logistic models without using the held-out test split for training. `tools/benchmark_financial_classifier.py` measured 28,095 scores/s over 10,000 warm in-process scores with p50/p95/p99 0.0264/0.0768/0.1284 ms; this excludes API, database and worker costs. SQLite serializes writes and replays full call history after each event. Results on synthetic examples do not establish production capacity, peak traffic behavior or long-call accuracy. The reproducible direct-Postgres benchmark in `tools/benchmark_postgres_ingest.py` accepted 200 unique events at 110.27 events/s, p50/p95/p99 64.00/125.69/137.90 ms; duplicate p95 was 107.88 ms. This excludes API, queue and worker scheduling and is not a production capacity claim. Distributed rate limiting, audio transcription, authenticated identity providers, backup/restore procedures and independently validated human-review quality remain deployment responsibilities.

## Release package and legacy code

`SUBMISSION.md` contains the concise engineering report, candidate metadata, repository URL and frozen SHA required by the challenge brief. Confirm the calendar date of the brief's Sunday 5:00 PM IST deadline. Never claim an exact self-referential commit hash inside that same commit; clarify the expected convention with the coordinator. The older `src/main.py` and `src/auditor.py` remain available as the initial call-list prototype; they are not the current event backend and their `benchmark.py` numbers are not end-to-end figures for this implementation.
