"""Fictional released snapshots only; no real candidates or services."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import sys

import pytest
from pypdf import PdfReader

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import shortlist
from shortlist import ExportError, Release, export_pdf
from test_shortlist_api import RELEASE


def test_branded_pdf_keeps_snapshot_text_and_attribution_on_every_page():
    data = deepcopy(RELEASE)
    data["note"] = "Fictional release line\n" * 80
    snapshot = Release.model_validate(data)
    captured = snapshot.model_dump(mode="json")
    pages = PdfReader(BytesIO(export_pdf(snapshot))).pages
    assert len(pages) > 1
    for page_number, page in enumerate(pages, 1):
        text = page.extract_text()
        assert "AI by AI | Released shortlist" in text
        assert text.count("Prepared by Anam Irfan") == 2
        assert f"Page {page_number}" in text
    text = "\n".join(page.extract_text() for page in pages)
    assert text.count("Fictional release line") == 80
    assert "Release version: 1" in text
    assert snapshot.model_dump(mode="json") == captured


def test_branded_pdf_keeps_page_limit_for_long_captured_notes(monkeypatch):
    data = deepcopy(RELEASE)
    data["note"] = "Fictional release line\n" * 80
    monkeypatch.setattr(shortlist, "MAX_PDF_PAGES", 1)
    with pytest.raises(ExportError) as error:
        export_pdf(Release.model_validate(data))
    assert error.value.status == 413
