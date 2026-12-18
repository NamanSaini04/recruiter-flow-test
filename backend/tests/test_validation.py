import pytest
from pydantic import ValidationError


@pytest.mark.parametrize(("value", "expected"), [
    ("AI Engineer", "AI Engineer"),
    ("  Data Analyst  ", "Data Analyst"),
    ("x" * 160, "x" * 160),
])
def test_client_label_normalizes(local_app, value, expected):
    assert local_app.Client(name=value).name == expected


@pytest.mark.parametrize("value", ["", "   ", "x" * 161, None, 12])
def test_invalid_client_label(local_app, value):
    with pytest.raises(ValidationError):
        local_app.Client(name=value)


@pytest.mark.parametrize("payload", [
    {"title": "", "location": "Dubai"},
    {"title": "Engineer", "location": " "},
    {"title": "Engineer"},
    {"title": "x" * 161, "location": "Dubai"},
    {"title": "Engineer","location": "Dubai","job_description": "x" * 10001,},
    {"title": "Engineer","location": "Dubai","hiring_manager_notes": "x" * 5001,},
{
        "title": "Engineer",
        "location": "Dubai",
        "hiring_manager_email": "invalid-email",
    },
    {
        "title": "Engineer",
        "location": "Dubai",
        "hiring_manager_email": "manager@",
    },
    {
        "title": "Engineer",
        "location": "Dubai",
        "department": "x" * 161,
    },
    {
        "title": "Engineer",
        "location": "Dubai",
        "hiring_manager_name": "x" * 161,
    },
            {"title": "Engineer", "location": "Dubai", "salary_min": 20000, "salary_max": 10000},
            {"title": "Engineer", "location": "Dubai", "salary_min": -1000},
            {"title": "Engineer", "location": "Dubai", "salary_max": -1000},
            {"title": "Engineer", "location": "Dubai", "salary_min": 2147483648},
            {"title": "Engineer", "location": "Dubai", "salary_max": 12500.50},
            {"title": "Engineer", "location": "Dubai", "seniority_tier": "Junior"},
            {"title": "Engineer", "location": "Dubai", "salary_currency": "AED1"},
            {"title": "Engineer", "location": "Dubai", "salary_period": "weekly"},
            ])

def test_invalid_job_rejected_at_api(client, auth_headers, payload):
    parent = client.post("/clients", headers=auth_headers, json={"name": "Test Client"}).json()
    path = f"/clients/{parent['id']}/jobs"
    assert client.post(path, headers=auth_headers, json=payload).status_code == 422
    assert client.get(path, headers=auth_headers).json() == []





def test_bad_uuid(client, auth_headers):
    assert client.get("/clients/not-a-uuid/jobs", headers=auth_headers).status_code == 422


@pytest.mark.parametrize("values", [
    {"employment_type": "Unknown"},
    {"notice_period_days": -1},
    {"notice_period_days": 2147483648},
    {"notice_period_days": 30.5},
    {"target_start_date": "2027-02-30"},
    {"number_of_openings": 0},
    {"number_of_openings": -1},
    {"number_of_openings": 2147483648},
    {"number_of_openings": 2.5},
])
def test_invalid_employment_details_rejected(
    client, auth_headers, values
):
    parent = client.post(
        "/clients",
        headers=auth_headers,
        json={"name": "Test Client"},
    ).json()

    path = f"/clients/{parent['id']}/jobs"

    payload = {
        "title": "Engineer",
        "location": "Dubai",
        **values,
    }

    response = client.post(
        path, headers=auth_headers, json=payload
    )

    assert response.status_code == 422
    assert client.get(
        path, headers=auth_headers
    ).json() == []
