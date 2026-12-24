# Synthetic bulk-assessment database checks

These checks use only fictional records and a fresh, uniquely named, network-disabled PostgreSQL 16 container. They do not run the full Supabase migration chain, real Auth/PostgREST, Storage or the application worker, and do not establish production security. Use the separate disposable Supabase integration checklist in `docs/PROJECT_HANDOVER.md` for those checks. Do not point these commands at an existing database or a remote Docker daemon.

From the repository root, with a locally cached `postgres:16` image and permission to use the local Docker socket:

```bash
(
  set -eu
  unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH
  bulk_test_container="codex-bulk-$BASHPID"
  bulk_docker=(docker --host=unix:///var/run/docker.sock)
  cleanup() { "${bulk_docker[@]}" rm -f "$bulk_test_container" >/dev/null 2>&1 || true; }
  trap cleanup EXIT
  "${bulk_docker[@]}" run -d --rm --pull=never --name "$bulk_test_container" \
    --network none -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16 >/dev/null
  ready=0
  for attempt in {1..30}; do
    if "${bulk_docker[@]}" exec "$bulk_test_container" pg_isready -U postgres >/dev/null 2>&1; then
      ready=1
      break
    fi
    sleep 1
  done
  test "$ready" = 1
  "${bulk_docker[@]}" exec "$bulk_test_container" createdb -U postgres bulk_assessment_test
  cat scripts/sql/bulk_assessment_test_setup.sql \
      supabase/migrations/20261224000200_bulk_assessment_prototype.sql \
      supabase/migrations/20261224000300_shortlist_assessment_provenance.sql \
      scripts/sql/bulk_assessment_test_assertions.sql \
      scripts/sql/bulk_assessment_worker_test.sql \
      scripts/sql/bulk_assessment_provenance_test.sql |
    "${bulk_docker[@]}" exec -i "$bulk_test_container" \
      psql -U postgres -d bulk_assessment_test -v ON_ERROR_STOP=1 -q
  python3 scripts/bulk_assessment_concurrency_test.py "$bulk_test_container"
)
```

The script refuses containers without the `codex-bulk-` prefix or network isolation. Its concurrency cases intentionally hold short database locks. The shell trap removes only the container it created, even on failure. If the shell is terminated before the trap runs, inspect the exact name and remove only that container with `docker --host=unix:///var/run/docker.sock rm -f <exact-name>`.
