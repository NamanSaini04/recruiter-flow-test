"""Offline request-envelope tests for recruiter JD uploads.

Proposed policy: exactly one file part, file <= 5 MiB, whole multipart
request <= 6 MiB, valid Content-Length (as for candidate submissions).
Reject unauthorized requests before reading multipart bodies. Recheck
actual streamed bytes and length before parsing. Use only synthetic data
and in-process ASGI calls; all identity and document extraction calls
are mocked. No real accounts, documents, database, network or AI.
"""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest
from fastapi import HTTPException


CLIENT = UUID("0a9c9000-0000-4000-8000-000000000011")
OWNER = "0a9c9000-0000-4000-8000-000000000001"
TOKEN = "synthetic-jd-upload-token"
PATH = f"/clients/{CLIENT}/jd-text"
BOUNDARY = "synthetic-upload-boundary"
MEDIA = "multipart/form-data; boundary=" + BOUNDARY
FILE_MAX = 5 * 1024 * 1024
BODY_MAX = 6 * 1024 * 1024
PDF = b"%PDF-1.4\nsynthetic fixture\n%%EOF\n"
DOCX = b"PK\x03\x04synthetic fixture"
JD_TEXT = "Extracted synthetic job description."
AUTO_LENGTH = object()


def file_part(data=PDF, filename="jd.pdf", field="file"):
    return (
        f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{field}"; '
        f'filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'
    ).encode() + data + b"\r\n"


def field_part(name, value):
    return (
        f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
        f'{value}\r\n'
    ).encode()


END = f"--{BOUNDARY}--\r\n".encode()


def multipart(*parts):
    return b"".join(parts) + END


@pytest.fixture
def jd_api(cloud_app, monkeypatch):
    def identity_provider(method, path, token=None, **kwargs):
        assert (method, path, token) == ("GET", "/auth/v1/user", TOKEN)
        return {"id": OWNER}

    upstream = Mock(side_effect=identity_provider)
    access = Mock()
    # Preserve the existing 5 MiB parser contract while avoiding real PDF/DOCX parsing.
    def synthetic_extract(filename, data):
        if len(data) > FILE_MAX:
            raise cloud_app.JDParseError("File must not exceed 5 MB.", status_code=413)
        return JD_TEXT

    extract = Mock(side_effect=synthetic_extract)
    monkeypatch.setattr(cloud_app, "cloud", upstream)
    monkeypatch.setattr(cloud_app, "client_access", access)
    monkeypatch.setattr(cloud_app, "extract_jd", extract)
    return SimpleNamespace(app=cloud_app.app, upstream=upstream,
                           access=access, extract=extract)


def call_jd(api, chunks=None, *, length=AUTO_LENGTH, auth=True, media=MEDIA):
    """Direct ASGI driver: observe exactly how much request data is read.

    Deliberately inconsistent request lengths are synthetic ASGI inputs.
    They do not require bypassing HTTP framing or a live reverse proxy.
    """
    if chunks is None:
        chunks = [multipart(file_part())]
    if length is AUTO_LENGTH:
        length = str(sum(map(len, chunks)))

    headers = [(b"host", b"testserver"), (b"content-type", media.encode())]
    if length is not None:
        headers.append((b"content-length", str(length).encode("ascii")))
    if auth:
        headers.append((b"authorization", ("Bearer " + TOKEN).encode()))

    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": PATH, "raw_path": PATH.encode(), "root_path": "",
        "query_string": b"", "headers": headers,
        "client": ("192.0.2.10", 12345), "server": ("testserver", 80),
    }
    supplied = 0
    messages = []

    async def receive():
        nonlocal supplied
        if supplied >= len(chunks):
            return {"type": "http.disconnect"}
        chunk = chunks[supplied]
        supplied += 1
        return {"type": "http.request", "body": chunk,
                "more_body": supplied < len(chunks)}

    async def send(message):
        messages.append(message)

    asyncio.run(api.app(scope, receive, send))
    start = next(m for m in messages if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in messages
                    if m["type"] == "http.response.body")
    return SimpleNamespace(status=start["status"], body=body, chunks_read=supplied)


