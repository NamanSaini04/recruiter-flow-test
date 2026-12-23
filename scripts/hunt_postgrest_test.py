"""Synthetic PostgREST permissions; run only on the internal disposable test network."""
import json
import os
import subprocess
import time
import jwt

DB = "codex-hunt-pgrst-db"
NETWORK = "codex-hunt-pgrst-network"
DOCKER = ["docker", "--host=unix:///var/run/docker.sock"]
ENV = {k: v for k, v in os.environ.items() if k not in {"DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"}}
SECRET = "fictional-local-only-signing-secret-not-for-real-use"


def run(*args):
    return subprocess.run([*DOCKER, *args], env=ENV, capture_output=True, text=True, check=True).stdout.strip()


assert run("network", "inspect", "--format", "{{.Internal}}", NETWORK) == "true"
assert run("inspect", "--format", '{{index .Config.Labels "com.docker.compose.project"}}', DB) in ("", "<no value>")


def token(sub, session):
    return jwt.encode({"role": "authenticated", "sub": sub, "session_id": session, "exp": int(time.time()) + 300}, SECRET, algorithm="HS256")


def request(path, body=None, credential=None, method=None):
    data = "" if body is None else json.dumps(body)
    method = method or ("GET" if body is None else "POST")
    headers = [f"{method} {path} HTTP/1.1", "Host: codex-hunt-pgrst", "Content-Type: application/json", "Connection: close", f"Content-Length: {len(data.encode())}"]
    if credential:
        headers.append("Authorization: Bearer " + credential)
    raw = ("\r\n".join(headers) + "\r\n\r\n" + data).encode()
    cmd = [*DOCKER, "exec", "-i", DB, "bash", "-c", "exec 3<>/dev/tcp/codex-hunt-pgrst/3000; cat >&3; cat <&3"]
    response = subprocess.run(cmd, input=raw, capture_output=True, check=True, env=ENV, timeout=15).stdout
    status = int(response.split(b" ", 2)[1])
    body_bytes = response.split(b"\r\n\r\n", 1)[1]
    first, last = body_bytes.find(b"{"), body_bytes.rfind(b"}")
    payload = json.loads(body_bytes[first:last + 1]) if first >= 0 else None
    return status, payload


owner = token("00000000-0000-4000-8000-000000000002", "00000000-0000-4000-8000-000000000001")
other = token("00000000-0000-4000-8000-000000000008", "00000000-0000-4000-8000-000000000007")
base = {"p_client_id": "00000000-0000-4000-8000-000000000004", "p_job_id": "00000000-0000-4000-8000-000000000003"}
status, _ = request("/rpc/consume_hunt_search_quota", base); assert status in (401, 403, 404), status
status, _ = request("/rpc/consume_hunt_search_quota", base, other); assert status == 404, status
status, _ = request("/rpc/consume_hunt_search_quota", base, owner); assert status == 200, status
source = {**base, "p_source_url": "https://www.linkedin.com/in/fictional-pgrst/", "p_source_title": "Fictional Engineer"}
status, _ = request("/rpc/save_hunt_candidate", source); assert status in (401, 403, 404), status
status, data = request("/rpc/save_hunt_candidate", source, owner); assert status == 200 and data["created"] is True, status
assert data["candidate"]["source_provider"] == "recruiter_submitted"
candidate = data["candidate"]["id"]
status, data = request("/rpc/save_hunt_candidate", source, owner); assert status == 200 and data["created"] is False and data["candidate"]["id"] == candidate
status, _ = request("/rpc/list_hunt_candidates", {**base, "p_offset": 0}, other); assert status == 404, status
status, _ = request("/talent_hunt_events?select=id", credential=owner); assert status in (401, 403, 404), status
stage = {**base, "p_candidate_id": candidate, "p_expected_stage": "Hunted", "p_new_stage": "Under Review", "p_reason": "Fictional review"}
status, _ = request("/rpc/change_hunt_stage", stage, other); assert status == 404, status
status, _ = request("/rpc/change_hunt_stage", stage, owner); assert status == 200, status
status, _ = request("/rpc/change_hunt_stage", stage, owner); assert status == 409, status
link = {**base, "p_candidate_id": candidate, "p_expected_application_id": None, "p_expected_link_revision": 0,
        "p_application_id": "00000000-0000-4000-8000-000000000005", "p_reason": "Fictional match",
        "p_confirmed_same_person": False}
status, _ = request("/rpc/link_hunt_application", link, owner); assert status == 422, status
link["p_confirmed_same_person"] = True
status, data = request("/rpc/link_hunt_application", link, owner); assert status == 200 and data["link_revision"] == 1, status
status, data = request("/rpc/get_hunt_history", {**base, "p_candidate_id": candidate, "p_offset": 0}, owner)
assert status == 200 and len(data["events"]) == 2 and {e["action"] for e in data["events"]} == {"stage", "link_application"}, status
print("HUNT synthetic PostgREST owner, anonymous, cross-owner, duplicate, stage, link and audit checks passed")
