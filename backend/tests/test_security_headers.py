import pytest
from fastapi.testclient import TestClient


def assert_security_headers(response):
    headers = response.headers

    assert "no-store" in headers.get("cache-control", "")
    assert headers.get("x-content-type-options") == "nosniff"
    assert headers.get("x-frame-options") == "DENY"
    assert headers.get("referrer-policy") == "no-referrer"


@pytest.mark.parametrize(
    "method,path,status,body",
    [
        ("GET", "/health", 200, None),
        ("GET", "/clients", 401, None),
        ("GET", "/docs", 200, None),
        ("GET", "/openapi.json", 200, None),
        ("GET", "/nonexistent", 404, None),
        ("POST", "/session", 422, {}),
    ],
)
def test_api_security_headers(
    cloud_app, method, path, status, body
):
    with TestClient(cloud_app.app) as client:
        kwargs = {"json": body} if body is not None else {}
        response = client.request(method, path, **kwargs)

    assert response.status_code == status
    assert_security_headers(response)


def test_login_response_not_cached(cloud_app, monkeypatch):
    monkeypatch.setattr(
        cloud_app,
        "cloud",
        lambda *args, **kwargs: {
            "access_token": "synthetic-test-token"
        },
    )

    with TestClient(cloud_app.app) as client:
        response = client.post("/session", json={
            "email": "audit@example.com",
            "password": "SyntheticTestPassword2026"
        })

    assert response.status_code == 200
    assert_security_headers(response)


def test_authenticated_response_not_cached(
    cloud_app, monkeypatch
):
    def fake_cloud(method, path, *args, **kwargs):
        if path == "/auth/v1/user":
            return {
                "id": "0a9c9000-0000-4000-8000-000000000001"
            }

        if path == "/rest/v1/talent_clients":
            return []

        raise AssertionError("Unexpected upstream request")

    monkeypatch.setattr(cloud_app, "cloud", fake_cloud)

    with TestClient(cloud_app.app) as client:
        response = client.get("/clients", headers={
            "Authorization": "Bearer synthetic-test-token"
        })

    assert response.status_code == 200
    assert_security_headers(response)


def test_internal_error_security_headers(
    cloud_app, monkeypatch
):
    def fail(*args, **kwargs):
        raise RuntimeError("synthetic-internal-error-marker")

    monkeypatch.setattr(cloud_app, "cloud", fail)

    with TestClient(
        cloud_app.app,
        raise_server_exceptions=False
    ) as client:
        response = client.post("/session", json={
            "email": "audit@example.com",
            "password": "SyntheticTestPassword2026"
        })

    assert response.status_code == 500
    assert "synthetic-internal-error-marker" not in response.text
    assert_security_headers(response)


@pytest.mark.parametrize("allowed", [True, False])
def test_cors_origin_restriction(cloud_app, allowed):
    origin = (
        cloud_app.ORIGIN
        if allowed
        else "https://untrusted.example.test"
    )

    with TestClient(cloud_app.app) as client:
        response = client.get("/clients", headers={
            "Origin": origin
        })

    assert response.status_code == 401

    if allowed:
        assert response.headers.get(
            "access-control-allow-origin"
        ) == origin
    else:
        assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize(
    "path,status",
    [
        ("/health", 200),
        ("/", 200),
        ("/login", 200),
        ("/signup", 200),
        ("/invitation", 200),
        ("/invitation/app.js", 200),
        ("/workspace", 303),
        ("/clients", 401),
        ("/tester-access", 401),
    ],
)
def test_staging_security_headers(staging_app, path, status):
    response = staging_app.client.get(path)
    assert response.status_code == status
    assert_security_headers(response)


@pytest.mark.parametrize("allowed", [True, False])
def test_staging_logout_security_headers(staging_app, allowed):
    origin = (
        staging_app.staging.ORIGIN
        if allowed
        else "https://untrusted.example.test"
    )

    response = staging_app.client.post(
        "/invitation/logout",
        headers={"Origin": origin},
    )

    assert response.status_code == (200 if allowed else 403)
    assert_security_headers(response)