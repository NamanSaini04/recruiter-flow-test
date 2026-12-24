"""Standalone fictional notification tests in a network-disabled container.

Requires the cached postgres:16 image and the managed local Docker socket.
This synthetic schema is not the complete Supabase/Auth/PostgREST chain.
"""
from pathlib import Path
import json
import os
import subprocess
import time
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)
OMIT = {"DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH",
        "OPENAI_API_KEY", "OPENAI_BASE_URL", "SERPER_API_KEY", "SUPABASE_ACCESS_TOKEN", "SUPABASE_DB_PASSWORD"}
ENV = {key: value for key, value in os.environ.items() if key not in OMIT}
DOCKER = ["docker", "--host=unix:///var/run/docker.sock"]
NAME = "codex-m9-notify-" + uuid4().hex[:12]
PSQL = DOCKER + ["exec", "-i", NAME, "psql", "-X", "-qAt", "-U", "postgres", "-d", "postgres", "-v", "ON_ERROR_STOP=1"]

SETUP = """
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
CREATE ROLE service_role NOLOGIN;
CREATE SCHEMA talent_private;
-- Test against a stronger assumption than the existing schema grants: even
-- if all application roles can resolve private objects, table access fails.
GRANT USAGE ON SCHEMA talent_private TO anon,authenticated,service_role;
CREATE TABLE public.talent_roles(id uuid PRIMARY KEY,client_id uuid NOT NULL,owner_id uuid NOT NULL);
CREATE TABLE public.talent_applications(id uuid PRIMARY KEY,job_id uuid NOT NULL REFERENCES public.talent_roles(id));
CREATE TABLE talent_private.interviews(id uuid PRIMARY KEY,client_id uuid NOT NULL,job_id uuid NOT NULL,
 owner_id uuid NOT NULL,candidate_kind text NOT NULL,candidate_id uuid NOT NULL,status text NOT NULL);
CREATE TABLE talent_private.manager_access(id uuid PRIMARY KEY,client_id uuid NOT NULL,job_id uuid NOT NULL,owner_id uuid NOT NULL);
CREATE TABLE talent_private.manager_feedback(invitation_id uuid NOT NULL REFERENCES talent_private.manager_access(id),
 request_id uuid NOT NULL,candidate_kind text NOT NULL,candidate_id uuid NOT NULL,PRIMARY KEY(invitation_id,request_id));
"""


def psql(sql, *, check=True):
    return subprocess.run(PSQL, input=sql, text=True, capture_output=True, env=ENV, check=check)


def concurrent(first, second):
    a = subprocess.Popen(PSQL, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=ENV)
    a.stdin.write(first)
    a.stdin.close()
    time.sleep(0.3)
    b = subprocess.Popen(PSQL, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=ENV)
    out_b, err_b = b.communicate(second, timeout=30)
    a.wait(timeout=30)
    out_a, err_a = a.stdout.read(), a.stderr.read()
    return (a.returncode, out_a, err_a), (b.returncode, out_b, err_b)


