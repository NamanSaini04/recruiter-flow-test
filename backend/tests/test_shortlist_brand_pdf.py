"""Fictional released snapshots only; no real candidates or services."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import sys
from shutil import copytree
from types import SimpleNamespace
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
                     "Assessment: No saved AI assessment. AI scores and evidence unavailable."):
        assert expected in text
    assert snapshot.model_dump(mode="json") == captured


def test_pdf_overview_uses_only_captured_scores_and_labels_missing_values():
    data = deepcopy(RELEASE)
    data["items"].append({"kind": "hunt", "id": str(uuid4()), "note": "Fictional note",
                          "label": "Unverified fictional title", "assessment": None})
    snapshot = Release.model_validate(data)
    captured = snapshot.model_dump(mode="json")
    data["items"][0]["label"] = "Changed later candidate label"
    text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(export_pdf(snapshot))).pages)
    assert "Shortlist overview: Captured values for recruiter review; people make decisions." in text
    assert "Frameworks, evidence and coverage may differ; review captured details." in text
    assert "Captured framework revision: 3" in text
    assert "Summary candidate 1: Fictional Candidate | APPLY" in text
    assert "Original AI overall / coverage: Not available / 60.0%" in text
    assert "Effective overall / coverage: 76.0 / 100.0%" in text
    assert "Summary candidate 2: Unverified fictional title | HUNT (title unverified)" in text
    assert "No saved AI assessment. AI scores and evidence unavailable." in text
    assert "Changed later candidate label" not in text
    assert snapshot.model_dump(mode="json") == captured


def test_pdf_overview_keeps_mock_provenance_explicit():
    data = deepcopy(RELEASE)
    data["items"][0]["assessment"]["model_id"] = "fictional-mock-only"
    text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(export_pdf(Release.model_validate(data)))).pages)
    assert "FICTIONAL MOCK - NOT A REAL AI ASSESSMENT" in text


def test_pdf_falls_back_to_full_details_when_overview_exceeds_character_limit(monkeypatch):
    snapshot = Release.model_validate(deepcopy(RELEASE))
    details = shortlist._rows(snapshot)
    monkeypatch.setattr(shortlist, "MAX_PDF_CHARACTERS", len("\n".join(f"{key}: {value}" for key, value in details)))
    text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(export_pdf(snapshot))).pages)
    assert "Shortlist overview" not in text
    assert "Built a fictional café report" in text


def test_pdf_falls_back_to_full_details_when_overview_exceeds_page_limit(monkeypatch):
    data = deepcopy(RELEASE)
    data["note"] = "Fictional\n" * 3
    snapshot = Release.model_validate(data)
    monkeypatch.setattr(shortlist, "MAX_PDF_PAGES", 1)
    with pytest.raises(ExportError) as oversized:
        shortlist._export_pdf_locked(snapshot)
    assert oversized.value.status == 413
    pages = PdfReader(BytesIO(export_pdf(snapshot))).pages
    assert len(pages) == 1
    text = pages[0].extract_text()
    assert "Shortlist overview" not in text
    assert "Built a fictional café report" in text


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


def test_pdf_embeds_approved_brand_font_and_retains_body_fonts():
    page = PdfReader(BytesIO(export_pdf(Release.model_validate(deepcopy(RELEASE))))).pages[0]
    fonts = [str(ref.get_object().get("/BaseFont")) for ref in page["/Resources"]["/Font"].get_object().values()]
    assert any("SpaceGrotesk" in font for font in fonts)
    assert any("BitstreamVeraSans-Roman" in font for font in fonts)
    assert any("BitstreamVeraSans-Bold" in font for font in fonts)
    assert "Built a fictional café report" in page.extract_text()
    assert "SIL OPEN FONT LICENSE" in (shortlist.REPORT_BRAND_FONT.parent / "SPACE-GROTESK-LICENSE.txt").read_text()


def test_heading_uses_regular_font_when_bold_glyph_is_unavailable():
    bold = SimpleNamespace(face=SimpleNamespace(charWidths={ord("A"): 1}))
    assert shortlist._heading_font("A", bold) == shortlist.PDF_BOLD_FONT
    assert shortlist._heading_font("Aé", bold) == shortlist.PDF_FONT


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
