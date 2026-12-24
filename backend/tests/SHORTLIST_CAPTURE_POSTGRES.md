# Fictional shortlist capture PostgreSQL checks

This standalone test creates and removes one uniquely named `postgres:16` container with networking disabled. It uses synthetic prerequisite tables and fictional APPLY/HUNT records; it does not contact Supabase, a provider, a remote Docker daemon or the independent local verification runner. It requires a cached PostgreSQL 16 image, the managed local Docker socket and the project's Python development dependencies.

From the repository root:

```bash
.venv/bin/python backend/tests/shortlist_capture_postgres.py
```

The script explicitly selects `/var/run/docker.sock`, clears inherited Docker endpoint/TLS overrides, verifies the container's network mode, and removes only its own generated container name in `finally`. If the process is killed before cleanup, inspect and remove only the exact `codex-shortlist-capture-*` container it created.

The checks cover disabled-gate indistinguishability, legacy default-off release, owner/session and tenant denial, service-only private preflight and attestation, status and original-snapshot replay, stale labels/AI/override/interview/psych content and gates, HUNT-specific gates, cross-job request-ID poisoning, immutable releases, privacy of responses and template specs, lock contention, concurrent same-ID release/reconciliation, and a fictional backend-to-SQL contract with pinned demonstration scoring and no outbound network. The backend contract mocks HTTP/Auth/PostgREST transport and token parsing; it exercises actual backend handlers and SQL functions using the synthetic schema.

The test does **not** run the complete Supabase migration chain, real local GoTrue/Auth sessions or PostgREST, browser-to-database traffic, provider calls, deployed behavior, or production security testing. Separate disposable local Supabase integration is still required. The migration bounds capture to ten interviews and ten psychometric assignments per candidate and 1,000 permanent attestations per job; exhaustion fails explicitly and requires an approved operational recovery/retention policy.