started = False
try:
    subprocess.run(DOCKER + ["run", "-d", "--rm", "--pull=never", "--name", NAME, "--network", "none",
                             "-e", "POSTGRES_HOST_AUTH_METHOD=trust", "postgres:16"],
                   check=True, env=ENV, stdout=subprocess.DEVNULL)
    started = True
    mode = subprocess.check_output(DOCKER + ["inspect", "--format", "{{.HostConfig.NetworkMode}}", NAME], env=ENV, text=True).strip()
    if mode != "none":
        raise RuntimeError("Notification test container must be network-disabled")
    for _ in range(60):
        if subprocess.run(DOCKER + ["exec", NAME, "pg_isready", "-U", "postgres"], env=ENV,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            break
        time.sleep(0.5)
    else:
        raise RuntimeError("Disposable PostgreSQL did not become ready")

    migration = (ROOT / "supabase/migrations/20261224000900_module9_notification_foundation.sql").read_text()
    checks = (ROOT / "backend/tests/module9_notification_checks.sql").read_text()
    psql(SETUP + "\n" + migration + "\n" + checks)
    psql("UPDATE talent_private.m9_notification_dev_gate SET enabled=true WHERE singleton;")

    # The only exposed RPCs require service_role; neither that role nor
    # application roles can inspect the underlying private tables directly.
    for role in ("anon", "authenticated", "service_role"):
        denied = psql(f"SET ROLE {role}; SELECT * FROM talent_private.m9_mock_notification_intents;", check=False)
        assert denied.returncode != 0 and "permission denied" in denied.stderr.lower()
    for role in ("anon", "authenticated"):
        denied = psql(f"SET ROLE {role}; SELECT public.m9_list_mock_notification_intents(1);", check=False)
        assert denied.returncode != 0 and "permission denied" in denied.stderr.lower()
    listing = psql("SET ROLE service_role; SELECT public.m9_list_mock_notification_intents(50);").stdout.strip()
    items = json.loads(listing)["items"]
    assert len(items) == 2 and all(set(item) == {"id", "event_type", "client_id", "job_id", "candidate_kind", "candidate_id", "state"} for item in items)

    job = "10000000-0000-4000-8000-000000000002"
    app = "10000000-0000-4000-8000-000000000020"
    first = f"BEGIN; INSERT INTO public.talent_applications(id,job_id) VALUES('{app}','{job}') ON CONFLICT DO NOTHING; SELECT pg_sleep(1); COMMIT;"
    second = f"INSERT INTO public.talent_applications(id,job_id) VALUES('{app}','{job}') ON CONFLICT DO NOTHING;"
    a, b = concurrent(first, second)
    assert a[0] == b[0] == 0, (a, b)
    assert psql(f"SELECT count(*) FROM talent_private.m9_mock_notification_intents WHERE event_type='new_applicant' AND candidate_id='{app}';").stdout.strip() == "1"
    event = int(psql(f"SELECT id FROM talent_private.m9_mock_notification_intents WHERE event_type='new_applicant' AND candidate_id='{app}';").stdout)
    key = "10000000-0000-4000-8000-000000000021"
    call = f"SELECT public.m9_process_mock_notification({event},'{key}');"
    a, b = concurrent("BEGIN; SET LOCAL ROLE service_role; " + call + " SELECT pg_sleep(1); COMMIT;", "SET ROLE service_role; " + call)
    assert a[0] == b[0] == 0, (a, b)
    assert json.loads(a[1].strip()) == json.loads(b[1].strip())
    assert psql(f"SELECT count(*) FROM talent_private.m9_mock_notification_intents WHERE id={event} AND state='mock_processed' AND mock_request_id='{key}';").stdout.strip() == "1"

    app2 = "10000000-0000-4000-8000-000000000022"
    psql(f"INSERT INTO public.talent_applications(id,job_id) VALUES('{app2}','{job}');")
    event2 = int(psql(f"SELECT id FROM talent_private.m9_mock_notification_intents WHERE candidate_id='{app2}';").stdout)
    first = f"BEGIN; SET LOCAL ROLE service_role; SELECT public.m9_process_mock_notification({event2},'{key}'); SELECT pg_sleep(1); COMMIT;"
    second = f"SET ROLE service_role; SELECT public.m9_process_mock_notification({event2},'10000000-0000-4000-8000-000000000023');"
    a, b = concurrent(first, second)
    assert a[0] == 0 and b[0] != 0 and "already processed" in b[2].lower(), (a, b)

    # Gate disable waits for an enabled source transaction; later sources are
    # not replayed when the gate is turned back on.
    app3 = "10000000-0000-4000-8000-000000000024"
    first = f"BEGIN; INSERT INTO public.talent_applications(id,job_id) VALUES('{app3}','{job}'); SELECT pg_sleep(1); COMMIT;"
    second = "UPDATE talent_private.m9_notification_dev_gate SET enabled=false WHERE singleton;"
    a, b = concurrent(first, second)
    assert a[0] == b[0] == 0, (a, b)
    assert psql(f"SELECT count(*) FROM talent_private.m9_mock_notification_intents WHERE candidate_id='{app3}';").stdout.strip() == "1"
    app4 = "10000000-0000-4000-8000-000000000025"
    psql(f"INSERT INTO public.talent_applications(id,job_id) VALUES('{app4}','{job}'); UPDATE talent_private.m9_notification_dev_gate SET enabled=true WHERE singleton;")
    assert psql(f"SELECT count(*) FROM talent_private.m9_mock_notification_intents WHERE candidate_id='{app4}';").stdout.strip() == "0"
    print("PASS: mock-only notification transactions, permissions, idempotency and concurrent processing")
finally:
    if started:
        subprocess.run(DOCKER + ["rm", "-f", NAME], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
