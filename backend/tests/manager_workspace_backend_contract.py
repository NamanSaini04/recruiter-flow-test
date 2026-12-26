"""Fictional manager API-to-synthetic-PostgreSQL contract, offline only.

Called only by the dedicated network-disabled manager PostgreSQL harness.
Backend request handlers and SQL RPCs are real; Auth and PostgREST transport
are deliberately replaced with synthetic sessions and a local psql adapter.
No invitation code, bearer token or candidate text is printed.
"""
import json
from io import BytesIO
import os
import re
import socket
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

if len(sys.argv) != 2 or not re.fullmatch(r"codex-manager-workspace-[a-f0-9]{12}", sys.argv[1]):
    raise SystemExit("Require the dedicated disposable manager test container.")
container = sys.argv[1]
excluded = {
    "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH",
    "OPENAI_API_KEY", "OPENAI_BASE_URL", "SERPER_API_KEY", "PSYCHOMETRIC_PRIVATE_SOURCE_DIR",
    "PSYCHOMETRIC_PRIVATE_SOURCE_VERSION", "SUPABASE_CANDIDATE_SERVICE_KEY",
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy",
    "RENDER", "VERCEL", "K_SERVICE", "DYNO", "AWS_LAMBDA_FUNCTION_NAME", "FLY_APP_NAME",
    "GAE_ENV", "FUNCTION_TARGET", "AZURE_FUNCTIONS_ENVIRONMENT",
}
for key in list(os.environ):
    if key in excluded or key.startswith(("RAILWAY_", "VERCEL_", "RENDER_")):
        os.environ.pop(key, None)
env = dict(os.environ)
docker = ["docker", "--host=unix:///var/run/docker.sock"]
if subprocess.check_output(docker + ["inspect", "--format", "{{.HostConfig.NetworkMode}}", container], env=env, text=True).strip() != "none":
    raise SystemExit("The disposable test container must have no network.")
root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / "backend"))
os.environ.update({"APP_MODE": "cloud", "SUPABASE_URL": "http://127.0.0.1:65431",
                   "SUPABASE_PUBLISHABLE_KEY": "fictional-test-only", "FRONTEND_ORIGIN": "http://127.0.0.1:13077",
                   "ASSESSMENT_LOCAL_SUPABASE_PORT": "65431", "ASSESSMENT_ISOLATED_LOCAL_ONLY": "true",
                   "RECRUITER_ASSESSMENT_DEV_ENABLED": "true", "MANAGER_WORKSPACE_DEV_ENABLED": "true"})

from fastapi import HTTPException
from fastapi.testclient import TestClient
import httpx
import jwt
from openpyxl import load_workbook
from pypdf import PdfReader
import time

# Deny real HTTP and all IPv4/IPv6 connects before importing the application.
# The Docker CLI uses only its explicit Unix socket in a separate process.
_real_connect = socket.socket.connect

def deny_inet(sock, address):
    if sock.family in (socket.AF_INET, socket.AF_INET6):
        raise RuntimeError("Network disabled in fictional contract test.")
    return _real_connect(sock, address)

socket.socket.connect = deny_inet
httpx.request = lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("HTTP disabled in fictional contract test."))
import main

owner = "00000000-0000-4000-8000-000000000002"
owner_session = "00000000-0000-4000-8000-000000000001"
other = "00000000-0000-4000-8000-000000000008"
other_session = "00000000-0000-4000-8000-000000000007"
manager, manager_session = str(uuid4()), str(uuid4())
client_id, job_id, candidate_id, assessment_id, release_id, second_release_id, invite_id, feedback_id, revoke_id = [str(uuid4()) for _ in range(9)]
framework = {"competencies": [{"name": "Fictional skill", "description": "Fictional requirement", "weight": 100}]}
assessment_result = {"competencies": [{"competency_name": "Fictional skill", "score": 70,
    "rationale": "Fictional rationale", "evidence": [{"source": "cv", "question_id": None,
    "quote": "Fictional CV evidence"}], "missing_evidence": []}]}
assessment = {"assessment_id": assessment_id, "competency_revision": 1, "model_id": "fictional-mock-only",
    "framework": framework, "assessment_result": assessment_result, "overall_score": 70, "coverage": 100,
    "overrides": [], "adjusted_overall_score": 70, "adjusted_coverage": 100}

