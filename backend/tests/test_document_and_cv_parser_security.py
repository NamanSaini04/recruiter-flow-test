"""Offline JD document parser and candidate multipart edge-case tests.

No actual oversized decompressed document is constructed; PDF and archive
metadata sizes use mocks. One small, ordinary DOCX is produced in memory.
Candidate requests are synthetic in-process ASGI messages, never sent over
a network. Nothing touches Supabase Storage or real candidate records.
"""
import asyncio
import json
import sys
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from docx import Document
from fastapi import Request
from starlette.exceptions import HTTPException
from pypdf import get_configuration


PDF = b"%PDF-1.4\nsynthetic fixture\n%%EOF\n"
BOUNDARY = "synthetic-candidate-parser-boundary"
MEDIA = "multipart/form-data; boundary=" + BOUNDARY
DEFAULT_LENGTH = object()
PDF_LIMITS = (
    "maximum_declared_stream_length",
    "array_based_stream_maximum_output_length",
    "zlib_maximum_output_length",
    "lzw_maximum_output_length",
    "run_length_maximum_output_length",
    "brotli_maximum_output_length",
    "jbig2_maximum_output_length",
    "image_maximum_buffer_size",
)


@pytest.fixture
def jd(cloud_app):
    return sys.modules[cloud_app.extract_jd.__module__]


@pytest.fixture
def candidate(cloud_app):
    return sys.modules[cloud_app.parse_candidate_request.__module__]


class SyntheticSize:
    """Represents decoded byte size without allocating it."""
    def __init__(self, size):
        self.size = size

    def __len__(self):
        return self.size


def page(size, text):
    result = Mock()
    result.get_contents.return_value.get_data.return_value = SyntheticSize(size)
    result.extract_text.return_value = text
    return result


def fake_reader(jd, monkeypatch, pages):
    reader = Mock(return_value=SimpleNamespace(is_encrypted=False, pages=pages))
    monkeypatch.setattr(jd, "PdfReader", reader)
    return reader


def require_jd_rejection(jd, filename, data):
    with pytest.raises(jd.JDParseError) as error:
        jd.extract_jd(filename, data)
    assert error.value.status_code == 422


def test_normal_pdf_text_extraction_preserved(jd, monkeypatch):
    fake_reader(jd, monkeypatch, [page(100, "  Analyst  "), page(100, " Python ")])
    assert jd.extract_jd("role.pdf", PDF) == "Analyst\nPython"


def test_invalid_pdf_signature_rejected_before_reader(jd, monkeypatch):
    reader = fake_reader(jd, monkeypatch, [])
    require_jd_rejection(jd, "role.pdf", b"not a PDF")
    reader.assert_not_called()


def test_existing_pdf_page_limit_blocks_extraction(jd, monkeypatch):
    first = page(100, "Synthetic")
    fake_reader(jd, monkeypatch, [first] * (jd.MAX_PAGES + 1))
    require_jd_rejection(jd, "role.pdf", PDF)
    first.extract_text.assert_not_called()


def test_existing_pdf_per_page_decoded_limit(jd, monkeypatch):
    first = page(jd.MAX_DOCUMENT_SIZE + 1, "Synthetic")
    fake_reader(jd, monkeypatch, [first])
    require_jd_rejection(jd, "role.pdf", PDF)
    first.extract_text.assert_not_called()


