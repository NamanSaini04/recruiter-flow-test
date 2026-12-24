# Fictional interview database checks

These tests use a fresh, uniquely named, network-disabled PostgreSQL 16 container. They use synthetic Auth/schema prerequisites, fictional records, and the real competency-framework and text-control validators. They do not run the complete Supabase migration chain, real Auth/PostgREST, calendar, video or transcription services, and do not modify the local verification runner. Do not use an existing database or a remote Docker daemon.

From the repository root, with a cached `postgres:16` image and permission to use the local Docker socket:

```bash
(
  set -eu
  unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH
  interview_container="codex-interview-$BASHPID"
  interview_docker=(docker --host=unix:///var/run/docker.sock)
  cleanup() { "${interview_docker[@]}" rm -f "$interview_container" >/dev/null 2>&1 || true; }
  trap cleanup EXIT
  "${interview_docker[@]}" run -d --rm --pull=never --name "$interview_container" \
    --network none -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16 >/dev/null
  ready=0
  for attempt in {1..30}; do
    if "${interview_docker[@]}" exec "$interview_container" pg_isready -U postgres >/dev/null 2>&1; then ready=1; break; fi
    sleep 1
  done
  test "$ready" = 1
  "${interview_docker[@]}" exec "$interview_container" createdb -U postgres bulk_assessment_test
  python3 - <<'PY' | "${interview_docker[@]}" exec -i "$interview_container" psql -U postgres -d bulk_assessment_test -v ON_ERROR_STOP=1 -q
from pathlib import Path
root = Path('.')
print((root/'scripts/sql/bulk_assessment_test_setup.sql').read_text())
framework = (root/'supabase/migrations/20261218000700_add_competency_framework.sql').read_text().split('\n\nALTER TABLE')[0]
print(framework.replace('CREATE FUNCTION public.valid_competency_framework(', 'CREATE OR REPLACE FUNCTION public.valid_competency_framework(', 1))
controls = (root/'supabase/migrations/20261223000200_hunt_candidates.sql').read_text()
start = controls.index('CREATE FUNCTION talent_private.hunt_has_forbidden_controls')
end = controls.index('$function$;', start) + len('$function$;')
print(controls[start:end].replace('CREATE FUNCTION talent_private.hunt_has_forbidden_controls', 'CREATE OR REPLACE FUNCTION talent_private.hunt_has_forbidden_controls', 1))
print((root/'supabase/migrations/20261224000500_interview_management.sql').read_text())
PY
  python3 backend/tests/interview_database_check.py "$interview_container"
)
```

The test requires the `codex-interview-` prefix and checks that the container has no network. It checks default-off gates, direct privileges, tenant/session isolation, stale and duplicate requests, framework approval and frozen questions, evidence and answers, status, audit snapshots, history consistency and overlapping edits. The trap removes only the container created by the command. If the shell is terminated before the trap runs, inspect its exact name and remove only that container using `docker --host=unix:///var/run/docker.sock rm -f <exact-name>`.
