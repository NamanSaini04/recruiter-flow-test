"""Offline fixtures: no live Supabase, Railway or real recruiter accounts."""
import importlib.util
import shutil
import sqlite3
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1]
ORIGIN = "https://staging.example.test"
PASSWORD = "local-test-password"
INVITED = "reviewer@example.test"
PASSCODE = "test-passcode-" + "x" * 32

# A test-only SQLite analogue of the client/job schema. PostgreSQL-specific
# auth.users references, grants and RLS MUST be checked separately on Supabase.
LOCAL_SCHEMA = """
CREATE TABLE talent_clients (
    id TEXT PRIMARY KEY NOT NULL,
    owner_id TEXT NOT NULL,
    name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 160),
    UNIQUE (id, owner_id)
);
CREATE UNIQUE INDEX talent_clients_name
    ON talent_clients(owner_id, lower(trim(name)));
CREATE TABLE talent_roles (
    id TEXT PRIMARY KEY NOT NULL,
    client_id TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    title TEXT NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 160),
    location TEXT NOT NULL CHECK (length(trim(location)) BETWEEN 1 AND 160),
    job_description TEXT,
    jd_requirements TEXT,
    competency_framework TEXT,
    competency_approved_at TEXT,
    competency_approved_by TEXT,
    competency_revision INTEGER NOT NULL DEFAULT 0
        CHECK (competency_revision >= 0),
        screening_questionnaire TEXT,
screening_competency_revision INTEGER
    CHECK (screening_competency_revision >= 0),
screening_revision INTEGER NOT NULL DEFAULT 0
    CHECK (screening_revision >= 0),
screening_approved_at TEXT,
screening_approved_by TEXT,
    hiring_manager_notes TEXT,
    department TEXT,
    hiring_manager_name TEXT,
    hiring_manager_email TEXT,
    seniority_tier TEXT
    CHECK (seniority_tier IN ('Entry', 'Mid-Senior', 'Executive')),
salary_min INTEGER
    CHECK (salary_min BETWEEN 0 AND 2147483647),
salary_max INTEGER
    CHECK (salary_max BETWEEN 0 AND 2147483647),
salary_currency TEXT,
salary_period TEXT
    CHECK (salary_period IN ('monthly', 'annual')),
    employment_type TEXT CHECK (
    employment_type IN (
        'Full-time', 'Part-time', 'Contract',
        'Temporary', 'Internship'
    )
),
notice_period_days INTEGER CHECK (
    notice_period_days BETWEEN 0 AND 2147483647
),
target_start_date TEXT,
number_of_openings INTEGER CHECK (
    number_of_openings BETWEEN 1 AND 2147483647
),
    status TEXT NOT NULL DEFAULT 'Draft'
    CHECK (status IN ('Draft', 'Active')),
    CHECK (salary_max >= salary_min),
    FOREIGN KEY (client_id, owner_id)
        REFERENCES talent_clients(id, owner_id) ON DELETE CASCADE
);
CREATE INDEX talent_role_list ON talent_roles(owner_id, client_id);
"""


@pytest.fixture(autouse=True)
def block_live_upstream(monkeypatch):
    """Fail if a test unexpectedly attempts a live HTTPX request."""
    def blocked(*args, **kwargs):
        raise AssertionError("Live upstream HTTP is forbidden in offline tests")

    async def blocked_async(*args, **kwargs):
        raise AssertionError("Live upstream HTTP is forbidden in offline tests")

    # TestClient uses its own in-process transport via httpx.Client.
    monkeypatch.setattr(httpx, "request", blocked)
    monkeypatch.setattr(httpx, "post", blocked)
    monkeypatch.setattr(httpx.AsyncClient, "request", blocked_async)


def load_module(monkeypatch, name, path):
    monkeypatch.syspath_prepend(str(path.parent))
    """Load new module state per test; restore sys.modules at teardown."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def local_app(monkeypatch, tmp_path):
    db_path = tmp_path / "test.sqlite3"
    with sqlite3.connect(db_path) as db:
        db.executescript(LOCAL_SCHEMA)
    monkeypatch.setenv("APP_MODE", "local")
    monkeypatch.setenv("FRONTEND_ORIGIN", "http://localhost:3000")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    monkeypatch.setenv("DEMO_DB", str(db_path))
    monkeypatch.delenv("RAILWAY_ENVIRONMENT", raising=False)
    return load_module(monkeypatch, "main", BACKEND / "main.py")


@pytest.fixture
def client(local_app):
    with TestClient(local_app.app) as test_client:
        yield test_client


@pytest.fixture
def auth_headers(client):
    result = client.post("/session", json={
        "email": "demo@example.test", "password": PASSWORD
    })
    assert result.status_code == 200
    return {"Authorization": "Bearer " + result.json()["access_token"]}


@pytest.fixture
def cloud_app(monkeypatch):
    """Use fake cloud configuration; all external transport is mocked."""
    monkeypatch.setenv("APP_MODE", "cloud")
    monkeypatch.setenv("FRONTEND_ORIGIN", ORIGIN)
    monkeypatch.setenv("SUPABASE_URL", "https://supabase.example.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "fake-test-key")
    return load_module(monkeypatch, "main", BACKEND / "main.py")


@pytest.fixture
def staging_app(monkeypatch, tmp_path):
    """Real middleware/routes, dummy static build, fake upstream."""
    fixtures = tmp_path / "staging"
    fixtures.mkdir()
    for source in BACKEND.glob("*.py"):
        shutil.copyfile(source, fixtures / source.name)
    shutil.copyfile(BACKEND / "psychometric_demo_source.json", fixtures / "psychometric_demo_source.json")
    shutil.copytree(BACKEND / "swagger_ui", fixtures / "swagger_ui")
    web = fixtures / "web"
    web.mkdir()
    for page in ("index", "login", "signup", "invitation", "workspace", "forgot-password", "reset-password"):
        (web / f"{page}.html").write_text(f"<h1>{page} test page</h1>")
    (web / "auth").mkdir()
    (web / "auth" / "callback.html").write_text("<h1>callback test page</h1>")
    tester_ui = fixtures / "tester_ui"
    tester_ui.mkdir()
    (tester_ui / "review.js").write_text("// Offline fixture")
    monkeypatch.setenv("APP_MODE", "cloud")
    monkeypatch.setenv("FRONTEND_ORIGIN", ORIGIN)
    monkeypatch.setenv("SUPABASE_URL", "https://supabase.example.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "fake-test-key")
    monkeypatch.setenv("STAGING_INVITED_EMAILS", INVITED)
    monkeypatch.setenv("TESTER_PASSCODE", PASSCODE)
    monkeypatch.setenv("TESTER_SIGNING_SECRET", "test-secret-" + "z" * 48)
    monkeypatch.setenv("TESTER_EXPIRES_AT", str(int(time.time()) + 3600))
    main = load_module(monkeypatch, "main", fixtures / "main.py")
    invitations = load_module(monkeypatch, "invitations", fixtures / "invitations.py")
    staging = load_module(monkeypatch, "staging", fixtures / "staging.py")
    with TestClient(staging.app, base_url=ORIGIN, follow_redirects=False) as test_client:
        yield SimpleNamespace(client=test_client, main=main, invitations=invitations, staging=staging)
