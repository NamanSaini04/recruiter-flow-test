import time
from io import BytesIO
from uuid import uuid4

import jwt
import pytest
from docx import Document
from pypdf import PdfWriter


@pytest.fixture
def upload_path(client, auth_headers):
    response = client.post(
        "/clients",
        headers=auth_headers,
        json={"name": "JD Upload Test"},
    )
    assert response.status_code == 201
    return f"/clients/{response.json()['id']}/jd-text"


def make_docx(text):
    buffer = BytesIO()
    document = Document()
    document.add_paragraph(text)
    document.save(buffer)
    return buffer.getvalue()


def test_valid_docx(client, auth_headers, upload_path):
    response = client.post(
        upload_path,
        headers=auth_headers,
        files={"file": (
            "job.docx",
            make_docx("Python and FastAPI required."),
        )},
    )

    assert response.status_code == 200
    assert response.json() == {
        "text": "Python and FastAPI required."
    }

    jobs_path = upload_path.replace("/jd-text", "/jobs")
    assert client.get(
        jobs_path, headers=auth_headers
    ).json() == []


@pytest.mark.parametrize("filename,data,status", [
    ("job.txt", b"Python required", 415),
    ("job.pdf", b"invalid pdf", 422),
    ("job.docx", b"invalid word file", 422),
    ("job.docx", b"", 422),
    ("job.pdf", b"x" * (5 * 1024 * 1024 + 1), 413),
])
def test_invalid_upload(
    client, auth_headers, upload_path,
    filename, data, status
):
    response = client.post(
        upload_path,
        headers=auth_headers,
        files={"file": (filename, data)},
    )
    assert response.status_code == status


def test_blank_pdf(client, auth_headers, upload_path):
    buffer = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.write(buffer)

    response = client.post(
        upload_path,
        headers=auth_headers,
        files={"file": ("blank.pdf", buffer.getvalue())},
    )
    assert response.status_code == 422


def test_description_too_long(
    client, auth_headers, upload_path
):
    response = client.post(
        upload_path,
        headers=auth_headers,
        files={"file": ("job.docx", make_docx("x" * 10001))},
    )
    assert response.status_code == 422


def test_upload_requires_auth(client, upload_path):
    response = client.post(
        upload_path,
        files={"file": ("job.docx", make_docx("Python"))},
    )
    assert response.status_code == 401


def test_upload_wrong_owner(
    client, local_app, upload_path
):
    token = jwt.encode(
        {
            "sub": str(uuid4()),
            "aud": "local-demo",
            "exp": int(time.time()) + 600,
        },
        local_app.SECRET,
        algorithm="HS256",
    )

    response = client.post(
        upload_path,
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("job.docx", make_docx("Python"))},
    )
    assert response.status_code == 404


def test_upload_unknown_client(client, auth_headers):
    response = client.post(
        f"/clients/{uuid4()}/jd-text",
        headers=auth_headers,
        files={"file": ("job.docx", make_docx("Python"))},
    )
    assert response.status_code == 404


def test_missing_file(client, auth_headers, upload_path):
    response = client.post(
        upload_path,
        headers=auth_headers,
    )
    assert response.status_code == 422