# Standalone fictional shortlist PostgreSQL checks

These checks use a new, disposable local Docker container and synthetic prerequisite schema. They do not touch Supabase, the independent local verification runner, or any existing container. Run them from the repository root after inspecting the commands. They are not part of the offline GitHub Actions suite. They do not substitute for a full Supabase migration-chain and local Auth/PostgREST integration test.

Use the local Unix socket explicitly and choose a unique name. The fixed password is fictional and the container has no network. If any command fails, inspect the error and clean up only the container named by the variable.

```bash
export SHORTLIST_TEST_CONTAINER="codex-shortlist-$(python3 -c 'import uuid; print(uuid.uuid4().hex[:12])')"
env -u DOCKER_HOST -u DOCKER_CONTEXT -u DOCKER_TLS -u DOCKER_TLS_VERIFY -u DOCKER_CERT_PATH \
  docker --host=unix:///var/run/docker.sock run -d --name "$SHORTLIST_TEST_CONTAINER" \
  --network none -e POSTGRES_PASSWORD=fictional-local-only \
  -e POSTGRES_DB=assessment_generation_test postgres:16

env -u DOCKER_HOST -u DOCKER_CONTEXT -u DOCKER_TLS -u DOCKER_TLS_VERIFY -u DOCKER_CERT_PATH \
  docker --host=unix:///var/run/docker.sock exec "$SHORTLIST_TEST_CONTAINER" \
  pg_isready -U postgres -d assessment_generation_test
```

Wait until PostgreSQL has finished its initial bootstrap restart and the readiness check succeeds. Then create the synthetic prerequisites and run the fictional authorization, validation, score, audit, gate and immutable-snapshot assertions:

```bash
python3 - <<'PY'
import os, re, subprocess
from pathlib import Path
name = os.environ.get('SHORTLIST_TEST_CONTAINER', '')
if not re.fullmatch(r'codex-shortlist-[a-z0-9-]+', name):
    raise SystemExit('A unique codex-shortlist-* container is required')
env = {k:v for k,v in os.environ.items() if k not in ('DOCKER_HOST','DOCKER_CONTEXT','DOCKER_TLS','DOCKER_TLS_VERIFY','DOCKER_CERT_PATH')}
docker = ['docker','--host=unix:///var/run/docker.sock']
if subprocess.check_output(docker + ['inspect','--format','{{.HostConfig.NetworkMode}}',name], env=env, text=True).strip() != 'none':
    raise SystemExit('The disposable test container must use network mode none')
setup = Path('scripts/sql/apply_assessment_generation_test_setup.sql').read_text()
setup = '\n'.join(line for line in setup.splitlines() if 'CREATE TABLE talent_private.assessment_generation_quota' not in line and 'REVOKE ALL ON talent_private.assessment_generation_quota' not in line)
hunt = Path('scripts/sql/hunt_assessment_test_setup.sql').read_text().replace('candidate_review_test','assessment_generation_test')
before = ['20261222000300_add_application_assessments.sql','20261222000200_get_application_assessment_context.sql','20261222000500_save_application_assessment.sql','20261223000100_candidate_review.sql','20261223000200_hunt_candidates.sql']
after = ['20261223000300_hunt_assessments.sql','20261223000400_recruiter_apply_assessments.sql','20261224000100_shortlist_management.sql']
read = lambda paths: '\n'.join((Path('supabase/migrations') / p).read_text() for p in paths)
sql = setup + "\nALTER TABLE public.talent_applications ADD COLUMN candidate_name text NOT NULL DEFAULT 'Fictional Applicant';\n" + read(before) + '\n' + hunt + '\n' + read(after) + '\n' + Path('backend/tests/shortlist_postgres_checks.sql').read_text()
subprocess.run(docker + ['exec','-i',name,'psql','-X','-U','postgres','-d','assessment_generation_test','-v','ON_ERROR_STOP=1','-q'], input=sql, text=True, env=env, check=True)
PY
```

The SQL checks leave a fictional marker and known fixture state required by the separate-session race checks. Run them exactly once on that newly prepared database:

```bash
python3 backend/tests/shortlist_postgres_concurrency.py
```

The race script checks the name prefix, network isolation, exact database name and fictional fixture marker before it changes anything. It tests simultaneous draft save and release, an occupied source row, a real held recruiter override, a request ID reused across jobs, and a reconciliation that fences a delayed release. It intentionally changes only the fictional fixture.

Finally remove **only** the uniquely named container created above:

```bash
env -u DOCKER_HOST -u DOCKER_CONTEXT -u DOCKER_TLS -u DOCKER_TLS_VERIFY -u DOCKER_CERT_PATH \
  docker --host=unix:///var/run/docker.sock rm -f "$SHORTLIST_TEST_CONTAINER"
unset SHORTLIST_TEST_CONTAINER
```