def released(version, release):
    return {"client_id": client_id, "job_id": job_id, "version": version, "release_id": release,
            "released_at": "2026-12-24T10:00:00Z", "released_by": owner, "draft_revision": 1,
            "note": "Fictional shortlist", "items": [{"kind": "apply", "id": candidate_id,
            "label": "Fictional candidate", "note": "Fictional note", "assessment": assessment}]}

snapshot = released(1, release_id)
second_snapshot = released(2, second_release_id)
psql = docker + ["exec", "-i", container, "psql", "-X", "-qAt", "-U", "postgres", "-d", "assessment_generation_test", "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=verbose"]


def literal(value):
    if value is None:
        return "NULL"
    if isinstance(value, (dict, list)):
        return "'" + json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("'", "''") + "'::jsonb"
    if type(value) is int:
        return str(value)
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    raise TypeError("Unsupported test parameter")


def execute(sql, *, role=None, actor=owner, auth_session=owner_session):
    prefix = ""
    if role:
        if role not in {"authenticated", "service_role", "anon"}:
            raise ValueError("Invalid test role")
        prefix = f"SET test.actor={literal(actor)}; SET test.session={literal(auth_session)}; SET ROLE {role}; "
    completed = subprocess.run(psql + ["-c", prefix + sql], env=env, text=True, capture_output=True, timeout=20)
    if completed.returncode:
        match = re.search(r"ERROR:\s+(PT\d{3})", completed.stderr)
        if match:
            raise HTTPException(int(match.group(1)[2:]), "Fictional local database rejected request.")
        raise RuntimeError("Synthetic manager database contract call failed.")
    output = completed.stdout.strip()
    return json.loads(output) if output else None


def rpc(name, values, *, role="authenticated", actor=owner, auth_session=owner_session):
    allowed = {"get_shortlist_release", "manager_create_invite", "manager_redeem_invite", "manager_list_access",
               "manager_revoke_access", "manager_list_grants", "manager_get_release", "manager_write_feedback",
               "manager_list_feedback", "manager_owner_feedback", "manager_owner_history"}
    if name not in allowed or any(not re.fullmatch(r"p_[a-z_]+", key) for key in values):
        raise ValueError("Unexpected test RPC")
    arguments = ",".join(key + " => " + literal(value) for key, value in values.items())
    return execute("SELECT public." + name + "(" + arguments + ");", role=role, actor=actor, auth_session=auth_session)


execute(f"INSERT INTO auth.users(id,email_confirmed_at) VALUES({literal(manager)},now()); "
        f"INSERT INTO auth.sessions(id,user_id) VALUES({literal(manager_session)},{literal(manager)}); "
        f"UPDATE talent_private.manager_dev_gate SET enabled=true; "
        f"INSERT INTO public.talent_roles(id,client_id,owner_id,status,competency_revision,competency_framework,competency_approved_by) "
        f"VALUES({literal(job_id)},{literal(client_id)},{literal(owner)},'Active',0,{literal(framework)},{literal(owner)}); "
        f"INSERT INTO public.talent_applications(id,job_id,screening_revision,candidate_name) "
        f"VALUES({literal(candidate_id)},{literal(job_id)},1,'Fictional candidate'); "
        f"INSERT INTO talent_private.shortlist_releases(job_id,version,request_id,client_id,actor_id,draft_revision,result_revision,released_at,has_hunt_assessment,snapshot) VALUES "
        f"({literal(job_id)},1,{literal(release_id)},{literal(client_id)},{literal(owner)},1,2,now(),false,{literal(snapshot)}), "
        f"({literal(job_id)},2,{literal(second_release_id)},{literal(client_id)},{literal(owner)},1,2,now(),false,{literal(second_snapshot)});")


def test_token(actor, session):
    return jwt.encode({"sub": actor, "role": "authenticated", "session_id": session,
                       "exp": int(time.time()) + 1800}, "fictional-local-contract-signing-key-only-32-bytes", algorithm="HS256")

sessions = {owner: owner_session, other: other_session, manager: manager_session}
active = [owner, test_token(owner, owner_session)]
service_calls = []


