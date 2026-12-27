"""Fictional released snapshots only; no real candidates or services."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import sys
from uuid import uuid4

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shortlist import Release, _rows, export_xlsx
from test_shortlist_api import RELEASE


def test_excel_branding_preserves_literal_snapshot_values_and_freezes_header():
    data = deepcopy(RELEASE)
    data["note"] = '=HYPERLINK("https://example.test", "fictional")'
    snapshot = Release.model_validate(data)
    original = snapshot.model_dump(mode="json")
    sheet = load_workbook(BytesIO(export_xlsx(snapshot)), data_only=False).active

    assert sheet.freeze_panes == "A2"
    assert list(sheet.values) == [("Field", "Captured value"), *_rows(snapshot)]
    assert all(cell.data_type == "s" for row in sheet.iter_rows() for cell in row)
    for cell in sheet[1]:
        assert cell.fill.fill_type == "solid" and cell.fill.fgColor.rgb == "FF0E1428"
        assert cell.font.bold and cell.font.color.rgb == "FFF5EBD9"
        assert cell.border.bottom.style == "medium" and cell.border.bottom.color.rgb == "FFF96167"
    assert sheet.print_title_rows == "$1:$1" and not sheet.sheet_view.showGridLines
    assert sheet.page_setup.orientation == "landscape" and sheet.page_setup.fitToWidth == 1
    assert sheet.oddFooter.center.text == "Prepared by Anam Irfan"
    assert sheet.oddFooter.right.text == "Page &P of &N"
    assert sheet["A2"].fill.fgColor.rgb == "FFF5EBD9"
    assert snapshot.model_dump(mode="json") == original


def test_overview_uses_only_selected_release_and_preserves_missing_scores_and_literal_text():
    data = deepcopy(RELEASE)
    data["items"][0]["label"] = '=HYPERLINK("https://example.test", "fictional")'
    data["items"].append({"kind": "hunt", "id": str(uuid4()), "note": "Fictional note", "label": "Unverified title", "assessment": None})
    snapshot = Release.model_validate(data)
    original = snapshot.model_dump(mode="json")
    workbook = load_workbook(BytesIO(export_xlsx(snapshot)), data_only=False)
    assert workbook.sheetnames == ["Released shortlist", "Candidate overview", "Competency evidence", "Candidate comparison"]
    sheet = workbook["Candidate overview"]
    assert sheet.freeze_panes == "A2" and sheet.auto_filter.ref == sheet.dimensions
    assert sheet.print_title_rows == "$1:$1" and sheet.page_setup.fitToWidth == 2
    first = [cell.value for cell in sheet[2]]
    assert first == ["1", str(snapshot.release_id), "APPLY", str(snapshot.items[0].id), snapshot.items[0].label,
                     "Review", "Not available", "60.0", "76.0", "100.0", "Not recorded in this release",
                     "Not captured", "Not captured"]
    assert sheet["E2"].data_type == "s"
    second = [cell.value for cell in sheet[3]]
    assert second[2] == "HUNT (title unverified)" and second[6:10] == ["Not available"] * 4
    assert snapshot.model_dump(mode="json") == original


def test_overview_keeps_zero_score_distinct_from_unavailable():
    data = deepcopy(RELEASE)
    assessment = data["items"][0]["assessment"]
    for competency in assessment["assessment_result"]["competencies"]:
        competency["score"] = 0
        competency["evidence"] = [{"source": "cv", "question_id": None, "quote": "Fictional evidence"}]
    assessment.update(overall_score=0, coverage=100, overrides=[], adjusted_overall_score=0, adjusted_coverage=100)
    sheet = load_workbook(BytesIO(export_xlsx(Release.model_validate(data))), data_only=False)["Candidate overview"]
    assert sheet["G2"].value == "0.0" and sheet["I2"].value == "0.0"


def test_competency_evidence_keeps_snapshot_provenance_and_missing_values():
    data = deepcopy(RELEASE)
    data["items"][0]["label"] = '=HYPERLINK("https://example.test", "fictional")'
    snapshot = Release.model_validate(data)
    original = snapshot.model_dump(mode="json")
    book = load_workbook(BytesIO(export_xlsx(snapshot)), data_only=False)
    sheet = book["Competency evidence"]
    assert sheet.freeze_panes == "A2" and sheet.auto_filter.ref == sheet.dimensions
    first, second = ([cell.value for cell in row] for row in list(sheet.iter_rows())[1:3])
    assert first[:7] == ["1", str(snapshot.release_id), "APPLY", str(snapshot.items[0].id),
                         snapshot.items[0].label, "3", "Python"]
    assert first[8:13] == ["60", "80", "80", "None", "None"]
    assert first[14] == "Screening answer 1: Built a fictional café report"
    assert second[6] == "SQL" and second[9:13] == ["Not available", "70", "4", "Not captured"]
    assert second[14:] == ["None supplied", "Need a SQL example", "Not captured", "Not captured"]
    assert all(cell.data_type == "s" for row in sheet.iter_rows() for cell in row)
    assert snapshot.model_dump(mode="json") == original


def test_competency_evidence_keeps_override_attribution_as_literal_snapshot_text():
    data = deepcopy(RELEASE)
    data["items"][0]["assessment"]["overrides"][0].update(
        reason="=Fictional reason", actor_id=data["released_by"], created_at="2026-12-24T09:00:00Z")
    sheet = load_workbook(BytesIO(export_xlsx(Release.model_validate(data))), data_only=False)["Competency evidence"]
    header = [cell.value for cell in sheet[1]]
    row = next(row for row in list(sheet.iter_rows())[1:] if row[header.index("Competency")].value == "SQL")
    assert row[header.index("Override reason")].value == "=Fictional reason"
    assert row[header.index("Override reason")].data_type == "s"
    assert row[header.index("Override actor")].value == data["released_by"]
    assert row[header.index("Override recorded at")].value.startswith("2026-12-24T09:00:00")


def test_comparison_aligns_matching_frameworks_without_fabricating_missing_scores():
    data = deepcopy(RELEASE)
    second = deepcopy(data["items"][0])
    second.update(id=str(uuid4()), label='=HYPERLINK("https://example.test", "fictional")')
    second["assessment"]["assessment_id"] = str(uuid4())
    second["assessment"]["model_id"] = "fictional-mock-only"
    second["assessment"]["overrides"][0]["score"] = 0
    second["assessment"].update(adjusted_overall_score=48, adjusted_coverage=100)
    data["items"].extend([second, {"kind":"apply", "id":str(uuid4()), "note":"", "label":"Unassessed fictional candidate", "assessment":None}])
    snapshot = Release.model_validate(data)
    before = snapshot.model_dump(mode="json")
    data["items"][0]["label"] = "Changed later"
    sheet = load_workbook(BytesIO(export_xlsx(snapshot)), data_only=False)["Candidate comparison"]
    rows = {row[0]: row[1:] for row in sheet.values}
    assert sheet.freeze_panes == "B2"
    assert rows["Assessment provenance"][1] == "FICTIONAL MOCK - NOT A REAL AI ASSESSMENT"
    assert rows["Original AI | SQL | Fictional data | weight 40%"] == ("Not available", "Not available", "Not available")
    assert rows["Effective | SQL | Fictional data | weight 40%"] == ("70 (manual override)", "0 (manual override)", "Not available")
    assert "Changed later" not in str(list(sheet.values))
    assert all(cell.data_type == "s" for row in sheet.iter_rows() for cell in row if cell.value is not None)
    assert snapshot.model_dump(mode="json") == before


def test_comparison_does_not_align_different_captured_definitions():
    data = deepcopy(RELEASE)
    second = deepcopy(data["items"][0])
    second.update(id=str(uuid4()), label="Fictional second candidate")
    second["assessment"]["assessment_id"] = str(uuid4())
    second["assessment"]["framework"]["competencies"][0]["description"] = "Different definition"
    data["items"].append(second)
    sheet = load_workbook(BytesIO(export_xlsx(Release.model_validate(data))), data_only=False)["Candidate comparison"]
    rows = list(sheet.values)
    assert any(row[0] == "Competency comparison" and "matching captured frameworks" in row[1] for row in rows)
    assert not any(str(row[0]).startswith("Original AI | ") for row in rows)


def test_comparison_is_omitted_before_existing_workbook_exceeds_size_limit(monkeypatch):
    import shortlist
    snapshot = Release.model_validate(deepcopy(RELEASE))
    full = export_xlsx(snapshot)
    workbook = load_workbook(BytesIO(full), data_only=False)
    workbook.remove(workbook["Candidate comparison"])
    smaller = BytesIO()
    workbook.save(smaller)
    limit = len(smaller.getvalue()) + 128
    assert len(full) > limit
    monkeypatch.setattr(shortlist, "MAX_EXPORT_BYTES", limit)
    saved = load_workbook(BytesIO(export_xlsx(snapshot)), data_only=False)
    assert "Candidate comparison" not in saved.sheetnames
    assert list(saved.active.values) == [("Field", "Captured value"), *_rows(snapshot)]
