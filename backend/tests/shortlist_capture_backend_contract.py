"""Fictional backend-to-synthetic-Postgres contract, no external networking.

Invoked by shortlist_capture_postgres.py only with its own disposable,
network-disabled local container. HTTP/Auth/PostgREST are intentionally
mocked at the transport boundary; SQL migrations and backend handlers are real.
"""
import json
import os
import re
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

if len(sys.argv) != 2 or not re.fullmatch(r"codex-shortlist-capture-[a-f0-9]{12}", sys.argv[1]):
    raise SystemExit("Require the dedicated disposable shortlist test container.")
container = sys.argv[1]
env = {key:value for key,value in os.environ.items() if key not in (
    "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH",
    "OPENAI_API_KEY", "OPENAI_BASE_URL", "SERPER_API_KEY", "PSYCHOMETRIC_PRIVATE_SOURCE_DIR",
    "PSYCHOMETRIC_PRIVATE_SOURCE_VERSION", "SUPABASE_CANDIDATE_SERVICE_KEY")}
docker = ["docker", "--host=unix:///var/run/docker.sock"]
if subprocess.check_output(docker + ["inspect", "--format", "{{.HostConfig.NetworkMode}}", container], env=env, text=True).strip() != "none":
    raise SystemExit("The disposable test container must have no network.")
root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / "backend"))
os.environ.update({"APP_MODE": "cloud", "SUPABASE_URL": "https://supabase.example.invalid",
                   "SUPABASE_PUBLISHABLE_KEY": "fictional-test-only", "FRONTEND_ORIGIN": "http://127.0.0.1:13077"})
for key in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "SERPER_API_KEY", "PSYCHOMETRIC_PRIVATE_SOURCE_DIR", "PSYCHOMETRIC_PRIVATE_SOURCE_VERSION", "SUPABASE_CANDIDATE_SERVICE_KEY"):
    os.environ.pop(key, None)

from fastapi import HTTPException
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader
from io import BytesIO
import socket
import httpx

# Python cannot open any INET socket or issue a real HTTP request. The local
# Docker CLI runs as a separate process using the explicit Unix socket only.
_real_connect = socket.socket.connect

def _deny_network(sock, address):
    if sock.family in (socket.AF_INET, socket.AF_INET6):
        raise RuntimeError("Network disabled in fictional contract test.")
    return _real_connect(sock, address)

socket.socket.connect = _deny_network
httpx.request = lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("HTTP disabled in fictional contract test."))

import psychometric
import main

owner, session = "00000000-0000-4000-8000-000000000002", "00000000-0000-4000-8000-000000000001"
other, other_session = "00000000-0000-4000-8000-000000000008", "00000000-0000-4000-8000-000000000007"
client, job, candidate, template, assignment, response_id, interview, question, request_id, assessment = [str(uuid4()) for _ in range(10)]
framework = {"competencies": [{"name": "Fictional skill", "description": "Fictional requirement", "weight": 100}]}
spec = psychometric.source_template("foundation", "integrated", "fictional-demo-v1")
answers = [{"item_id": item["id"], "value": item["options"][0]["id"] if item["part"] == "A" else 3 if item["part"] == "B" else "Fictional private reflection."} for item in spec["items"]]
result = psychometric.score_responses(spec, answers)
ai_result = {"competencies": [{"competency_name": "Fictional skill", "score": 70, "rationale": "Fictional AI rationale",
             "evidence": [{"source": "cv", "question_id": None, "quote": "Fictional CV evidence"}], "missing_evidence": []}]}
psql = docker + ["exec", "-i", container, "psql", "-X", "-qAt", "-U", "postgres", "-d", "assessment_generation_test", "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=verbose"]


def literal(value):
    if value is None: return "NULL"
    if isinstance(value, (dict, list)):
        return "'" + json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("'", "''") + "'::jsonb"
    if type(value) is int: return str(value)
    if isinstance(value, str): return "'" + value.replace("'", "''") + "'"
    raise TypeError("Unsupported test parameter")


def execute(sql, *, role=None, actor=owner, auth_session=session):
    prefix = ""
    if role:
        if role not in {"authenticated", "service_role", "anon"}: raise ValueError("Invalid test role")
        prefix = f"SET test.actor={literal(actor)}; SET test.session={literal(auth_session)}; SET ROLE {role}; "
    completed = subprocess.run(psql + ["-c", prefix + sql], env=env, text=True, capture_output=True, timeout=20)
    if completed.returncode:
        match = re.search(r"ERROR:\s+(PT\d{3})", completed.stderr)
        if match: raise HTTPException(int(match.group(1)[2:]), "Fictional local database rejected request.")
        raise RuntimeError("Synthetic database contract call failed.")
    output = completed.stdout.strip()
    return json.loads(output) if output else None


