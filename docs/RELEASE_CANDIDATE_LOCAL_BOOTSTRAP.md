# Release-candidate local Supabase rehearsal

Use this procedure only on an authorized workstation with a **new, unlinked, disposable local project**, fictional records and no production credentials. It is not a staging deployment procedure. Do not repeat installation in the disk-constrained Cloud environment. The user reports that the MacBook verification established real local Auth, PostgreSQL, PostgREST and Storage with all 57 migrations at `eb60a30`, and browser application, private CV, shortlist and real PDF/Excel downloads at `717c4fe`. The detailed command transcript, CLI/image versions and complete coverage were not supplied here. Thus the steps below are a preparation and health-check recipe based on the historical local guide and current repository, **not a claim that this exact recipe or current commit has passed**. Use the existing independently maintained Codex CLI verification runner for actual authenticated workflows; do not modify it for this rehearsal.

The user additionally reports that at `61693ce` independent CLI checks passed 57-migration bootstrap, fictional assessment persistence, recruiter overrides, populated comparison and legacy shortlist exports. At `969afe4`, enhanced reviewed release returned 502 and independent reconciliation found a matching committed release; the CLI did not retry. The user later reports successful normal and controlled recovery at `953a037`, and migration 58 plus mixed override/export and manager checks at `d0d5fbf`. The precise original 502 difference remains unknown, and detailed transcripts and gate states were not supplied. See [reviewed-release triage](REVIEWED_RELEASE_502_TRIAGE.md); do not rebuild a working stack or change gate settings merely to obtain a passing demonstration.

## Preconditions and project isolation

1. Record the exact release-candidate SHA and clean working tree with `git rev-parse HEAD` and `git status --short`. Check the branch and remote independently. Inventory the current `supabase/migrations/*.sql`: at `61693ce` there are 57, but use the exact checkout's filenames, not a fixed historical count.
2. On the independently verified workstation, use the existing successful CLI and local Docker installation. Record their versions privately and confirm that `docker context inspect --format '{{.Endpoints.docker.Host}}'` identifies the intended **local Unix socket**, not a remote daemon. Check that `DOCKER_HOST`, `DOCKER_CONTEXT` and related environment overrides cannot redirect the actual commands to a different daemon. Confirm available disk and free ports before starting. The older [HUNT guide](HUNT_LOCAL_SUPABASE_VERIFICATION.md) used `supabase@3.7.0` and a 22-migration schema; its version, config-file format and port substitutions are not evidence of the later MacBook setup. Stop if the installed CLI/configuration differs from the version-specific instructions available to the operator.
3. Decide and verify host/container network isolation and provider egress before loading any data. Localhost may be forwarded; it is not proof of isolation. CLI/image downloads or telemetry may attempt external access. Do not assume Docker Compose `internal` alone blocks host traffic. Disable real email, paid search and AI; retain all database and application gates at their defaults. Do not use an existing project, `supabase link`, a remote database URL or production credentials.
4. Create a unique private directory (`umask 077`; use `mktemp -d` with a unique `talent-rc-` prefix). In that directory, use the installed CLI's supported `init --workdir <new-directory>` command with `SUPABASE_ACCESS_TOKEN` and `SUPABASE_DB_PASSWORD` unset. Inspect the generated configuration locally: choose a unique project ID and a wholly free local port range, disable any unneeded exposed services and verify the generated configuration supports the selected runtime. Copy the checkout's entire migrations directory into this new project; do not substitute the old 22-migration snapshot or overwrite another project. Confirm no project link exists and inspect the configuration before starting. `init` or `start` failure is a stop, not a reason to reset an existing stack.
5. Start only that uniquely named local project using the installed CLI's `start --workdir <new-directory>` command with remote access variables unset. Redirect startup and `status` output to files inside the mode-0700 directory: these can contain local keys, tokens, URLs or passwords. Never paste or commit them, pass them in shell arguments or print them in CI. Do not record fictional candidate content in shared logs. The operator must independently match the resulting containers, project ID, database and network to this project before running database commands.

For a locally installed CLI that supports the historical guide's `--workdir` syntax, the following creates and initializes a **new** private workdir. Run it from the reviewed checkout; keep the same shell for the later variables. It does not start the stack or alter an existing project:

```sh
umask 077
RC_ROOT=$(pwd -P)
RC_WORK=$(mktemp -d "${TMPDIR:-/tmp}/talent-rc-XXXXXXXX")
export RC_ROOT RC_WORK
env -u SUPABASE_ACCESS_TOKEN -u SUPABASE_DB_PASSWORD \
  supabase init --workdir "$RC_WORK" >"$RC_WORK/init.log" 2>&1
```

Stop if initialization fails. After verifying the unique directory has no link, copy the migration files only into its empty migration directory:

```sh
mkdir -p "$RC_WORK/supabase/migrations"
test -z "$(find "$RC_WORK/supabase/migrations" -type f -print -quit)" && \
  cp "$RC_ROOT"/supabase/migrations/*.sql "$RC_WORK/supabase/migrations/"
```

Complete the unique project ID, free-port, local-daemon, no-link and network checks above **before** the operator starts anything. After those checks, the corresponding version-compatible start and status commands are:

