"""Fictional released snapshots only; no real candidates or services."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import sys
from shutil import copytree
from uuid import uuid4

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


def test_pdf_candidate_sections_keep_snapshot_values_and_missing_assessment():
    data = deepcopy(RELEASE)
    data["items"].append({"kind": "hunt", "id": str(uuid4()), "note": "Fictional note",
                          "label": "Unverified fictional title", "assessment": None})
    snapshot = Release.model_validate(data)
    captured = snapshot.model_dump(mode="json")
    pages = PdfReader(BytesIO(export_pdf(snapshot))).pages
    text = "\n".join(page.extract_text() for page in pages)
    for expected in ("Candidate source: APPLY", "Candidate source: HUNT (title unverified)",
                     "Competency: Python", "Original AI score: 80", "Competency: SQL",
                     "Original AI score: Not available", "Recruiter-adjusted score: 70",
                     "Assessment: No saved assessment. Scores and evidence unavailable."):
        assert expected in text
    assert snapshot.model_dump(mode="json") == captured


def test_pdf_includes_unaltered_approved_logo_asset_on_every_page():
    # The public app logo is the same asset used by report rendering.
    public_logo = Path(__file__).resolve().parents[2] / "frontend/components/assets/ai-by-ai.png"
    assert shortlist.REPORT_LOGO.read_bytes() == public_logo.read_bytes()
    data = deepcopy(RELEASE)
    data["note"] = "Fictional release line\n" * 80
    pages = PdfReader(BytesIO(export_pdf(Release.model_validate(data)))).pages
    for page in pages:
        objects = page["/Resources"]["/XObject"].get_object()
        images = [ref.get_object() for ref in objects.values() if ref.get_object().get("/Subtype") == "/Image"]
        assert any(image.get("/Width") == 800 and image.get("/Height") == 800 for image in images)


@pytest.mark.parametrize("dockerfile,copy_line", [
    ("backend/Dockerfile", "COPY assets/ ./assets/"),
    ("Dockerfile.staging", "COPY backend/assets/ ./assets/"),
])
def test_runtime_image_assets_are_in_report_path(dockerfile, copy_line, tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[2]
    assert copy_line in (root / dockerfile).read_text().splitlines()
    copytree(root / "backend/assets", tmp_path / "assets")
    monkeypatch.setattr(shortlist, "REPORT_LOGO", tmp_path / "assets/ai-by-ai.png")
    assert PdfReader(BytesIO(export_pdf(Release.model_validate(deepcopy(RELEASE))))).pages
