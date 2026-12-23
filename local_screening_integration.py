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


from copy import deepcopy


questionnaire = {
    "questions": [
        {
            "competency_name": "Python",
            "question": "Describe a Python project.",
            "evaluation_guidance": (
                "Look for practical programming evidence."
            ),
        },
        {
            "competency_name": "SQL",
            "question": "Describe your SQL experience.",
            "evaluation_guidance": (
                "Look for database querying evidence."
            ),
        },
    ]
}


try:
    owner_id, owner_token = create_test_user("owner")
    other_id, other_token = create_test_user("other")

    print("PASS 01: Real Supabase authentication")


    client = api(
        "POST",
        "/clients",
        201,
        owner_token,
        {"name": f"Screening Integration {run_id}"},
    )

    jobs_path = f"/clients/{client['id']}/jobs"

    job = api(
        "POST",
        jobs_path,
        201,
        owner_token,
        {
            "title": "Data Engineer",
            "location": "Dubai",
            "job_description": (
                "Develop data pipelines using Python and SQL."
            ),
            "competency_framework": framework(60, 40),
        },
    )

    base = jobs_path + f"/{job['id']}"

    save_path = base + "/screening-questionnaire/save"

    revision = job["competency_revision"]

    assert job["screening_revision"] == 0
    assert job["screening_questionnaire"] is None

    print("PASS 02: Requisition creation and defaults")


    payload = {
        "expected_competency_revision": revision,
        "expected_screening_revision": 0,
        "questionnaire": deepcopy(questionnaire),
    }


    api(
        "POST",
        save_path,
        409,
        owner_token,
        payload,
    )

    print("PASS 03: Unapproved framework rejected")


    approved = api(
        "POST",
        base + "/competencies/approve",
        200,
        owner_token,
        {"expected_revision": revision},
    )

    assert approved["competency_approved_at"]
    assert approved["competency_approved_by"] == owner_id

    print("PASS 04: Competency approval")


    saved = api(
        "POST",
        save_path,
        200,
        owner_token,
        payload,
    )

    assert saved["screening_questionnaire"] == questionnaire
    assert saved["screening_revision"] == 1
    assert saved["screening_competency_revision"] == revision
    assert saved["screening_approved_at"] is None

    print("PASS 05: Questionnaire saved through Supabase RPC")


    records = api(
        "GET",
        jobs_path,
        200,
        owner_token,
    )

    loaded = next(
        record
        for record in records
        if record["id"] == job["id"]
    )

    assert loaded["screening_questionnaire"] == questionnaire
    assert loaded["screening_revision"] == 1

    print("PASS 06: Questionnaire persistence")


    payload["expected_screening_revision"] = 1

    unchanged = api(
        "POST",
        save_path,
        200,
        owner_token,
        payload,
    )

    assert unchanged["screening_revision"] == 1

    print("PASS 07: Unchanged save preserves revision")


    edited = deepcopy(questionnaire)

    edited["questions"][0]["question"] = (
        "Explain a challenging Python project."
    )

    payload["questionnaire"] = edited

    updated = api(
        "POST",
        save_path,
        200,
        owner_token,
        payload,
    )

    assert updated["screening_revision"] == 2
    assert updated["screening_questionnaire"] == edited

    print("PASS 08: Questionnaire edit")


    api(
        "POST",
        save_path,
        409,
        owner_token,
        payload,
    )

    print("PASS 09: Stale revision rejected")


    payload["expected_screening_revision"] = 2


    invalid = deepcopy(payload)

    invalid["questionnaire"]["questions"][0][
        "competency_name"
    ] = "Unknown Skill"

    api(
        "POST",
        save_path,
        422,
        owner_token,
        invalid,
    )

    print("PASS 10: Unknown competency rejected")


    api(
        "POST",
        save_path,
        401,
        body=payload,
    )

    print("PASS 11: Unauthenticated save rejected")


    api(
        "POST",
        save_path,
        404,
        other_token,
        payload,
    )

    print("PASS 12: Cross-account save rejected")


    forged = deepcopy(payload)
    forged["screening_approved_by"] = other_id

    api(
        "POST",
        save_path,
        422,
        owner_token,
        forged,
    )

    print("PASS 13: Forged approval rejected")


    unrelated = api(
        "PATCH",
        base,
        200,
        owner_token,
        {"hiring_manager_name": "Integration Manager"},
    )

    assert unrelated["screening_questionnaire"] == edited
    assert unrelated["screening_revision"] == 2
    assert unrelated["competency_approved_at"]

    print("PASS 14: Unrelated edit preserves questionnaire")


    changed = api(
        "PATCH",
        base,
        200,
        owner_token,
        {"title": "Senior Data Engineer"},
    )

    assert changed["competency_revision"] == revision + 1
    assert changed["competency_approved_at"] is None
    assert changed["screening_questionnaire"] == edited
    assert changed["screening_competency_revision"] == revision

    api(
        "POST",
        save_path,
        409,
        owner_token,
        payload,
    )

    print("PASS 15: Changed competency framework invalidates save")


    api(
        "POST",
        base + "/competencies/approve",
        200,
        owner_token,
        {"expected_revision": revision + 1},
    )

    payload["expected_competency_revision"] = revision + 1

    resaved = api(
        "POST",
        save_path,
        200,
        owner_token,
        payload,
    )

    assert resaved["screening_revision"] == 3
    assert resaved["screening_competency_revision"] == revision + 1

    print("PASS 16: Resave against new competency revision")

    print("\nAll 16 screening integration checks passed.")


finally:
    cleanup_failed = False

    for user_id in reversed(created_users):
        try:
            response = http.delete(
                SUPABASE + f"/auth/v1/admin/users/{user_id}",
                headers=admin_headers,
            )

            if response.status_code not in (200, 204):
                cleanup_failed = True

        except Exception:
            cleanup_failed = True

    close = getattr(http, "close", None)

    if callable(close):
        close()

    if cleanup_failed:
        raise RuntimeError(
            "Test account cleanup failed. Inspect local Supabase."
        )

    print("Test accounts cleaned up successfully.")