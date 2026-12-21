"""Additional parser policy and isolation regressions."""
from docx import Document
from pypdf import apply_configuration, get_configuration

from test_document_and_cv_parser_security import (
    jd, candidate, PDF, page, fake_reader, require_jd_rejection,
    archive_stub, entry, call_candidate,
)


def test_pdf_exact_aggregate_content_limit_is_admitted(jd, monkeypatch):
    half = jd.MAX_DOCUMENT_SIZE // 2
    fake_reader(jd, monkeypatch, [page(half, "Analyst"), page(half, "SQL")])
    assert jd.extract_jd("role.pdf", PDF) == "Analyst\nSQL"


def test_pdf_respects_stricter_caller_limit_and_restores_after_failure(jd, monkeypatch):
    seen = []

    def reader(*args, **kwargs):
        seen.append(get_configuration().zlib_maximum_output_length)
        raise RuntimeError("Synthetic parser failure")

    monkeypatch.setattr(jd, "PdfReader", reader)
    original = get_configuration()
    with apply_configuration(zlib_maximum_output_length=64 * 1024):
        stricter = get_configuration()
        require_jd_rejection(jd, "role.pdf", PDF)
        assert seen == [64 * 1024]
        assert get_configuration() == stricter
    assert get_configuration() == original


def test_pdf_work_and_optional_ascii85_limits_are_scoped(jd, monkeypatch):
    from types import SimpleNamespace
    observed = []

    def reader(*args, **kwargs):
        observed.append(get_configuration())
        return SimpleNamespace(is_encrypted=False, pages=[page(10, "Analyst")])

    monkeypatch.setattr(jd, "PdfReader", reader)
    before = get_configuration()
    assert jd.extract_jd("role.pdf", PDF) == "Analyst"
    active = observed[0]
    assert active.stream_decoding_work_maximum_length <= 4 * jd.MAX_DOCUMENT_SIZE
    if hasattr(active, "ascii85_maximum_output_length"):
        assert active.ascii85_maximum_output_length <= jd.MAX_DOCUMENT_SIZE
    assert get_configuration() == before


def test_docx_excess_normalized_text_stops_before_next_block(jd, monkeypatch):
    document = archive_stub(jd, monkeypatch, [entry("word/document.xml")])
    paragraph = Document().add_paragraph("x" * (jd.MAX_CHARACTERS + 1))
    iterated = []

    def blocks():
        yield paragraph
        iterated.append(True)
        yield paragraph

    document.return_value.iter_inner_content.side_effect = blocks
    require_jd_rejection(jd, "role.docx", b"synthetic archive")
    assert not iterated


def test_candidate_declared_oversize_rejected_without_reading(candidate):
    response = call_candidate(candidate, length=candidate.MAX_REQUEST_BYTES + 1)
    assert response.status == 413
    assert response.chunks_read == 0
