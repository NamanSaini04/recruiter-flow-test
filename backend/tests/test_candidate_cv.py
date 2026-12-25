import sys
from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfWriter

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1])
)

import candidate_cv
from jd_parser import JDParseError


def test_extract_readable_cv(monkeypatch):

    def fake_extract(filename, data):
        assert filename == "candidate-cv.pdf"
        assert data == b"%PDF-test"
        return "Python and SQL experience."

    monkeypatch.setattr(
        candidate_cv,
        "extract_jd",
        fake_extract,
    )

    assert candidate_cv.extract_candidate_cv_text(
        b"%PDF-test"
    ) == {
        "status": "available",
        "text": "Python and SQL experience.",
    }


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"Not a PDF",
        b"%PDF-1.4\nCorrupted PDF",
        b"x" * (5 * 1024 * 1024 + 1),
    ],
)
def test_invalid_cv(data):
    assert candidate_cv.extract_candidate_cv_text(
        data
    ) == {
        "status": "unavailable",
        "text": None,
    }


@pytest.mark.parametrize(
    "pages, encrypted",
    [
        (1, False),
        (1, True),
        (21, False),
    ],
)
def test_unsupported_pdf(pages, encrypted):
    writer = PdfWriter()

    for _ in range(pages):
        writer.add_blank_page(
            width=612,
            height=792,
        )

    if encrypted:
        writer.encrypt("synthetic-password")

    buffer = BytesIO()
    writer.write(buffer)

    assert candidate_cv.extract_candidate_cv_text(
        buffer.getvalue()
    ) == {
        "status": "unavailable",
        "text": None,
    }


def test_parser_error_does_not_expose_details(monkeypatch):

    def failing_extract(filename, data):
        raise JDParseError("Internal parser detail")

    monkeypatch.setattr(
        candidate_cv,
        "extract_jd",
        failing_extract,
    )

    assert candidate_cv.extract_candidate_cv_text(
        b"%PDF-test"
    ) == {
        "status": "unavailable",
        "text": None,
    }


def test_reject_non_bytes():
    with pytest.raises(ValueError):
        candidate_cv.extract_candidate_cv_text("Not bytes")

def test_docx_cv_uses_bounded_parser():
    from docx import Document
    result = BytesIO()
    document = Document()
    document.add_paragraph('Fictional data pipeline experience.')
    document.save(result)
    assert candidate_cv.extract_candidate_cv_text(result.getvalue()) == {'status':'available', 'text':'Fictional data pipeline experience.'}