def test_pdf_aggregate_decoded_content_budget(jd, monkeypatch):
    first = page(jd.MAX_DOCUMENT_SIZE // 2 + 1, "Analyst")
    second = page(jd.MAX_DOCUMENT_SIZE // 2 + 1, "Python")
    fake_reader(jd, monkeypatch, [first, second])
    require_jd_rejection(jd, "role.pdf", PDF)
    second.extract_text.assert_not_called()


def test_pdf_decoder_limits_are_scoped_before_reader(jd, monkeypatch):
    before = get_configuration()
    observed = []

    def reader(*args, **kwargs):
        observed.append(get_configuration())
        return SimpleNamespace(is_encrypted=False, pages=[page(100, "Analyst")])

    monkeypatch.setattr(jd, "PdfReader", reader)
    assert jd.extract_jd("role.pdf", PDF) == "Analyst"
    assert len(observed) == 1
    for name in PDF_LIMITS:
        assert getattr(observed[0], name) <= jd.MAX_DOCUMENT_SIZE, name
        assert getattr(observed[0], name) <= getattr(before, name), name
    assert get_configuration() == before


def test_pdf_excess_normalized_text_stops_before_next_page(jd, monkeypatch):
    first = page(100, "x" * (jd.MAX_CHARACTERS + 1))
    second = page(100, "Must not be extracted")
    fake_reader(jd, monkeypatch, [first, second])
    require_jd_rejection(jd, "role.pdf", PDF)
    second.extract_text.assert_not_called()


def test_normal_docx_paragraph_and_table_preserved(jd):
    document = Document()
    document.add_paragraph("Analyst")
    row = document.add_table(rows=1, cols=2).rows[0]
    row.cells[0].text = "Python"
    row.cells[1].text = "SQL"
    output = BytesIO()
    document.save(output)
    assert jd.extract_jd("role.docx", output.getvalue()) == "Analyst\nPython | SQL"


def archive_stub(jd, monkeypatch, entries):
    archive = Mock()
    archive.infolist.return_value = entries
    archive.namelist.return_value = [entry.filename for entry in entries]
    context = Mock()
    context.__enter__ = Mock(return_value=archive)
    context.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(jd, "ZipFile", Mock(return_value=context))
    document = Mock()
    document.return_value.iter_inner_content.return_value = []
    monkeypatch.setattr(jd, "Document", document)
    return document


def entry(filename, size=100, flags=0):
    return SimpleNamespace(filename=filename, file_size=size, flag_bits=flags)


def test_existing_docx_expansion_limit_before_word_parser(jd, monkeypatch):
    document = archive_stub(jd, monkeypatch, [
        entry("word/document.xml", jd.MAX_DOCUMENT_SIZE + 1),
    ])
    require_jd_rejection(jd, "role.docx", b"synthetic archive")
    document.assert_not_called()


def test_docx_duplicate_archive_members_rejected_before_word_parser(jd, monkeypatch):
    document = archive_stub(jd, monkeypatch, [
        entry("word/document.xml"), entry("word/document.xml"),
    ])
    require_jd_rejection(jd, "role.docx", b"synthetic archive")
    document.assert_not_called()


def test_docx_encrypted_archive_member_rejected_before_word_parser(jd, monkeypatch):
    document = archive_stub(jd, monkeypatch, [
        entry("word/document.xml", flags=1),
    ])
    require_jd_rejection(jd, "role.docx", b"synthetic archive")
    document.assert_not_called()


def candidate_body():
    fields = {
        "candidate_name": " Demo Candidate ",
        "candidate_email": "feature15.demo@example.com",
        "answers": json.dumps([{"question_id": 1, "answer": "Python experience."}]),
        "privacy_acknowledged": "true",
    }
    parts = []
    for name, value in fields.items():
        parts.append((
            f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
            f'{value}\r\n'
        ).encode())
    parts.append((
        f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="cv"; filename="cv.pdf"\r\n'
        "Content-Type: application/pdf\r\n\r\n"
    ).encode() + PDF + b"\r\n")
    return b"".join(parts) + f"--{BOUNDARY}--\r\n".encode()


def call_candidate(parser, chunks=None, *, length=DEFAULT_LENGTH,
                   extra_lengths=(), media=MEDIA, disconnect=False):
    if chunks is None:
        chunks = [candidate_body()]
    if length is DEFAULT_LENGTH:
        length = str(sum(map(len, chunks)))
    headers = [(b"content-type", media.encode("ascii"))]
    if length is not None:
        headers.append((b"content-length", str(length).encode("ascii")))
    headers.extend((b"content-length", str(value).encode("ascii"))
                   for value in extra_lengths)
    supplied = 0

    async def receive():
        nonlocal supplied
        if supplied >= len(chunks):
            return {"type": "http.disconnect"}
        chunk = chunks[supplied]
        supplied += 1
        return {
            "type": "http.request", "body": chunk,
            "more_body": supplied < len(chunks) or disconnect,
        }

    request = Request({"type": "http", "headers": headers, "app": object()}, receive)
    try:
        result = asyncio.run(parser.parse_candidate_request(request))
        return SimpleNamespace(status=200, result=result, chunks_read=supplied)
    except HTTPException as exc:
        return SimpleNamespace(status=exc.status_code, result=None, chunks_read=supplied)


def test_normal_candidate_multipart_preserved(candidate):
    response = call_candidate(candidate)
    assert response.status == 200
    submission, cv = response.result
    assert submission.name == "Demo Candidate"
    assert submission.email == "feature15.demo@example.com"
    assert cv == PDF


def test_existing_candidate_missing_length_rejected(candidate):
    response = call_candidate(candidate, length=None)
    assert response.status == 411
    assert response.chunks_read == 0


def test_existing_candidate_actual_size_limit_rejects_underdeclared_body(candidate):
    limit = candidate.MAX_REQUEST_BYTES
    response = call_candidate(candidate, [b"x" * limit, b"x", b"remaining"],
                              length=100)
    assert response.status == 413
    assert response.chunks_read == 2


def test_existing_candidate_length_mismatch_rejected(candidate):
    body = candidate_body()
    response = call_candidate(candidate, [body], length=len(body) - 1)
    assert response.status == 400


def test_candidate_very_long_decimal_length_rejected_without_conversion(candidate):
    response = call_candidate(candidate, length="9" * 5000)
    assert response.status == 413
    assert response.chunks_read == 0


def test_candidate_duplicate_content_length_rejected_before_body(candidate):
    response = call_candidate(candidate, extra_lengths=("1",))
    assert response.status == 400
    assert response.chunks_read == 0


def test_candidate_malformed_multipart_is_controlled(candidate):
    response = call_candidate(candidate, media="multipart/form-data; boundary=wrong")
    assert response.status == 400


def test_candidate_disconnected_upload_is_controlled(candidate):
    response = call_candidate(candidate, [b"incomplete"], length=100,
                              disconnect=True)
    assert response.status == 400
