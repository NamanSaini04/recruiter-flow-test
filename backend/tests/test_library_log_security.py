import logging

import httpx
import pytest


MARKER = "SYNTHETIC_LIBRARY_SECRET"
SAFE_LOGGER = "uvicorn.recruiter_library"


def test_httpx_request_url_is_not_logged(
    cloud_app, caplog
):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200)
    )

    with caplog.at_level(logging.DEBUG):
        with httpx.Client(transport=transport) as client:
            response = client.get(
                "https://audit.example.test/check",
                params={"value": MARKER},
            )

    assert response.status_code == 200
    assert MARKER not in caplog.text


@pytest.mark.parametrize(
    "logger_name,library,level",
    [
        ("httpx", "httpx", logging.WARNING),
        ("httpcore.connection", "httpcore", logging.WARNING),
        ("openai._base_client", "openai", logging.ERROR),
        ("pypdf._reader", "pypdf", logging.WARNING),
        (
            "python_multipart.multipart",
            "python_multipart",
            logging.ERROR,
        ),
    ],
)
def test_library_diagnostics_are_sanitized(
    cloud_app, caplog, logger_name, library, level
):
    logger = logging.getLogger(logger_name)

    with caplog.at_level(logging.DEBUG):
        logger.debug("Private debug: %s", MARKER)
        logger.info("Private info: %s", MARKER)

        try:
            raise ValueError(MARKER)
        except ValueError:
            logger.log(
                level,
                "Private diagnostic: %s",
                MARKER,
                exc_info=True,
            )

    assert MARKER not in caplog.text

    records = [
        record
        for record in caplog.records
        if record.name == SAFE_LOGGER
    ]

    assert len(records) == 1
    assert records[0].levelno == level
    assert f"library={library}" in records[0].getMessage()
    assert records[0].exc_info is None


def test_application_warnings_are_preserved(
    cloud_app, caplog
):
    logger = logging.getLogger("candidate_applications")

    with caplog.at_level(logging.WARNING):
        logger.warning("Synthetic CV cleanup required.")

    assert "Synthetic CV cleanup required." in caplog.text