```sh
env -u SUPABASE_ACCESS_TOKEN -u SUPABASE_DB_PASSWORD \
  supabase start --workdir "$RC_WORK" >"$RC_WORK/start.log" 2>&1
env -u SUPABASE_ACCESS_TOKEN -u SUPABASE_DB_PASSWORD \
  supabase status --workdir "$RC_WORK" >"$RC_WORK/status.log" 2>&1
```

Run them separately and stop on either nonzero status. Inspect logs only in the private environment after redaction; these commands can contain keys even on failure. CLI flags and generated configuration must be checked against the locally installed version; the later independent successful run's exact setup is not available here.

## Health and migration checks

The commands in this section require an operator-set `RC_ROOT` pointing to the reviewed checkout, `RC_WORK` to the private new project, and `RC_DB_CONTAINER` to its **exact verified local database container**. Do not guess container names or use them until the project and Docker daemon have been verified. The commands do not read or print credentials:

```sh
python3 - "$RC_ROOT" "$RC_WORK" <<'PY'
from pathlib import Path
import sys
import hashlib
root, work = Path(sys.argv[1]), Path(sys.argv[2])
paths = sorted((root / 'supabase' / 'migrations').glob('*.sql'))
copies = sorted((work / 'supabase' / 'migrations').glob('*.sql'))
versions = [p.name.split('_', 1)[0] for p in paths]
if not paths or any(len(v) != 14 or not v.isdigit() for v in versions) or len(set(versions)) != len(versions):
    raise SystemExit('Invalid or duplicate migration versions; stop.')
if [p.name for p in paths] != [p.name for p in copies] or any(
    hashlib.sha256(a.read_bytes()).digest() != hashlib.sha256(b.read_bytes()).digest() for a, b in zip(paths, copies)
):
    raise SystemExit('Copied migrations differ from reviewed checkout; stop.')
(work / 'expected-versions').write_text(''.join(v + '\n' for v in sorted(versions)))
print('Migration files inventoried:', len(versions))
PY
docker exec "$RC_DB_CONTAINER" pg_isready -U postgres -d postgres
docker exec "$RC_DB_CONTAINER" psql -X -U postgres -d postgres -v ON_ERROR_STOP=1 -qAt \
  -c 'SELECT version FROM supabase_migrations.schema_migrations ORDER BY version' >"$RC_WORK/applied-versions"
diff -u "$RC_WORK/expected-versions" "$RC_WORK/applied-versions"
```

Require a ready database and an **empty diff**. A failed command, missing/extra migration or unexpected container means stop; never edit migration history to make it match. Verify actual Auth login and wrong-password rejection, PostgREST signed/anonymous behavior, private Storage upload/download and denial with the established local fictional-account runner. Also inspect the intended local services' health using that runner and verify no external provider/email requests were made. Do not equate `pg_isready`, a running container, the application's `/health` response, or a mocked browser with successful Auth, PostgREST and Storage integration. Keep local keys in protected files or the runner's secret mechanism, not shell history, command-line flags, source files or terminal captures.

After health succeeds, run the [fictional assessment acceptance checklist](FICTIONAL_ASSESSMENT_ACCEPTANCE.md), including default-denied gates, owner/cross-owner and revoked-session cases, source/fixture validation and fenced ambiguous worker requests. The existing fictional preflight is offline and does not register fixtures or prove authorization. The manager and enhanced shortlist flows have separate gates and unresolved handoff/disclosure boundaries; a 503 is not an empty list. Do not activate these gates remotely or bypass a failing guard to complete the demonstration.

Record the exact SHA, migration version comparison, component-level pass/fail/blocked results and whether each check used real local services, synthetic database fixtures or intercepted API mocks. Do not label a run complete if an endpoint, negative authorization case or worker scenario was not exercised. The existing [demo and staging plan](STAGING_AND_DEMO_PLAN.md) contains the scene sequence and separately approved staging, backup, migration and rollback prerequisites. Stop only the verified disposable project using the version-specific CLI and the same workdir; verify ownership before removing its containers or private files. A code rollback is not a database/Storage restore, and no remote rollback has been rehearsed here.

## Stakeholder decisions before broader use

- Approve evidence minimization, human review, real AI provider/model use, privacy/consent and retention, and operational ownership of ambiguous dispatch and quota policy. No arbitrary-text anonymization guarantee has been established.
- Confirm questionnaire points and knock-out behavior, separate CV/questionnaire stage mappings, psychometric role-fit and seniority boundaries, interview aggregation, tier thresholds and ranking semantics. Keep missing scores unavailable and human decisions authoritative until approved.
- Approve psychometric question-bank rights, validation, reporting and authorized interpretation; existing fixtures are fictional and not validated for hiring.
- Decide manager identity, invitation delivery, scope and expiry; disclosure/redaction of candidate and separately attributed interviewer evidence; feedback questionnaire, download audit and offboarding/retention. No external manager sharing is enabled.
- Decide notification recipients, channels, templates, delivery/retry, calendar/video/transcript providers and failure behavior; no real messages or meetings are sent by this rehearsal.
- Assign staging owner, security reviewer and release approver; approve target identity, migration plan, backup/restore tests, rollback criteria and access controls before any deployment. Review CV and session revocation races and the guarded shortlist handoff before broader access.
