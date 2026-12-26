# Fictional assessment and shortlist acceptance

This guide is for a **disposable, explicitly authorized local development stack** and fictional candidates only. It is not authorization to enable a remote feature or a live AI provider. An operator must verify the stack is unlinked, that its ports and service egress are isolated, and that local credentials and all records are fictional before proceeding. A loopback URL alone does not establish isolation. Follow the current complete migration chain, not the historical 31-migration count in older handover entries. Keep real email, provider dispatch and external manager sharing disabled. The worker has no live provider implementation. Fictional status is an operator assertion, not a property these checks can prove.

## Offline fixture preflight

The new preflight invokes the worker's claim binding and evidence materialization validators without contacting Supabase, Storage, a provider, or the application API. It accepts one private UTF-8 JSON file, bounded to 1 MiB, containing exactly `{ "claim": {...}, "cv_text": null }`. The claim has the worker's `item_id`, `claim_token`, `kind`, `candidate_id`, `client_id`, `job_id`, `actor_id`, `session_id` and `fixture`; the fixture contains the source and context snapshots, mock draft and expected result. HUNT also supplies recruiter-provided fictional `evidence_text`. APPLY supplies the fictional CV SHA-256 and optionally its already-extracted fictional text in `cv_text`. Do not put JWTs, API keys, real candidate data or a captured real worker claim in this file. The command prints only a generic pass/fail, not the data or path.

For a reproducible **synthetic HUNT example** from the repository root, with backend dependencies already installed:

```bash
(
  set -eu
  umask 077
  fixture_dir=$(mktemp -d "${TMPDIR:-/tmp}/fictional-assessment.XXXXXXXX")
  trap 'rm -rf "$fixture_dir"' EXIT
  PYTHONPATH=backend:backend/tests .venv/bin/python - "$fixture_dir/fixture.json" <<'PY'
import json, sys
from test_bulk_assessment import hunt_claim
with open(sys.argv[1], 'w', encoding='utf-8') as output:
    json.dump({'claim': hunt_claim(), 'cv_text': None}, output)
PY
  .venv/bin/python scripts/check_fictional_assessment_fixture.py "$fixture_dir/fixture.json"
)
```

This sample is a unit-test claim, not a database registration payload. APPLY and invalid-fixture examples are exercised by `backend/tests/test_fixture_preflight.py`. The preflight checks structural binding, evidence references, expected mock result and calculated framework result through the existing validators; for APPLY it checks the digest's shape, not the file bytes. It does **not** verify tenant ownership, a current session, registered database contents, source freshness, CV extraction, Storage access, a reservation, persistence, concurrency, authorization or anonymization. A pass is not approval to register or dispatch a fixture. The operator must establish these separately in the disposable environment.

## Supported lifecycle and boundaries

1. A local database administrator registers an individually reviewed fictional fixture in `talent_private.bulk_assessment_fixtures`. Use the complete candidate row as `source_snapshot`; use the complete captured assessment context row for APPLY, or job role row for HUNT, as `context_snapshot`. Supply a matching mock draft and materialized expected result. APPLY uses the lowercase SHA-256 of the exact local fictional PDF or supported DOCX bytes and a null HUNT evidence field. HUNT uses canonical fictional recruiter-supplied evidence and no CV hash. Discovery titles and snippets are not evidence. Inspect `20261224000200_bulk_assessment_prototype.sql` and the current worker for exact constraints; the synthetic SQL harness uses simplified schema and is not a full-stack fixture recipe.
2. Independently establish the current local authorization and gate prerequisites in [PROJECT_HANDOVER.md](PROJECT_HANDOVER.md). Both database gates and the isolated application/worker flags are disabled by default. Only an authorized local DBA may register fixtures or enable the gates in the disposable stack. The signed recruiter must own the active client/job and have the required current session and role; use a different fictional recruiter for denial cases. Do not grant application roles access to registry or worker functions.
3. The recruiter selects registered candidates and creates a batch with a request UUID through the authenticated scoped API. An identical retry is idempotent; a changed selection under the same ID conflicts. A candidate cannot be active in two batches. A lost create response requires reconciliation of that same ID: an absent request is permanently fenced, not assumed safe to replay. Reload owner-scoped history if the tab-local ID is lost. Do not include tokens or candidate data in logs or issue reports.
4. The worker claims at most the development concurrency bound. Its claim includes the registered snapshots and is bound to job, actor and session. Unstarted expired claims can be reclaimed with a new token; an old token cannot dispatch. Cancellation affects only unstarted items. The dispatch transaction rechecks session, owner, job, fixture and shared quota before writing the reservation and dispatch fence. A quota-limited claim may be released; a transport failure around dispatch is ambiguous and must remain fenced.
5. The fictional worker validates evidence and materializes the pre-registered draft; it does not call a provider. For APPLY it checks the CV bytes before and after dispatch, and checks dispatched revision and digest against the claim. The database finalizer validates and saves a versioned result under `fictional-mock-only`, preserving its citations and the original score. Recruiter overrides are separate audited human actions. Storage and database checks are not atomic; identical-path/size replacement and in-flight authorization races remain limitations.
6. `finish_bulk_assessment` marks a confirmed saved result complete. Reconciliation may complete a fenced item **only** when the matching fictional result already exists; it does not dispatch work. A dispatched item without confirmed result remains processing and consumes capacity until investigated. Never clear its fence or blindly retry it. Pending, processing, completed, failed and cancelled are prototype states, not proof that a live provider request did or did not occur.

## Release-candidate acceptance checklist

- [ ] Record exact code SHA, all migration versions, isolated-stack identity, operator, date, test scope and feature-gate states without recording credentials or candidate content. Confirm the selected working tree and GitHub Actions status.
- [ ] With fictional accounts, test signed recruiter ownership, other-client and other-recruiter denial, expired/revoked session and gates off/on. Confirm a disabled or unavailable feature is not presented as an empty result.
- [ ] Exercise one APPLY and independent HUNT fixture end to end: changed source and missing fixture denial, same-ID replay, conflicting selections, overlap, shared quota, concurrent claims, pre-dispatch interruption, cancellation race, ambiguous dispatch and saved-result reconciliation. Verify no provider or external email request occurs.
- [ ] Inspect persisted individual versions and evidence; apply a reasoned human override and verify original score and earlier versions remain unchanged. Compare APPLY and HUNT, showing missing data and different criteria honestly; human selection and release remain explicit.
- [ ] Save/reload a shortlist draft, release v1, alter fictional live data and release v2. Reopen v1 and verify its immutable evidence, original/adjusted scores and actual PDF/Excel downloads. Exercise unauthorized, stale-write and revoked-session paths.
- [ ] With the separately gated local manager prototype, test only explicitly assigned release versions, manager identity and session, feedback attribution and recruiter visibility; verify another manager, another client, unassigned versions and revoked sessions are denied. Confirm feedback does not alter snapshot or exports. Already authorized responses and downloads cannot be recalled.
- [ ] Report each item as passed, failed, simulated or not run. Separate local Auth/PostgREST/Storage evidence from mocked browser tests and synthetic PostgreSQL checks. Do not treat this checklist or a mock pass as staging approval.

Manager questionnaire content, external invitation/sharing and field disclosure remain stakeholder decisions. Separately attributed interviewer scorecards are not captured in released snapshots or exports, pending the existing guard and disclosure decisions. HUNT and manager multiuser full-chain verification remains open. See [STAGING_AND_DEMO_PLAN.md](STAGING_AND_DEMO_PLAN.md) for deployment approval, target identity, backups, migration and rollback prerequisites; no deployment is authorized by this guide.
