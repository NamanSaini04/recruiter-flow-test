import logging

import pytest


MARKER = "SYNTHETIC_EXCEPTION_SECRET"
LOGGER = "uvicorn.error"


def assert_safe_error_log(caplog):
    records = [
        record
        for record in caplog.records
        if record.name == LOGGER
    ]

    assert len(records) == 1

    record = records[0]

    assert record.levelno == logging.ERROR
    assert "server_error" in record.getMessage()
    assert MARKER not in record.getMessage()
    assert MARKER not in caplog.text
    assert record.exc_info is None
    assert not record.exc_text


@pytest.mark.parametrize(
    "message",
    [
        "Exception in ASGI application",
        "Exception in 'lifespan' protocol",
    ],
)
def test_exception_traceback_is_sanitized(
    cloud_app, caplog, message
):
    logger = logging.getLogger(LOGGER)

    with caplog.at_level(logging.ERROR, logger=LOGGER):
        try:
            try:
                raise ValueError(MARKER)
            except ValueError as exc:
                raise RuntimeError(
                    f"Sensitive context: {MARKER}"
                ) from exc

        except RuntimeError:
            logger.error(message, exc_info=True)

    assert_safe_error_log(caplog)


def test_raw_error_message_is_sanitized(
    cloud_app, caplog
):
    logger = logging.getLogger(LOGGER)

    with caplog.at_level(logging.ERROR, logger=LOGGER):
        logger.error("Server failure: %s", MARKER)

    assert_safe_error_log(caplog)


def test_normal_server_information_is_preserved(
    cloud_app, caplog
):
    logger = logging.getLogger(LOGGER)

    with caplog.at_level(logging.INFO, logger=LOGGER):
        logger.info("Application startup complete.")

    assert "Application startup complete." in caplog.text