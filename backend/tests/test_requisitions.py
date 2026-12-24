"""API plus temporary SQLite integration, not PostgreSQL/RLS verification."""
import time
from uuid import uuid4

import jwt
import pytest
from conftest import PASSWORD


def create_client(client, headers, name="Juniper Test Studio"):
    response = client.post("/clients", headers=headers, json={"name": name})
    assert response.status_code == 201
    return response.json()


@pytest.mark.parametrize(("email", "password"), [
    ("wrong@example.test", PASSWORD),
    ("demo@example.test", "wrong"),
])
def test_wrong_login(client, email, password):
    r = client.post("/session", json={"email": email, "password": password})
    assert r.status_code == 401
    assert "access_token" not in r.json()


def test_missing_token(client):
    assert client.get("/clients").status_code == 401


def test_invalid_token(client):
    assert client.get("/clients", headers={"Authorization": "Bearer invalid"}).status_code == 401


def test_expired_token(client, local_app):
    token = jwt.encode({"sub": local_app.DEMO_ID, "aud": "local-demo", "exp": int(time.time()) - 1},
                       local_app.SECRET, algorithm="HS256")
    assert client.get("/clients", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_empty_list(client, auth_headers):
    r = client.get("/clients", headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == []


def test_client_job_persist_after_relogin(client, local_app, auth_headers):
    parent = create_client(client, auth_headers)
    assert parent["owner_id"] == local_app.DEMO_ID
    path = f"/clients/{parent['id']}/jobs"
    assert client.get(path, headers=auth_headers).json() == []
    job = client.post(path, headers=auth_headers,
                      json={"title": "Events Coordinator", "location": "Dubai"})
    assert job.status_code == 201
    record = job.json()

    assert record["job_description"] is None
    assert record["hiring_manager_notes"] is None
    assert record["department"] is None
    assert record["hiring_manager_name"] is None
    assert record["hiring_manager_email"] is None
    assert record["seniority_tier"] is None
    assert record["salary_min"] is None
    assert record["salary_max"] is None
    assert record["salary_currency"] is None
    assert record["salary_period"] is None

    assert record["status"] == "Draft"
    assert record["client_id"] == parent["id"]
    assert record["owner_id"] == local_app.DEMO_ID
    # A fresh sign-in and fresh DB connections retrieve the saved rows.
    fresh = client.post("/session", json={"email": "demo@example.test", "password": PASSWORD})
    assert fresh.status_code == 200
    headers = {"Authorization": "Bearer " + fresh.json()["access_token"]}
    assert client.get("/clients", headers=headers).json() == [{"id": parent["id"], "name": parent["name"]}]
    assert client.get(path, headers=headers).json() == [
        {key: record[key] for key in (
    "id",
    "client_id",
    "owner_id",
    "title",
    "location",
    "status",
    "job_description",
    "jd_requirements",
    "competency_framework",
    "competency_approved_at",
    "competency_approved_by",
    "competency_revision",
    "screening_questionnaire",
    "screening_competency_revision",
    "screening_revision",
    "screening_approved_at",
    "screening_approved_by",
    "hiring_manager_notes",
    "department",
    "hiring_manager_name",
    "hiring_manager_email",
    "seniority_tier",
    "salary_min",
    "salary_max",
    "salary_currency",
    "salary_period",
    "employment_type",
    "notice_period_days",
    "target_start_date",
    "number_of_openings"

)}
    ]


def test_duplicate_client_is_409(client, auth_headers):
    create_client(client, auth_headers, "Emirates Test")
    r = client.post("/clients", headers=auth_headers, json={"name": "  EMIRATES TEST  "})
    assert r.status_code == 409
    assert len(client.get("/clients", headers=auth_headers).json()) == 1


def test_job_is_scoped_to_selected_client(client, auth_headers):
    a = create_client(client, auth_headers, "Client A")
    b = create_client(client, auth_headers, "Client B")
    for parent, title in [(a, "Analyst"), (b, "Engineer")]:
        r = client.post(f"/clients/{parent['id']}/jobs", headers=auth_headers,
                        json={"title": title, "location": "Dubai"})
        assert r.status_code == 201
    assert [j["title"] for j in client.get(f"/clients/{a['id']}/jobs", headers=auth_headers).json()] == ["Analyst"]
    assert [j["title"] for j in client.get(f"/clients/{b['id']}/jobs", headers=auth_headers).json()] == ["Engineer"]


def test_job_list_order_and_default_status(client, auth_headers):
    a = create_client(client, auth_headers)
    path = f"/clients/{a['id']}/jobs"
    for title in ("Zeta", "Alpha"):
        r = client.post(path, headers=auth_headers, json={"title": title, "location": "Dubai", "status": "Active"})
        assert r.status_code == 201
        assert r.json()["status"] == "Draft"
    assert [j["title"] for j in client.get(path, headers=auth_headers).json()] == ["Alpha", "Zeta"]


def test_owner_isolation(client, local_app, auth_headers):
    # Synthetic second identity: verifies backend scoping, not real Supabase Auth/RLS.
    other_owner = str(uuid4())
    token = jwt.encode({"sub": other_owner, "aud": "local-demo", "exp": int(time.time()) + 600},
                       local_app.SECRET, algorithm="HS256")
    other = {"Authorization": "Bearer " + token}
    a = create_client(client, auth_headers, "Shared Name")
    b = create_client(client, other, "Shared Name")
    assert b["owner_id"] == other_owner
    assert a["id"] != b["id"]
    assert [c["id"] for c in client.get("/clients", headers=auth_headers).json()] == [a["id"]]
    assert [c["id"] for c in client.get("/clients", headers=other).json()] == [b["id"]]
    path = f"/clients/{a['id']}/jobs"
    assert client.get(path, headers=other).status_code == 404
    assert client.post(path, headers=other, json={"title": "Engineer", "location": "Dubai"}).status_code == 404
    assert client.get(path, headers=auth_headers).json() == []
    created = client.post(path, headers=auth_headers, json={"title": "Engineer", "location": "Dubai", "owner_id": other_owner})
    assert created.status_code == 201
    assert created.json()["owner_id"] == local_app.DEMO_ID
    assert client.get(path, headers=auth_headers).json()[0]["owner_id"] == local_app.DEMO_ID
    assert client.get(path, headers=other).status_code == 404


def test_unknown_client(client, auth_headers):
    assert client.get(f"/clients/{uuid4()}/jobs", headers=auth_headers).status_code == 404


def test_local_signup_is_unavailable(client):
    r = client.post("/signup", json={"email": "person@example.test", "password": "test-password15"})
    assert r.status_code == 503


def test_requistion_details_persist_after_relogin(client, local_app, auth_headers):
    parent = create_client(client, auth_headers)
    assert parent["owner_id"] == local_app.DEMO_ID
    path = f"/clients/{parent['id']}/jobs"
    assert client.get(path, headers=auth_headers).json() == []
    job = client.post(path, headers=auth_headers,
                      json={
                          "title": "Events Coordinator",
                          "location": "Dubai",
                          "job_description": "Coordinate corporate events.\nManage vendors.",
                          "hiring_manager_notes": "Minimum three years of experience."
                      }
                      )
    assert job.status_code == 201
    record = job.json()

    assert record["job_description"] == (
        "Coordinate corporate events.\nManage vendors."
    )

    assert record["hiring_manager_notes"] == (
        "Minimum three years of experience."
    )

    assert record["status"] == "Draft"
    assert record["client_id"] == parent["id"]
    assert record["owner_id"] == local_app.DEMO_ID
    # A fresh sign-in and fresh DB connections retrieve the saved rows.
    fresh = client.post("/session", json={"email": "demo@example.test", "password": PASSWORD})
    assert fresh.status_code == 200
    headers = {"Authorization": "Bearer " + fresh.json()["access_token"]}
    assert client.get("/clients", headers=headers).json() == [{"id": parent["id"], "name": parent["name"]}]
    assert client.get(path, headers=headers).json() == [
        {key: record[key] for key in (
            "id",
            "client_id",
            "owner_id",
            "title",
            "location",
            "status",
            "job_description",
            "jd_requirements",
            "competency_framework",
            "competency_approved_at",
            "competency_approved_by",
            "competency_revision",
            "screening_questionnaire",
            "screening_competency_revision",
            "screening_revision",
            "screening_approved_at",
            "screening_approved_by",
            "hiring_manager_notes",
            "department",
            "hiring_manager_name",
            "hiring_manager_email",
            "seniority_tier",
            "salary_min",
            "salary_max",
            "salary_currency",
            "salary_period",
            "employment_type",
            "notice_period_days",
            "target_start_date",
            "number_of_openings"
        )}
    ]

@pytest.mark.parametrize(
    "values, expected",
    [
        (
            (" Engineering ", " Alex Smith ", "alex@example.com"),
            ("Engineering", "Alex Smith", "alex@example.com"),
        ),
        (
            ("", "   ", ""),
            (None, None, None),
        ),
        (
            (None, None, None),
            (None, None, None),
        ),
    ],
)
def test_requisition_contacts(client, auth_headers, values, expected):
    parent = create_client(client, auth_headers)
    path = f"/clients/{parent['id']}/jobs"

    fields = (
        "department",
        "hiring_manager_name",
        "hiring_manager_email",
    )

    payload = {
        "title": "AI Engineer",
        "location": "Dubai",
        **dict(zip(fields, values)),
    }

    response = client.post(
        path, headers=auth_headers, json=payload
    )

    assert response.status_code == 201

    record = response.json()

    for field, value in zip(fields, expected):
        assert record[field] == value

    response = client.get(path, headers=auth_headers)

    assert response.status_code == 200

    jobs = response.json()

    assert len(jobs) == 1

    for field, value in zip(fields, expected):
        assert jobs[0][field] == value


@pytest.mark.parametrize(
    "values, expected",
    [
        (
            ("Mid-Senior", "10000", "20000", "AED", "monthly"),
            ("Mid-Senior", 10000, 20000, "AED", "monthly"),
        ),
        (
            ("Executive", 50000, 50000, "AED", "monthly"),
            ("Executive", 50000, 50000, "AED", "monthly"),
        ),
        (
            ("Entry", 0, 5000, "AED", "monthly"),
            ("Entry", 0, 5000, "AED", "monthly"),
        ),
        (
            ("Entry", 5000, None, "AED", "monthly"),
            ("Entry", 5000, None, "AED", "monthly"),
        ),
        (
            ("Entry", None, 10000, "AED", "monthly"),
            ("Entry", None, 10000, "AED", "monthly"),
        ),
        (
            ("", "", "", "", ""),
            (None, None, None, None, None),
        ),
        (
            (None, None, None, None, None),
            (None, None, None, None, None),
        ),
    ],
)
def test_requisition_salary(client, auth_headers, values, expected):
    parent = create_client(client, auth_headers)
    path = f"/clients/{parent['id']}/jobs"

    fields = (
        "seniority_tier",
        "salary_min",
        "salary_max",
        "salary_currency",
        "salary_period",
    )

    payload = {
        "title": "AI Engineer",
        "location": "Dubai",
        **dict(zip(fields, values)),
    }

    response = client.post(
        path, headers=auth_headers, json=payload
    )

    assert response.status_code == 201
    record = response.json()

    for field, value in zip(fields, expected):
        assert record[field] == value

    response = client.get(path, headers=auth_headers)

    assert response.status_code == 200

    jobs = response.json()
    assert len(jobs) == 1
    assert jobs[0]["id"] == record["id"]

    for field, value in zip(fields, expected):
        assert jobs[0][field] == value


@pytest.mark.parametrize("values, expected", [
    (
        ("Full-time", 30, "2027-01-15", 3),
        ("Full-time", 30, "2027-01-15", 3),
    ),
    (
        ("Contract", "60", "2027-02-01", "2"),
        ("Contract", 60, "2027-02-01", 2),
    ),
    (
        ("Part-time", 0, "2027-03-01", 1),
        ("Part-time", 0, "2027-03-01", 1),
    ),
    (
        ("", "", "", ""),
        (None, None, None, None),
    ),
    (
        (None, None, None, None),
        (None, None, None, None),
    ),
    (
        ("Internship", None, None, 5),
        ("Internship", None, None, 5),
    ),
])
def test_requisition_employment(client, auth_headers, values, expected):
    parent = create_client(client, auth_headers)
    path = f"/clients/{parent['id']}/jobs"

    fields = (
        "employment_type",
        "notice_period_days",
        "target_start_date",
        "number_of_openings",
    )

    payload = {
        "title": "AI Engineer",
        "location": "Dubai",
        **dict(zip(fields, values)),
    }

    response = client.post(
        path, headers=auth_headers, json=payload
    )

    assert response.status_code == 201

    record = response.json()

    for field, value in zip(fields, expected):
        assert record[field] == value

    response = client.get(path, headers=auth_headers)

    assert response.status_code == 200

    saved = response.json()[0]

    assert saved["id"] == record["id"]

    for field, value in zip(fields, expected):
        assert saved[field] == value

@pytest.fixture
def draft_for_edit(client, auth_headers):
    parent = create_client(client, auth_headers)
    path = f"/clients/{parent['id']}/jobs"

    response = client.post(
        path,
        headers=auth_headers,
        json={
            "title": "AI Engineer",
            "location": "Dubai",
            "department": "Engineering",
            "salary_min": 10000,
            "salary_max": 20000,
            "salary_currency": "AED",
            "salary_period": "monthly",
        },
    )

    assert response.status_code == 201

    job = response.json()
    return path, job

def test_edit_requisition(client, auth_headers, draft_for_edit):
    path, job = draft_for_edit

    response = client.patch(
        f"{path}/{job['id']}",
        headers=auth_headers,
        json={
            "title": "Senior AI Engineer",
            "salary_max": 25000,
        },
    )

    assert response.status_code == 200

    updated = response.json()

    assert updated["title"] == "Senior AI Engineer"
    assert updated["salary_max"] == 25000
    assert updated["salary_min"] == 10000
    assert updated["department"] == "Engineering"
    assert updated["status"] == "Draft"

    saved = client.get(path, headers=auth_headers).json()[0]

    assert saved["title"] == "Senior AI Engineer"
    assert saved["salary_max"] == 25000

def test_edit_requisition_optional_fields(
    client, auth_headers, draft_for_edit
):
    path, job = draft_for_edit

    response = client.patch(
        f"{path}/{job['id']}",
        headers=auth_headers,
        json={
            "department": None,
            "salary_min": 0,
        },
    )

    assert response.status_code == 200
    assert response.json()["department"] is None
    assert response.json()["salary_min"] == 0

def test_edit_requisition_invalid_salary(
    client, auth_headers, draft_for_edit
):
    path, job = draft_for_edit

    response = client.patch(
        f"{path}/{job['id']}",
        headers=auth_headers,
        json={"salary_min": 30000},
    )

    assert response.status_code == 422

    saved = client.get(path, headers=auth_headers).json()[0]

    assert saved["salary_min"] == 10000
    assert saved["salary_max"] == 20000

@pytest.mark.parametrize("payload", [
    {"id": "changed"},
    {"owner_id": "changed"},
    {"client_id": "changed"},
    {"status": "Active"},
    {"unknown_field": "value"},
    {},
])
def test_edit_requisition_protected_fields(
    client, auth_headers, draft_for_edit, payload
):
    path, job = draft_for_edit

    response = client.patch(
        f"{path}/{job['id']}",
        headers=auth_headers,
        json=payload,
    )

    assert response.status_code == 422

def test_edit_requisition_wrong_client(
    client, auth_headers, draft_for_edit
):
    path, job = draft_for_edit

    other = create_client(
        client, auth_headers, "Another Company"
    )

    response = client.patch(
        f"/clients/{other['id']}/jobs/{job['id']}",
        headers=auth_headers,
        json={"title": "Changed"},
    )

    assert response.status_code == 404


def test_edit_requisition_other_owner(
    client, local_app, draft_for_edit
):
    path, job = draft_for_edit

    token = jwt.encode(
        {
            "sub": str(uuid4()),
            "aud": "local-demo",
            "exp": int(time.time()) + 3600,
        },
        local_app.SECRET,
        algorithm="HS256",
    )

    response = client.patch(
        f"{path}/{job['id']}",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "Changed"},
    )

    assert response.status_code == 404

def test_edit_requisition_missing_token(client, draft_for_edit):
    path, job = draft_for_edit

    response = client.patch(
        f"{path}/{job['id']}",
        json={"title": "Changed"},
    )

    assert response.status_code == 401


def test_edit_requisition_invalid_uuid(
    client, auth_headers, draft_for_edit
):
    path, job = draft_for_edit

    response = client.patch(
        f"{path}/not-a-uuid",
        headers=auth_headers,
        json={"title": "Changed"},
    )

    assert response.status_code == 422

def test_signup_rejects_14_character_password(client):
    r = client.post(
        "/signup",
        json={
            "email": "person@example.test",
            "password": "x" * 14,
        },
    )
    assert r.status_code == 422
