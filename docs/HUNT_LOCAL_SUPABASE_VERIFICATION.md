# HUNT: isolated full-chain Supabase migration rehearsal

This is a future, local-only procedure. The HUNT migration has been tested on a disposable PostgreSQL fixture, but the complete 22-migration Supabase chain has not yet been run with it. The procedure creates a **new** local project with fictional, rolled-back data; it does not link or modify a remote Supabase project. It does not make a Serper request. Do not run it against an existing project or a remote Docker daemon.

Prerequisites: a clean checkout of the reviewed HUNT commit, Docker Desktop running on this Mac, Node/npx, Python 3, and sufficient disk space for Supabase images. Run the commands from the repository root in a private terminal. Treat all local Supabase keys and logs as secrets; do not paste them into chat. Stop on any error and investigate before continuing. The CLI can download container images and packages; no Serper credentials are needed.

## Create a disposable project

Confirm the branch and commit match the reviewed HUNT implementation, and check the worktree before copying its migrations:

```sh
git branch --show-current
git log -1 --format='%H %s'
git status --short
docker context inspect --format '{{.Endpoints.docker.Host}}'
```

Proceed only if the checkout is the expected commit, any changes are understood, and the Docker endpoint is a local `unix://` socket. Choose different free ports by editing the replacement values below if any of 56420–56429 are occupied. This test is separate from the earlier local verification project.

```sh
for p in 56420 56421 56422 56423 56424 56425 56426 56427 56428 56429; do
  if lsof -nP -iTCP:"$p" -sTCP:LISTEN | grep -q LISTEN; then
    echo "Port $p is occupied; stop and select another unused range."
    break
  fi
done
```

Set up a private directory. `HUNT_ROOT` must be the repository root; keep these variables in this shell until cleanup. The generated project ID prevents collision with other local Supabase projects. Initialization creates local configuration only; never run `supabase link` in this directory.

```sh
umask 077
HUNT_ROOT="$(pwd -P)"
HUNT_TMP="$(mktemp -d "${TMPDIR:-/tmp}/hunt-supabase.XXXXXX")"
HUNT_PROJECT="huntcheck$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
export HUNT_ROOT HUNT_TMP HUNT_PROJECT
env -u SUPABASE_ACCESS_TOKEN -u SUPABASE_DB_PASSWORD npx --yes supabase@3.7.0 init --workdir "$HUNT_TMP"
python3 - <<'PY'
import os, pathlib, re
p = pathlib.Path(os.environ['HUNT_TMP']) / 'supabase' / 'config.jsonc'
s = p.read_text()
s, n = re.subn(r'"project_id"\s*:\s*"[^"]+"', '"project_id": "' + os.environ['HUNT_PROJECT'] + '"', s, count=1)
assert n == 1
for old in range(54320, 54330):
    s = s.replace(str(old), str(old + 2100))
s = re.sub(r'("inspector_port"\s*:\s*)8083\b', r'\g<1>56428', s)
p.write_text(s)
PY
if test ! -e "$HUNT_TMP/supabase/.temp/project-ref"; then
  cp -R "$HUNT_ROOT/supabase/migrations" "$HUNT_TMP/supabase/migrations"
else
  echo 'Unexpected remote link; stop.'
fi
```

Review the configuration's `project_id` and local ports if desired; do not print credential-bearing output. Start the new project, keeping its startup output private:

```sh
env -u SUPABASE_ACCESS_TOKEN -u SUPABASE_DB_PASSWORD npx --yes supabase@3.7.0 start --workdir "$HUNT_TMP" >"$HUNT_TMP/start.log" 2>&1
echo "Start exit status: $?; private log: $HUNT_TMP/start.log"
docker inspect --format '{{.Name}}' "supabase_db_$HUNT_PROJECT"
```

If start fails, stop here. Inspect the private log locally, remove any secrets before sharing an error, and do not reset an existing project. The following commands intentionally target the unique local database container. Check the container name matches `HUNT_PROJECT` before proceeding.

## Verify the chain and HUNT security

Compare the recorded migration versions against the copied files. The expected count for this revision is 22 and the last must be `20261223000200`; do not continue on a mismatch.

```sh
python3 -c 'import os, pathlib; print("\n".join(sorted(p.name.split("_")[0] for p in (pathlib.Path(os.environ["HUNT_TMP"])/"supabase/migrations").glob("*.sql"))))' >"$HUNT_TMP/expected-versions"
docker exec "supabase_db_$HUNT_PROJECT" psql -X -U postgres -d postgres -v ON_ERROR_STOP=1 -qAt -c \
  'SELECT version FROM supabase_migrations.schema_migrations ORDER BY version' >"$HUNT_TMP/applied-versions"
diff -u "$HUNT_TMP/expected-versions" "$HUNT_TMP/applied-versions"
wc -l <"$HUNT_TMP/applied-versions"
tail -1 "$HUNT_TMP/applied-versions"
```

The next command creates fictional users, sessions, a job and applications inside **one transaction**, runs the existing activation and assessment-context checks followed by HUNT duplicate, explicit identity confirmation, stale update, audit, owner/cross-owner, revoked-session, anonymous and direct-table checks, then rolls everything back. `ON_ERROR_STOP` stops on failure; closing a failed session rolls its transaction back. The test uses simulated database claims, not actual Auth login or HTTP.

```sh
{
  printf 'BEGIN;\n'
  cat "$HUNT_ROOT/supabase/verification/screening_approval_and_activation.sql"
  printf "UPDATE public.talent_clients SET name='Test Company' WHERE id=current_setting('verification.client')::uuid;\n"
  cat "$HUNT_ROOT/scripts/sql/assessment_context_rpc_smoke.sql"
  cat "$HUNT_ROOT/scripts/sql/hunt_full_supabase_verification.sql"
  printf 'ROLLBACK;\n'
} | docker exec -i "supabase_db_$HUNT_PROJECT" psql -X -U postgres -d postgres -v ON_ERROR_STOP=1
```

Require the HUNT PASS notices, all earlier notices, and the final `ROLLBACK` with exit status zero. A failure is not a pass. This establishes migration and simulated-claim behavior on a full local Supabase schema only. It does **not** establish actual GoTrue sign-in, JWT handling through local PostgREST, provider pagination/paid usage, or behavior in a deployed environment; those require separately documented fictional-account end-to-end checks. The earlier MacBook Auth/PostgREST tests covered the prior 21-migration version, not HUNT.

When finished, stop only this uniquely named disposable project. Confirm `HUNT_TMP` and `HUNT_PROJECT` still refer to the project created above; `supabase stop` can affect local containers and data, so do not substitute another path. Keep or securely remove its private log and temporary directory according to your local practice.

```sh
env -u SUPABASE_ACCESS_TOKEN -u SUPABASE_DB_PASSWORD npx --yes supabase@3.7.0 stop --workdir "$HUNT_TMP"
```
