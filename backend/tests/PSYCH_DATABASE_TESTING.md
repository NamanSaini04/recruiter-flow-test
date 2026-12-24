# Fictional psychometric database checks

The following checks create a unique, network-disabled PostgreSQL 16 container. They use only fictional test questions and synthetic Auth/schema stubs; they do not test the complete Supabase migration chain, real Auth/PostgREST, candidate identity, or production readiness. They do not modify the local verification runner. Run from the repository root with a cached `postgres:16` image and the local Docker socket:

```bash
(
  set -eu
  unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH
  psych_container="codex-psych-$BASHPID"
  psych_docker=(docker --host=unix:///var/run/docker.sock)
  cleanup() { "${psych_docker[@]}" rm -f "$psych_container" >/dev/null 2>&1 || true; }
  trap cleanup EXIT
  "${psych_docker[@]}" run -d --rm --pull=never --name "$psych_container" \
    --network none -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16 >/dev/null
  ready=0
  for attempt in {1..30}; do
    if "${psych_docker[@]}" exec "$psych_container" pg_isready -U postgres >/dev/null 2>&1; then ready=1; break; fi
    sleep 1
  done
  test "$ready" = 1
  "${psych_docker[@]}" exec "$psych_container" createdb -U postgres bulk_assessment_test
  cat scripts/sql/bulk_assessment_test_setup.sql supabase/migrations/20261224000400_psychometric_assessments.sql |
    "${psych_docker[@]}" exec -i "$psych_container" psql -U postgres -d bulk_assessment_test -v ON_ERROR_STOP=1 -q
  python3 backend/tests/psych_database_check.py "$psych_container"
)
```

The check refuses non-`codex-psych-*` names and containers with a network. Its fixture is deliberately imaginary and supplies no validated psychometric score. The cleanup trap removes only the container created by this command.