def call(name, values, role="authenticated", actor=owner, auth_session=session):
    allowed = {"get_shortlist_draft", "shortlist_capture_capabilities", "get_shortlist_request_result", "release_shortlist",
               "reconcile_shortlist_release", "get_shortlist_release", "save_shortlist_draft", "create_interview", "update_interview",
               "shortlist_capture_preflight", "shortlist_attest_capture"}
    if name not in allowed or any(not re.fullmatch(r"p_[a-z_]+", key) for key in values): raise ValueError("Unexpected test RPC")
    arguments = ",".join(key + " => " + literal(value) for key, value in values.items())
    return execute("SELECT public." + name + "(" + arguments + ");", role=role, actor=actor, auth_session=auth_session)


execute(f"UPDATE talent_private.interview_dev_gate SET enabled=true; UPDATE talent_private.psych_dev_gate SET enabled=true; "
        f"INSERT INTO public.talent_roles(id,client_id,owner_id,status,competency_revision,competency_framework,competency_approved_by) "
        f"VALUES({literal(job)},{literal(client)},{literal(owner)},'Active',0,{literal(framework)},{literal(owner)}); "
        f"INSERT INTO public.talent_applications(id,job_id,screening_revision,candidate_name) VALUES({literal(candidate)},{literal(job)},1,'Fictional Candidate'); "
        f"INSERT INTO public.talent_application_assessment_contexts(application_id,competency_revision,screening_revision,competency_framework,screening_questionnaire) "
        f"VALUES({literal(candidate)},1,1,{literal(framework)},{literal({'questions': []})}); "
        f"INSERT INTO public.talent_application_assessments(id,application_id,generated_by,model_id,rubric_version,assessment_result,overall_score,coverage,cv_text_available) "
        f"VALUES({literal(assessment)},{literal(candidate)},{literal(owner)},'fictional-mock-only','v1',{literal(ai_result)},70,100,true); "
        f"INSERT INTO public.talent_candidate_review_events(application_id,actor_id,action,assessment_id,competency_name,previous_value,updated_value,reason) "
        f"VALUES({literal(candidate)},{literal(owner)},'score_override',{literal(assessment)},'Fictional skill','70','80','Fictional override reason'); "
        f"INSERT INTO talent_private.psych_templates(id,client_id,job_id,owner_id,kind) VALUES({literal(template)},{literal(client)},{literal(job)},{literal(owner)},'integrated'); "
        f"INSERT INTO talent_private.psych_template_versions(template_id,version,label,spec,created_by) VALUES({literal(template)},1,'Fictional only',{literal(spec)},{literal(owner)}); "
        f"INSERT INTO talent_private.psych_assignments(id,client_id,job_id,owner_id,candidate_kind,candidate_id,template_id,template_version,spec,presentation,capability_hash,status,response_version) "
        f"VALUES({literal(assignment)},{literal(client)},{literal(job)},{literal(owner)},'apply',{literal(candidate)},{literal(template)},1,{literal(spec)},'[]',repeat('d',64),'completed',1); "
        f"INSERT INTO talent_private.psych_response_versions(assignment_id,version,request_id,capability_hash,base_version,responses,result) "
        f"VALUES({literal(assignment)},1,{literal(response_id)},repeat('d',64),0,{literal(answers)},{literal(result)});")

call("create_interview", {"p_client_id":client,"p_job_id":job,"p_interview_id":interview,"p_candidate_kind":"apply","p_candidate_id":candidate,
     "p_expected_competency_revision":0,"p_scheduled_at":"2026-12-30T10:00:00Z","p_duration_minutes":30,"p_interviewer_name":"Fictional interviewer",
     "p_questions":[{"id":question,"competency_name":"Fictional skill","question":"Describe a fictional example."}]})
call("save_shortlist_draft", {"p_client_id":client,"p_job_id":job,"p_expected_revision":0,"p_note":"Fictional shortlist",
     "p_items":[{"kind":"apply","id":candidate,"note":"Fictional note"}]})

# The actual SQL functions perform the role, session, owner, tenant, gate and
# concurrency checks. Only HTTP/PostgREST transport and token parsing are mocked.
def owner_rpc(name, client_id, job_id, user, extra=None):
    actor, token = user
    auth_session = session if token == "fictional-owner" else other_session
    return call(name, {"p_client_id":str(client_id), "p_job_id":str(job_id), **(extra or {})}, actor=str(actor), auth_session=auth_session)


