import json
import secrets
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4, UUID

import httpx


config = json.loads(
    subprocess.check_output(
        ["npx", "supabase@3.7.0", "status", "-o", "json"],
        cwd=Path.home() / "supabase-m1-test.QKQvfL",
        text=True,
        stderr=subprocess.DEVNULL,
    )
)

url = urlsplit(config["API_URL"])

if (
    url.scheme != "http"
    or url.hostname not in ("localhost", "127.0.0.1")
    or not url.port
    or url.username
    or url.password
    or url.path not in ("", "/")
    or url.query
    or url.fragment
):
    raise SystemExit("Refusing non-local Supabase connection.")

SUPABASE = f"http://127.0.0.1:{url.port}"
BACKEND = "http://127.0.0.1:8001"

admin_key = config["SERVICE_ROLE_KEY"]
public_key = config.get("ANON_KEY") or config["PUBLISHABLE_KEY"]

admin_headers = {
    "apikey": admin_key,
    "Authorization": f"Bearer {admin_key}",
}

http = httpx.Client(timeout=20, trust_env=False)

run_id = uuid4().hex
created_users = []
cleanup_failures = []


def expect(response, status, label):
    if response.status_code != status:
        raise AssertionError(
            f"{label}: expected {status}, "
            f"received {response.status_code}"
        )
    return response.json()


def api(method, path, status, token=None, body=None):
    headers = {}

    if token:
        headers["Authorization"] = f"Bearer {token}"

    response = http.request(
        method,
        BACKEND + path,
        headers=headers,
        json=body,
    )

    return expect(response, status, path)


def create_test_user(label):
    email = f"approval-{label}-{run_id}@example.com"
    password = "Aa9!" + secrets.token_urlsafe(24)

    response = http.post(
        SUPABASE + "/auth/v1/admin/users",
        headers=admin_headers,
        json={
            "email": email,
            "password": password,
            "email_confirm": True,
        },
    )

    if response.status_code not in (200, 201):
        raise AssertionError("Test account creation failed.")

    data = response.json()
    user = data.get("user", data)
    user_id = str(UUID(user["id"]))
    created_users.append(user_id)

    session = api(
        "POST",
        "/session",
        200,
        body={"email": email, "password": password},
    )

    return user_id, session["access_token"]


def framework(first_weight, second_weight):
    return {
        "competencies": [
            {
                "name": "Python",
                "description": "Develop Python applications.",
                "weight": first_weight,
            },
            {
                "name": "SQL",
                "description": "Query structured data.",
                "weight": second_weight,
            },
        ]
    }


try:
    owner_id, owner_token = create_test_user("owner")
    other_id, other_token = create_test_user("other")

    print("PASS 01: Real Supabase authentication")

    api("GET", "/clients", 401)

    print("PASS 02: Unauthenticated access rejected")

    client = api(
        "POST",
        "/clients",
        201,
        owner_token,
        {"name": f"Approval Integration {run_id}"},
    )

    jobs_path = f"/clients/{client['id']}/jobs"

    job = api(
        "POST",
        jobs_path,
        201,
        owner_token,
        {
            "title": "Integration Test Engineer",
            "location": "Dubai, UAE",
            "job_description": "Develop Python and SQL applications.",
        },
    )

    job_path = jobs_path + "/" + job["id"]
    approval_path = job_path + "/competencies/approve"

    revision = job["competency_revision"]

    assert revision == 0

    print("PASS 03: Client and draft creation")

    api(
        "POST", approval_path, 409,
        owner_token,
        {"expected_revision": revision},
    )

    print("PASS 04: Empty framework approval rejected")

    saved = api(
        "PATCH", job_path, 200,
        owner_token,
        {"competency_framework": framework(60, 40)},
    )

    revision = saved["competency_revision"]
    assert revision == 1
    assert saved["competency_framework"] == framework(60, 40)

    print("PASS 05: Framework saved and revision incremented")

    approved = api(
        "POST", approval_path, 200,
        owner_token,
        {"expected_revision": revision},
    )

    approval_time = approved["competency_approved_at"]

    assert approval_time
    assert approved["competency_approved_by"] == owner_id
    assert approved["competency_revision"] == revision
    assert approved["status"] == "Draft"

    print("PASS 06: Competency framework approved")

    records = api("GET", jobs_path, 200, owner_token)

    persisted = next(
        row for row in records if row["id"] == job["id"]
    )

    assert persisted["competency_approved_at"] == approval_time

    print("PASS 07: Approval persisted in PostgreSQL")

    repeated = api(
        "POST", approval_path, 200,
        owner_token,
        {"expected_revision": revision},
    )

    assert repeated["competency_approved_at"] == approval_time

    print("PASS 08: Repeated approval is idempotent")

    unrelated = api(
        "PATCH", job_path, 200,
        owner_token,
        {"hiring_manager_name": "Test Manager"},
    )

    assert unrelated["competency_approved_at"] == approval_time
    assert unrelated["competency_revision"] == revision

    print("PASS 09: Unrelated edit preserves approval")

    changed = api(
        "PATCH", job_path, 200,
        owner_token,
        {"competency_framework": framework(50, 50)},
    )

    assert changed["competency_approved_at"] is None
    assert changed["competency_approved_by"] is None
    assert changed["competency_revision"] == revision + 1

    print("PASS 10: Relevant edit invalidates approval")

    api(
        "POST", approval_path, 409,
        owner_token,
        {"expected_revision": revision},
    )

    print("PASS 11: Outdated revision rejected")

    current_revision = changed["competency_revision"]

    api(
        "POST", approval_path, 404,
        other_token,
        {"expected_revision": current_revision},
    )

    print("PASS 12: Other recruiter cannot approve")

    reapproved = api(
        "POST", approval_path, 200,
        owner_token,
        {"expected_revision": current_revision},
    )

    assert reapproved["competency_approved_at"]
    assert reapproved["competency_approved_by"] == owner_id

    print("PASS 13: Updated revision successfully approved")

    direct = http.patch(
        SUPABASE + "/rest/v1/talent_roles",
        headers={
            "apikey": public_key,
            "Authorization": f"Bearer {owner_token}",
            "Prefer": "return=representation",
        },
        params={"id": f"eq.{job['id']}"},
        json={"competency_revision": 999999},
    )

    assert direct.status_code == 403

    records = api("GET", jobs_path, 200, owner_token)

    persisted = next(
        row for row in records if row["id"] == job["id"]
    )

    assert persisted["competency_revision"] == current_revision
    assert persisted["competency_approved_at"] == (
        reapproved["competency_approved_at"]
    )

    print("PASS 14: Direct revision manipulation blocked")

    cleared = api(
        "PATCH", job_path, 200,
        owner_token,
        {"competency_framework": None},
    )

    assert cleared["competency_approved_at"] is None
    assert cleared["competency_approved_by"] is None
    assert cleared["competency_framework"] is None

    api(
        "POST", approval_path, 409,
        owner_token,
        {"expected_revision": cleared["competency_revision"]},
    )

    print("PASS 15: Framework removal invalidates approval")

finally:
    for user_id in reversed(created_users):
        try:
            response = http.delete(
                SUPABASE + "/auth/v1/admin/users/" + user_id,
                headers=admin_headers,
            )

            if response.status_code not in (200, 204):
                cleanup_failures.append(user_id)

        except httpx.RequestError:
            cleanup_failures.append(user_id)

    http.close()

    if cleanup_failures:
        print("Cleanup requires attention:", cleanup_failures)
    else:
        print("Temporary test accounts removed.")

assert not cleanup_failures

print("\nAll 15 live Supabase integration tests passed.")