def actor_and_session(token):
    claims = jwt.decode(token, options={"verify_signature": False})
    return claims["sub"], claims["session_id"]


def synthetic_cloud(method, path, token=None, **kwargs):
    prefix = "/rest/v1/rpc/"
    if method != "POST" or not path.startswith(prefix) or token is None:
        raise RuntimeError("Unexpected transport in fictional manager test.")
    actor, session = actor_and_session(token)
    return rpc(path[len(prefix):], kwargs.get("json") or {}, actor=actor, auth_session=session)


def synthetic_service(name, payload):
    service_calls.append((name, payload.copy()))
    return rpc(name, payload, role="service_role")


# Auth transport is mocked but existing verified-session parsing, backend
# endpoint validation, manager/shortlist wrappers and SQL authorization run.
main.cloud = synthetic_cloud
main.assessment_service_rpc = synthetic_service
main.require_owned_application_job = lambda _client, _job, user: ({}, user[1])
# The real ownership-checked manager RPC still enforces its SQL scope. These
# fixtures replace client/PostgREST table transport, not the manager handlers.
main.client_access = lambda _client, _user: None

def synthetic_rows(table, user, filters, columns, order=None):
    if table != "talent_roles" or columns != "id,client_id,owner_id" or order is not None:
        raise RuntimeError("Unexpected table lookup in fictional manager test.")
    return execute("SELECT coalesce(jsonb_agg(jsonb_build_object('id',id,'client_id',client_id,'owner_id',owner_id)),'[]'::jsonb) "
                   "FROM public.talent_roles WHERE id=" + literal(filters["id"]) + " AND client_id=" + literal(filters["client_id"]) + ";")

main.rows = synthetic_rows
main.app.dependency_overrides[main.identity] = lambda: tuple(active)
http = TestClient(main.app)
owner_path = f"/clients/{client_id}/jobs/{job_id}"


def as_actor(actor):
    active[:] = [actor, test_token(actor, sessions[actor])]


# Environment and database gates are both default-off; opt in only to this
# disposable fixture before testing normal operations.
os.environ["MANAGER_WORKSPACE_DEV_ENABLED"] = "false"
assert http.get("/manager/grants").status_code == 503
os.environ["MANAGER_WORKSPACE_DEV_ENABLED"] = "true"
execute("UPDATE talent_private.manager_dev_gate SET enabled=false;")
assert http.get("/manager/grants").status_code == 503
execute("UPDATE talent_private.manager_dev_gate SET enabled=true;")

body = {"invite_id": invite_id, "manager_id": manager, "version": 1}
issue = http.post(owner_path + "/manager-invitations", json=body)
assert issue.status_code == 200, issue.status_code
issued = issue.json()
assert issued["invitation"]["id"] == invite_id and issued["invitation"]["manager_id"] == manager
code = issued["code"]
assert len(code) == 80 and code not in json.dumps(service_calls) and code.split(".")[1] not in json.dumps(service_calls)
assert "no-store" in issue.headers.get("cache-control", "")

# The code does not authorize a different confirmed signed-in account.
as_actor(other)
assert http.post("/manager/invitations/redeem", json={"code": code}).status_code == 404
assert http.get("/manager/grants/" + invite_id).status_code == 404
assert http.get("/manager/grants/" + invite_id + "/export?format=pdf").status_code == 404
as_actor(manager)
accepted = http.post("/manager/invitations/redeem", json={"code": code})
assert accepted.status_code == 200 and accepted.json()["state"] == "active"
assert http.post("/manager/invitations/redeem", json={"code": code}).json() == accepted.json()
grants = http.get("/manager/grants")
assert grants.status_code == 200 and any(item["id"] == invite_id and item["version"] == 1 for item in grants.json()["items"])
retrieved = http.get("/manager/grants/" + invite_id)
assert retrieved.status_code == 200 and retrieved.json()["release"] == snapshot
assert http.get("/manager/grants/" + second_release_id).status_code == 404
for fmt, magic in (("pdf", b"%PDF"), ("xlsx", b"PK")):
    report = http.get("/manager/grants/" + invite_id + "/export?format=" + fmt)
    assert report.status_code == 200 and report.content.startswith(magic)
    assert report.headers["content-disposition"] == f'attachment; filename="shortlist-v1.{fmt}"'
    if fmt == "pdf":
        text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(report.content)).pages)
    else:
        book = load_workbook(BytesIO(report.content), data_only=False)
        text = "\n".join(str(cell.value) for sheet in book for row in sheet for cell in row if cell.value is not None)
    assert "Fictional candidate" in text and "Fictional CV evidence" in text
    assert "Fictional strength" not in text  # Feedback is never added to an immutable release.
    assert http.get("/manager/grants/" + second_release_id + "/export?format=" + fmt).status_code == 404
