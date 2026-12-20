# AI by AI — Talent Platform

**AI recommends. Humans decide.**

AI by AI is a recruitment SaaS application that helps recruiters turn a client brief into a structured, approved job requisition and collect candidate applications. The current milestone focuses on the recruiter-side requisition lifecycle and inbound application intake, with human approval before activation.

- **Current milestone:** Feature 15 — candidate application intake and recruiter CV management
- **[Live reviewer staging](https://recruiter-test-api-staging.up.railway.app/)** — invitation-only access
- **Development branch:** `feature/m1-requisition-details`
- **Latest verified local regression results:** 478 backend tests and 151 frontend tests passed (20 December 2026)

> This is a reviewer/staging release, not a production-ready hiring system. Use fictional clients, jobs and candidates during demonstrations. Do not submit real candidate data.

## What is implemented

| Area | Implemented capabilities |
| --- | --- |
| Account and workspace | Invitation-based staging access, recruiter authentication, persistent client records and owner-scoped job lists |
| Requisition management | Create and edit drafts; capture title, location, job description, hiring-manager notes, department, manager contact, seniority, salary range/currency/period, employment type, notice period, target start date and number of openings |
| Job description processing | Paste a description or upload a PDF/DOCX; extract structured requirements, including must-have and nice-to-have skills |
| Competency framework | AI-assisted competency suggestions, recruiter editing, adjustable weights, validation of the total weight and explicit approval |
| Screening questionnaire | AI-assisted question generation from the approved framework, recruiter edits, evaluation guidance, persistence and explicit approval |
| Activation | Approvals and current revisions are checked before transitioning a requisition from Draft to Active; active requisitions are read-only |
| Application links | Issue, copy and revoke a unique application link for an active role; limit the candidate-facing requisition data |
| Candidate intake | Submit name, email, screening answers, acknowledgement and a PDF CV; handle duplicate applications without overwriting the existing submission |
| Recruiter applicant review | List applicants associated with an owned requisition, inspect submitted answers and securely download stored CVs |

## The recruitment workflow

```mermaid
flowchart TD
    A[Create client and draft requisition] --> B[Paste or upload job description]
    B --> C[Extract and review requirements]
    C --> D[Generate and edit weighted competencies]
    D --> E[Recruiter approves framework]
    E --> F[Generate and edit screening questionnaire]
    F --> G[Recruiter approves questionnaire]
    G --> H[Activate requisition]
    H --> I[Issue application link]
    I --> J[Candidate submits CV and answers]
    J --> K[Recruiter reviews application and downloads CV]
```

The AI proposes content; the recruiter reviews and approves it. Framework and questionnaire revisions prevent stale approval or activation, and changes to relevant draft content invalidate the corresponding approvals. Candidate scoring and hiring decisions are not automated by this milestone.

## Architecture

```mermaid
flowchart LR
    U[Recruiter / candidate browser] --> F[Next.js and React frontend]
    F -->|HTTPS / JSON or multipart form| A[FastAPI backend]
    A -->|Identity and scoped data requests| S[Supabase Auth and PostgreSQL]
    A -->|Private CV upload and download| O[Supabase Storage]
    A -->|Structured generation| M[OpenAI API]
    R[Railway / Docker] -. hosts .-> F
    R -. hosts .-> A
```

The frontend exports static pages that FastAPI serves in the Railway staging deployment. The API validates input and checks authenticated ownership before interacting with Supabase. PostgreSQL constraints, row-level security and controlled database functions enforce key state transitions. OpenAI credentials and the candidate-storage service credential stay on the server.

### Technology stack

| Layer | Technology |
| --- | --- |
| Frontend | Next.js, React, JavaScript, CSS |
| Backend | Python, FastAPI, Pydantic, HTTPX, Uvicorn |
| Authentication and database | Supabase Auth, PostgreSQL, row-level security (RLS) |
| File storage | Private Supabase Storage bucket for candidate CVs |
| AI integration | OpenAI API; structured job requirements, competencies and screening questions |
| Document parsing | pypdf and python-docx |
| Testing | pytest, Node.js native test runner, SQL verification scripts, manual smoke tests |
| Deployment | Multi-stage Docker image and Railway staging |
| Version control | Git and GitHub |

## Repository structure

```text
backend/
  main.py                        FastAPI routes, validation and orchestration
  staging.py                     Invitation gate and static-page serving
  invitations.py                 Invitation / account setup logic
  jd_parser.py                   PDF and DOCX job-description parsing
  jd_extractor.py                AI extraction of structured requirements
  jd_requirements.py             Job requirement models
  competency_generator.py        AI competency proposals
  competency_framework.py        Competency validation and approval models
  screening_generator.py         AI screening proposals
  screening_questionnaire.py     Questionnaire validation
  candidate_applications.py      Candidate intake and private CV operations
  tests/                         Python unit and API regression tests
frontend/
  app/
    workspace/page.js            Recruiter workspace
    apply/page.js                Candidate-facing application form
  components/
    api.js                       Shared API client
    CompetencyEditor.js          Competency review and editing
    ScreeningQuestionnaireEditor.js  Questionnaire and activation controls
    ApplicationLinkControls.js   Application link management
    CandidateApplicantList.js    Candidate list, answers and CV download
  tests/                         Frontend API and validation tests
supabase/
  migrations/                    Versioned PostgreSQL schema changes
  verification/                  SQL security and workflow checks
Dockerfile.staging               Multi-stage deployment build
TESTING.md                       Earlier testing notes and staging checklist
```

## Security and data integrity

- Owner-scoped client, requisition and applicant access, backed by authenticated API checks and database policies.
- Draft-only editing, approval revision checks and guarded activation; stale updates are rejected.
- Application links can be revoked and reissued. Candidate-facing responses omit recruiter-only information.
- PDF CV uploads are bounded to 5 MiB; the storage bucket is private rather than a publicly readable file directory.
- Candidate applications are deduplicated for the same role and email. Submission and storage metadata are validated before saving.
- Server-only credentials and an invitation-gated staging environment; no real secrets or invitation links belong in Git.

These controls reduce risk but are not a substitute for production security, privacy, retention, malware scanning, abuse prevention and deployment review.

## Getting started

### 1. Open the reviewer environment

Visit [the staging site](https://recruiter-test-api-staging.up.railway.app/). First-time reviewers need their **own personal invitation**; returning reviewers use their existing login. Invitation URLs contain a private credential and should not be shared with other reviewers.

For a demonstration, create a fictional client and a Data Analyst role, add a JD that mentions Python and SQL, generate and approve a weighted competency framework, approve the screening questions and activate the job.

Issue the application link, open it in the **same unlocked staging browser session**, and submit a fictional candidate application using a small sample PDF. Return to the recruiter workspace to inspect the answers and download the CV. The invitation gate intentionally restricts the candidate route on staging; it is not a public production application portal.

### 2. Work with the source locally

Prerequisites: Python 3.12 or later compatible version, Node.js 22 or later, Git and a dedicated test Supabase project for the full workflow.

```bash
git clone -b feature/m1-requisition-details https://github.com/NamanSaini04/recruiter-flow-test.git
cd recruiter-flow-test
python -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements-dev.txt
npm --prefix frontend ci
```

Configure the backend environment privately before running it. For the complete candidate workflow, use a dedicated HTTPS Supabase project in non-local mode. The SQL migrations must be applied to that test project in order; inspect the migration history and dry run first. Never reset an existing reviewer or production database.

| Environment variable | Purpose |
| --- | --- |
| `APP_MODE` | Set to `supabase` for the full Supabase-backed workflow |
| `FRONTEND_ORIGIN` | Local frontend origin, e.g. `http://localhost:3000` |
| `SUPABASE_URL` | HTTPS URL of your test Supabase project |
| `SUPABASE_PUBLISHABLE_KEY` | Project publishable key |
| `OPENAI_API_KEY` | Server-side OpenAI credential |
| `OPENAI_MODEL` | Model available to your OpenAI project |
| `JD_AI_ENABLED`, `COMPETENCY_AI_ENABLED`, `SCREENING_AI_ENABLED` | Set to `true` to enable the respective AI workflows |
| `CANDIDATE_APPLICATIONS_ENABLED` | Set to `true` for test application intake |
| `SUPABASE_CANDIDATE_SERVICE_KEY` | Server-only secret key for the dedicated test project's candidate operations |

Run the backend from the repository root after activating the environment:

```bash
cd backend
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

In another terminal from the repository root:

```bash
NEXT_PUBLIC_API_URL=http://localhost:8000 NEXT_PUBLIC_INVITE_ONLY=false npm --prefix frontend run dev
```

Open `http://localhost:3000`. The API health endpoint is `http://localhost:8000/health`. The offline test suite below does not require a live Supabase or OpenAI account.

## Testing and verification

| Verification | Latest recorded result |
| --- | ---: |
| Backend regression suite | **478 passed** |
| Frontend regression suite | **151 passed** |
| Cloud migration history | **14 / 14 synchronized** |
| Railway release | Successful build and health check; staging landing page verified |

The automated test counts are the latest reported **local** regression run through Feature 15 and the staging-route update. Local manual verification included requisition approval/activation, link issuance/revocation, candidate submission, saved answer and CV checks and recruiter applicant review. SQL verification scripts cover ownership, approval rules, stale revisions, public responses, application intake and candidate access.

Run the offline regression suite from the repository root:

```bash
python -m pytest backend/tests -q
node --test frontend/tests/*.test.mjs
npm --prefix frontend run build
git diff --check
```

The Python tests use isolated fixtures and mocked upstream requests. Frontend tests use Node's test runner and mock API calls. SQL verification and signed-in end-to-end browser checks complement the offline suite. A successful deployment and health check do not establish that every signed-in workflow has been tested on the hosted environment.

## Deployment

`Dockerfile.staging` builds the Next.js static export with Node.js, installs the backend dependencies in a Python runtime image, copies the export and backend modules, and starts Uvicorn with `staging:app`.

Railway hosts the invitation-gated reviewer environment and checks `/health`. Supabase hosts the staging database and private storage. The staging deployment source is the feature branch. Secrets, invited review accounts, staging expiration and signing settings are managed privately through the hosting platform, not in the repository.

## Development roadmap

The current release completes the inbound workflow through candidate submission and recruiter CV management. Future milestones include:

- Proactive candidate sourcing (HUNT) on the current codebase.
- Evidence-based candidate assessments and competency-aligned scoring.
- Interview and hiring-manager assessment workflows.
- Candidate comparison, shortlist decisions, reasoned overrides and exportable release snapshots.
- Broader end-to-end, privacy, security and operational checks before production launch.

## Review principle

The platform supports human-led hiring. AI-generated proposals should be reviewed, edited and approved by authorized recruiters. This milestone does not claim autonomous candidate selection or a complete production recruitment platform.
