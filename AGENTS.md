# Instructions for contributors and coding agents

## Scope and truthfulness

- Read `ARCHITECTURE.md`, `PLAN.md`, the current code and the assignment before implementation. Treat the assignment's explicit mandates as requirements and assumptions as unconfirmed until validated.
- The existing code is a prototype. Do not assert that proposed APIs, distributed guarantees, privacy features or production readiness already exist. Never invent benchmarks, legal guarantees, test outcomes, dataset provenance or AI-audit incidents.
- Favor a small, testable solution. Add services, dependencies or models only when they address a measured need. Keep the project runnable on synthetic data without secrets or paid external services.

## Engineering rules

- Preserve event and policy versioning, tenant boundaries, explicit error/review outcomes and evidence traceability. Never treat `no findings` as proof a call is safe.
- State the trust and failure model for guarantees. Design idempotency around durable uniqueness and transactions; do not claim exactly-once delivery or distributed atomicity without proof.
- Validate untrusted input, impose configurable size limits, avoid logging secrets or raw sensitive transcripts, and use synthetic data in examples. Do not encode specific legal conclusions as universal rules.
- Keep dependencies and runtime reproducible; pin exact versions and document run, test and benchmark commands. Avoid network calls in the default sample path.
- Add meaningful tests for changed behavior, including edge cases and failure paths. Use integration tests for database transaction and concurrency claims, and preserve regression tests for real defects.
- Report metrics with workload, hardware, environment, timing boundaries and known limitations. Evaluate detection on held-out labeled examples and report false positives and false negatives.
- Update architecture and plan when design or assumptions change. Complete the assignment's eight-section, 800-word submission and truthful AI assistance audit before submission.

## Workflow

- Work in small phases from `PLAN.md`, checking current files and user instructions before edits. Do not overwrite unrelated work. Never create or push a public repository or contact the coordinator without explicit user direction.
- When something is uncertain, label it and choose a reversible default where possible. Ask for missing details that block a required decision; continue independent work in the meantime.
