"""Extra boundary and compatibility checks for JD multipart admission."""
from test_jd_upload_request_security import (
    jd_api, call_jd, multipart, file_part, FILE_MAX, BODY_MAX, JD_TEXT, MEDIA,
)


def test_exact_five_mib_file_still_admitted(jd_api):
    data = b"x" * FILE_MAX
    envelope = multipart(file_part(data))
    assert len(envelope) < BODY_MAX
    response = call_jd(jd_api, [envelope])
    assert response.status == 200
    jd_api.extract.assert_called_once_with("jd.pdf", data)


def test_empty_post_preserves_missing_file_status(jd_api):
    response = call_jd(jd_api, [b""], length=0, media="application/json")
    assert response.status == 422
    assert response.chunks_read == 0
    jd_api.extract.assert_not_called()


def test_very_long_decimal_length_is_controlled(jd_api):
    # Python's integer digit limit must not turn this header into a 500.
    response = call_jd(jd_api, length="9" * 5000)
    assert response.status == 413
    assert response.chunks_read == 0
    jd_api.extract.assert_not_called()


def test_malformed_multipart_boundary_is_controlled(jd_api):
    response = call_jd(
        jd_api, [multipart(file_part())],
        media="multipart/form-data; boundary=different-boundary",
    )
    assert response.status == 400
    jd_api.extract.assert_not_called()


def test_openapi_preserves_multipart_file_contract(jd_api):
    operation = jd_api.app.openapi()["paths"]["/clients/{client_id}/jd-text"]["post"]
    request_body = operation["requestBody"]
    assert request_body["required"] is True
    schema = request_body["content"]["multipart/form-data"]["schema"]
    assert schema["required"] == ["file"]
    assert schema["properties"]["file"] == {"type": "string", "format": "binary"}