def test_valid_pdf_jd_preserved(jd_api):
    response = call_jd(jd_api)
    assert response.status == 200
    assert json.loads(response.body) == {"text": JD_TEXT}
    jd_api.extract.assert_called_once_with("jd.pdf", PDF)


def test_valid_docx_jd_preserved(jd_api):
    response = call_jd(jd_api, [multipart(file_part(DOCX, "jd.docx"))])
    assert response.status == 200
    assert json.loads(response.body) == {"text": JD_TEXT}
    jd_api.extract.assert_called_once_with("jd.docx", DOCX)


def test_missing_file_rejected(jd_api):
    response = call_jd(jd_api, [END])
    assert response.status == 422
    jd_api.extract.assert_not_called()


def test_file_size_limit_still_rejects_over_five_mib(jd_api):
    # Multipart envelope remains within the proposed 6 MiB request limit.
    data = b"x" * (FILE_MAX + 1)
    body = multipart(file_part(data))
    assert len(body) < BODY_MAX
    response = call_jd(jd_api, [body])
    assert response.status == 413


def test_unauthenticated_upload_rejected_before_reading_body(jd_api):
    response = call_jd(jd_api, auth=False)
    assert response.status == 401
    assert response.chunks_read == 0
    jd_api.upstream.assert_not_called()
    jd_api.access.assert_not_called()
    jd_api.extract.assert_not_called()


def test_foreign_client_rejected_before_reading_body(jd_api):
    jd_api.access.side_effect = HTTPException(404, "Client unavailable.")
    response = call_jd(jd_api)
    assert response.status == 404
    assert response.chunks_read == 0
    jd_api.access.assert_called_once()
    jd_api.extract.assert_not_called()


@pytest.mark.parametrize("bad_length", [None, "not-a-number"])
def test_missing_or_invalid_length_rejected_before_body(jd_api, bad_length):
    response = call_jd(jd_api, length=bad_length)
    assert response.status == 411
    assert response.chunks_read == 0
    jd_api.extract.assert_not_called()


def test_declared_oversized_request_rejected_before_body(jd_api):
    response = call_jd(jd_api, length=BODY_MAX + 1)
    assert response.status == 413
    assert response.chunks_read == 0
    jd_api.extract.assert_not_called()


def test_actual_body_limit_stops_stream_even_if_underdeclared(jd_api):
    body = multipart(file_part(b"x" * (BODY_MAX + 1)))
    chunks = [body[:1], body[1:BODY_MAX + 1], body[BODY_MAX + 1:]]
    response = call_jd(jd_api, chunks, length=100)
    assert response.status == 413
    assert response.chunks_read == 2, "Must stop at the first oversized chunk"
    jd_api.extract.assert_not_called()


@pytest.mark.parametrize("offset", [-1, 1])
def test_mismatched_content_length_rejected(jd_api, offset):
    body = multipart(file_part())
    response = call_jd(jd_api, [body], length=len(body) + offset)
    assert response.status == 400
    jd_api.extract.assert_not_called()


def test_duplicate_file_parts_rejected(jd_api):
    response = call_jd(jd_api, [multipart(file_part(), file_part())])
    assert response.status in (400, 422)
    jd_api.extract.assert_not_called()


def test_unexpected_text_field_rejected(jd_api):
    body = multipart(file_part(), field_part("unused", "synthetic value"))
    response = call_jd(jd_api, [body])
    assert response.status in (400, 422)
    jd_api.extract.assert_not_called()


def test_non_multipart_request_rejected_before_body(jd_api):
    response = call_jd(jd_api, [b"{}"], media="application/json")
    assert response.status == 415
    assert response.chunks_read == 0
    jd_api.extract.assert_not_called()