try:
    rpc("get_shortlist_release", {"p_client_id": client_id, "p_job_id": job_id, "p_version": 2}, actor=manager, auth_session=manager_session)
except HTTPException as exc:
    assert exc.status_code == 404
else:
    raise AssertionError("Manager could read an unassigned version.")

feedback = {"request_id": feedback_id, "expected_revision": 0, "candidate_kind": "apply", "candidate_id": candidate_id,
            "strengths": "Fictional strength", "concerns": "Fictional concern", "questions": "Fictional question"}
feedback_path = "/manager/grants/" + invite_id + "/feedback"
saved = http.post(feedback_path, json=feedback)
assert saved.status_code == 200 and saved.json()["revision"] == 1
assert http.post(feedback_path, json=feedback).json() == saved.json()
assert http.post(feedback_path, json={**feedback, "request_id": str(uuid4()), "candidate_id": str(uuid4())}).status_code == 404
assert http.post(feedback_path, json={**feedback, "request_id": str(uuid4())}).status_code == 409
history = http.get(feedback_path)
assert history.status_code == 200 and history.json()["items"] == [saved.json()]
after_feedback_pdf = http.get("/manager/grants/" + invite_id + "/export?format=pdf")
assert after_feedback_pdf.status_code == 200
assert "Fictional strength" not in "\n".join(page.extract_text() for page in PdfReader(BytesIO(after_feedback_pdf.content)).pages)

as_actor(other)
assert http.get(owner_path + "/manager-feedback?version=1").status_code == 404
as_actor(owner)
owner_feedback = http.get(owner_path + "/manager-feedback?version=1")
assert owner_feedback.status_code == 200 and owner_feedback.json()["items"] == [saved.json()]
audit = http.get(owner_path + "/manager-history?version=1")
assert audit.status_code == 200 and [row["action"] for row in audit.json()["events"]] == ["invited", "accepted", "feedback"]
# Closing a job must not block owner metadata discovery or revocation, even
# though the active-job helper would reject a normal snapshot operation.
execute("UPDATE public.talent_roles SET status='Closed' WHERE id=" + literal(job_id) + ";")
def closed_job(*_args):
    raise HTTPException(404, "Requisition unavailable.")
main.require_owned_application_job = closed_job
listed = http.get(owner_path + "/manager-invitations?version=1")
assert listed.status_code == 200 and any(item["id"] == invite_id for item in listed.json()["items"])
revoke_path = owner_path + "/manager-invitations/" + invite_id + "/revoke"
revocation = {"expected_revision": 2, "request_id": revoke_id}
revoked = http.post(revoke_path, json=revocation)
assert revoked.status_code == 200 and revoked.json()["state"] == "revoked"
assert http.post(revoke_path, json=revocation).json() == revoked.json()
execute("UPDATE public.talent_roles SET status='Active' WHERE id=" + literal(job_id) + ";")
main.require_owned_application_job = lambda _client, _job, user: ({}, user[1])
as_actor(manager)
assert http.get("/manager/grants/" + invite_id).status_code == 404
assert http.get("/manager/grants/" + invite_id + "/export?format=xlsx").status_code == 404
assert http.post(feedback_path, json=feedback).status_code == 404
as_actor(owner)
after = http.get(owner_path + "/manager-feedback?version=1")
assert after.status_code == 200 and after.json()["items"] == [saved.json()]
assert execute("SELECT snapshot FROM talent_private.shortlist_releases WHERE request_id=" + literal(release_id) + ";") == snapshot
print("PASS: fictional manager backend-to-synthetic-PostgreSQL invitation, exact release, feedback and revocation")
