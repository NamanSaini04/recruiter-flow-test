# Testing the recruiter workspace

## Run the offline suite

From the repository root, using Python 3.12 in a fresh virtual environment and Node.js 22 or later:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements-dev.txt
python -m pytest -q backend/tests
node --test frontend/tests/*.test.mjs
```

On Windows activate the virtual environment using the appropriate shell command.

These are repeatable tests against the existing source. They require no real
Supabase credentials, staging invitation, deployed server or recruiter data.
The backend test fixtures use an isolated temporary SQLite database and mocked
HTTP calls. The frontend tests use Node's native test runner and mocked fetch.

## Coverage and expected results

| Area | Checks |
| --- | --- |
| Health | HTTP 200 and status payload |
| Validation | Trimming, empty/invalid/oversized input, UUID validation |
| Core API | Sign-in, missing/invalid/expired tokens, create/list clients and jobs, duplicate names, persistence after fresh sign-in, scoping, job order and Draft status |
| Cloud API | Verified ownership in insert, Bearer header, upstream conflicts, timeout, invalid upstream JSON and empty insert response |
| Staging | Public and protected routes, expiry, origin restrictions, invitation eligibility, setup, returning login, gate cookie, sign-out and passcode |
| Frontend API helper | GET/POST, headers, JSON, configured URL, network/HTTP errors and invalid success payloads |

Initial results: 52 passing backend tests, with two expected failures documenting
unhandled malformed JSON and empty inserts. The fixes on this branch turned those
into passing tests. The frontend helper now rejects invalid JSON/null success
payloads instead of treating them as a usable response.

Final local run: **54 backend tests passed; 10 frontend API tests passed.**
Two dependency deprecation warnings were reported in the Python test environment.
Production dependency versions were not changed. Re-run the commands if the code
or dependencies change.

## What the offline suite does not prove

- The temporary SQLite schema approximates the PostgreSQL constraints. The test
  does not exercise the actual Supabase PostgreSQL migration, authenticated
  role privileges or row-level security policies.
- Supabase upstream responses and invitation verification are mocked; real
  invitation delivery, expiry, redemption, password changes, logout/revocation,
  and real authenticated data access are not proven.
- The staging middleware uses dummy static HTML in the tests. The actual built
  Next.js UI, React state updates, browser behavior and deployed routing are not
  exercised by these tests.
- This suite is not a performance assessment, penetration test, or production
  readiness certification.

## Staging release checklist (after review and approved deployment)

Use separate, dedicated staging test accounts and fictional records. Do not
reuse a reviewer's personal invitation or modify any existing reviewer records.
Capture the result of each check and expected behavior.

- [ ] Confirm deployment is built from the reviewed commit and GET /health works.
- [ ] Issue a test invitation, redeem it, set a password and open the workspace.
- [ ] Verify a redeemed invitation cannot be used again; verify expired invitation handling.
- [ ] Add a fictional client and create a draft with a role title and location.
- [ ] Sign out, sign in again, and verify the original draft survives a reload.
- [ ] Confirm incorrect credentials and duplicate client name provide useful errors.
- [ ] Exercise a second dedicated recruiter; confirm each sees only their own clients and jobs.
- [ ] Check real PostgreSQL/RLS ownership for SELECT and INSERT with the two authenticated
      identities in a dedicated test context. Confirm direct calls cannot cross owners.
- [ ] Confirm invalid input/invalid IDs are rejected and client switching shows the correct jobs.
- [ ] Check sign-out and expired sessions. Verify whether underlying Supabase sessions should
      be explicitly revoked; the existing logout clears the staging cookie/browser token
      but does not explicitly call Supabase logout.
- [ ] Check mobile/desktop layout and keyboard navigation of the real UI.

If an offline or staging check fails, investigate before merging/deploying
additional features. Never expose test secrets or invitation URLs in logs,
screenshots, commits, or test fixtures.

## Next development milestone

Implement a complete requisition draft lifecycle in small reviewed increments:
job description and hiring-manager notes; draft editing and safe activation;
permission and database migration updates; tests for each new rule; then the
AI competency and questionnaire proposals with human review. Confirm the actual
field requirements and permitted status transitions with the product owner.
