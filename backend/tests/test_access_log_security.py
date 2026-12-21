import logging

import pytest
from fastapi.testclient import TestClient


LOGGER = "uvicorn.recruiter_access"
PATH_MARKER = "SYNTHETIC_PATH_MARKER"
QUERY_MARKER = "SYNTHETIC_QUERY_MARKER"


def assert_safe_log(caplog, method, route, status):
    records = [
        record
        for record in caplog.records
        if record.name == LOGGER
    ]

    assert len(records) == 1

    message = records[0].getMessage()

    assert method in message
    assert route in message
    assert str(status) in message
    assert PATH_MARKER not in message
    assert QUERY_MARKER not in message


@pytest.mark.parametrize(
    "path,route,status",
    [
        ("/health", "/health", 200),
        (
            f"/public/requisitions/{PATH_MARKER}",
            "/public/requisitions/{token}",
            422,
        ),
        (
            f"/nonexistent/{PATH_MARKER}",
            "<unmatched>",
            404,
        ),
    ],
)
def test_backend_access_log_is_safe(
    cloud_app, caplog, path, route, status
):
    with caplog.at_level(logging.INFO, logger=LOGGER):
        with TestClient(cloud_app.app) as client:
            response = client.get(
                path,
                params={"audit": QUERY_MARKER},
            )

    assert response.status_code == status
    assert_safe_log(caplog, "GET", route, status)


@pytest.mark.parametrize(
    "path,status",
    [
        ("/login", 200),
        ("/workspace", 303),
        ("/clients", 401),
    ],
)
def test_staging_access_log_is_safe(
    staging_app, caplog, path, status
):
    with caplog.at_level(logging.INFO, logger=LOGGER):
        response = staging_app.client.get(
            path,
            params={"audit": QUERY_MARKER},
        )

    assert response.status_code == status
    assert_safe_log(caplog, "GET", path, status)