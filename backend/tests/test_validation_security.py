import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, field_validator


MARKER = "SYNTHETIC_PRIVATE_DATA_MARKER"


def assert_safe_validation(response):
    assert response.status_code == 422
    assert MARKER not in response.text
    assert response.headers["cache-control"] == "no-store"

    details = response.json()["detail"]
    assert isinstance(details, list)
    assert details

    for error in details:
        assert set(error) == {"type", "loc", "msg"}
        assert isinstance(error["loc"], list)
        assert isinstance(error["msg"], str)


@pytest.mark.parametrize("path", ["/session", "/signup"])
def test_invalid_password_is_not_echoed(cloud_app, path):
    with TestClient(cloud_app.app) as client:
        response = client.post(
            path,
            json={
                "email": "audit@example.com",
                "password": {"value": MARKER},
            },
        )

    assert_safe_validation(response)


@pytest.mark.parametrize("path", ["/session", "/signup"])
def test_missing_email_does_not_echo_password(cloud_app, path):
    with TestClient(cloud_app.app) as client:
        response = client.post(
            path,
            json={"password": MARKER},
        )

    assert_safe_validation(response)


def test_invalid_application_token_is_not_echoed(cloud_app):
    with TestClient(cloud_app.app) as client:
        response = client.get(
            f"/public/requisitions/{MARKER}"
        )

    assert_safe_validation(response)


class ValidationProbe(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str

    @field_validator("value")
    @classmethod
    def validate_value(cls, value):
        if value == MARKER:
            raise ValueError(f"Rejected value: {value}")

        return value


@pytest.mark.parametrize(
    "payload",
    [
        {"value": MARKER},
        {"value": "valid", MARKER: "unexpected"},
    ],
)
def test_custom_validation_does_not_leak_data(
    cloud_app, payload
):
    @cloud_app.app.post("/__validation_probe")
    def validation_probe(data: ValidationProbe):
        return {"status": "ok"}

    with TestClient(cloud_app.app) as client:
        response = client.post(
            "/__validation_probe",
            json=payload,
        )

    assert_safe_validation(response)


def test_health_remains_available(cloud_app):
    with TestClient(cloud_app.app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}