def service_rpc(name, payload):
    return call(name, payload, role="service_role")

main.shortlist_rpc = owner_rpc
main.assessment_service_rpc = service_rpc
main.verified_assessment_session_id = lambda _actor, token: session if token == "fictional-owner" else other_session
main.require_isolated_recruiter_assessment_access = lambda: None
main.require_interview_mode = lambda: None
main.require_psychometric_mode = lambda: None
main.candidate_service_headers = lambda: {}
main.app.dependency_overrides[main.identity] = lambda: (owner, "fictional-owner")
http = TestClient(main.app)
path = f"/clients/{client}/jobs/{job}/shortlist"

capability = http.get(path + "/capabilities")
assert capability.status_code == 200 and capability.json() == {"review_mode":"enhanced"}
review = http.post(path + "/review", json={"expected_revision":1})
assert review.status_code == 200, review.status_code
preview = review.json()
assert "Fictional private reflection." not in review.text and '"responses"' not in review.text and '"spec"' not in review.text
assert len(preview["items"][0]["interviews"]) == 1 and len(preview["items"][0]["psychometric"]) == 1
captured_assessment = preview["items"][0]["assessment"]
assert captured_assessment["overall_score"] == 70 and captured_assessment["adjusted_overall_score"] == 80
assert captured_assessment["overrides"][0]["reason"] == "Fictional override reason"
assert captured_assessment["overrides"][0]["actor_id"] == owner
body = {"expected_revision":1,"request_id":request_id,"fingerprint":preview["fingerprint"]}
# Let the real synthetic-PostgreSQL release RPC commit, then simulate a lost
# HTTP response. The handler must perform a fresh authorized read of the same
# request and return the frozen receipt without issuing a second write.
release_writes = 0
def committed_then_response_lost(name, client_id, job_id, user, extra=None):
    global release_writes
    result = owner_rpc(name, client_id, job_id, user, extra)
    if name == "release_shortlist":
        release_writes += 1
        raise HTTPException(502, "Fictional response lost after commit.")
    return result
main.shortlist_rpc = committed_then_response_lost
released = http.post(path + "/releases/reviewed", json=body)
assert released.status_code == 200, released.status_code
assert release_writes == 1
snapshot = released.json()["release"]
assert snapshot["items"] == preview["items"]
assert execute(f"SELECT count(*) FROM talent_private.shortlist_releases WHERE request_id={literal(request_id)};") == 1
main.shortlist_rpc = owner_rpc

# Change live evidence after commit. The old release, both exports and a
# same-ID retry must still reflect only the original stored snapshot.
call("update_interview", {"p_client_id":client,"p_job_id":job,"p_interview_id":interview,"p_expected_revision":1,
     "p_request_id":str(uuid4()),"p_status":"completed","p_scheduled_at":"2026-12-30T10:00:00Z","p_duration_minutes":30,
     "p_interviewer_name":"Fictional interviewer","p_notes":"New later note","p_answers":[],
     "p_evaluations":[{"competency_name":"Fictional skill","rating":70,"evidence":"Later fictional evidence","note":""}]})
old = http.get(path + "/releases/1")
assert old.status_code == 200 and old.json() == snapshot
retried = http.post(path + "/releases/reviewed", json=body)
assert retried.status_code == 200 and retried.json()["release"] == snapshot
pdf = http.get(path + "/releases/1/export?format=pdf")
xlsx = http.get(path + "/releases/1/export?format=xlsx")
assert pdf.status_code == 200 and xlsx.status_code == 200
pdf_text = " ".join(page.extract_text() or "" for page in PdfReader(BytesIO(pdf.content)).pages)
sheet = load_workbook(BytesIO(xlsx.content), data_only=False).active
xlsx_text = " ".join(str(value or "") for row in sheet.values for value in row)
for text in (pdf_text, xlsx_text):
    assert "Fictional interviewer" in text and "fictional-demo-v1" in text and "Fictional override reason" in text
    assert "New later note" not in text and "Fictional private reflection." not in text

main.app.dependency_overrides[main.identity] = lambda: (other, "fictional-other")
assert http.get(path + "/capabilities").status_code == 404
assert http.get(path + "/releases/1").status_code == 404
assert http.post(path + "/review", json={"expected_revision":1}).status_code == 404
assert http.post(path + "/releases/reviewed", json=body).status_code == 404
assert execute(f"SELECT count(*) FROM talent_private.shortlist_releases WHERE request_id={literal(request_id)};") == 1
print("PASS: fictional backend-to-synthetic-PostgreSQL review, release, retry, exports and owner isolation")
