"""Fictional-only checks for the not-yet-connected shortlist preflight."""
from copy import deepcopy
from pathlib import Path
import sys
from uuid import uuid4

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psychometric
import shortlist_capture


def fixture():
    ids = [str(uuid4()) for _ in range(6)]
    spec = psychometric.source_template("foundation", "integrated", "fictional-demo-v1")
    answers = [{"item_id": item["id"], "value": item["options"][0]["id"] if item["part"] == "A" else 3 if item["part"] == "B" else "Fictional private reflection."} for item in spec["items"]]
    row = {"client_id": ids[0], "job_id": ids[1], "owner_id": ids[2], "candidate_id": ids[3],
           "assignment_id": ids[4], "template_id": ids[5], "candidate_kind": "apply", "template_version": 1,
           "template_kind": "integrated", "layer": "foundation", "source_version": "fictional-demo-v1",
           "response_version": 1, "link_revision": 0, "status": "completed", "submitted_at": "2026-12-24T10:00:00Z",
           "spec": spec, "responses": answers, "result": psychometric.score_responses(spec, answers)}
    scope = {key: row[key] for key in ("client_id", "job_id", "owner_id", "candidate_kind", "candidate_id")}
    return row, scope


def test_validated_projection_never_includes_responses_or_source_spec():
    row, scope = fixture()
    captured = shortlist_capture.validate_private_psychometric_version(row, **scope)
    assert captured["result"] == row["result"]
    assert captured["source_kind"] == "fictional_demo" and captured["validation_version"] == 1
    assert captured["response_version"] == 1 and captured["assignment_id"] == row["assignment_id"]
    assert "spec" not in captured and "responses" not in captured
    assert "Fictional private reflection." not in str(captured)


def test_plausible_result_for_other_candidate_answers_is_not_attested():
    row, scope = fixture()
    altered = deepcopy(row["responses"])
    item = next(x for x in row["spec"]["items"] if x["part"] == "A" and len({o["score"] for o in x["options"]}) > 1)
    answer = next(x for x in altered if x["item_id"] == item["id"])
    original_score = next(x["score"] for x in item["options"] if x["id"] == answer["value"])
    answer["value"] = next(x["id"] for x in item["options"] if x["score"] != original_score)
    row["result"] = psychometric.score_responses(row["spec"], altered)
    with pytest.raises(ValueError, match="^Psychometric capture could not be validated\\.$"):
        shortlist_capture.validate_private_psychometric_version(row, **scope)


def test_changed_private_template_and_unavailable_source_fail_without_leaking():
    row, scope = fixture()
    row["spec"]["items"][0]["stem"] = "Private marker must never appear in error"
    with pytest.raises(ValueError) as error:
        shortlist_capture.validate_private_psychometric_version(row, **scope)
    assert "Private marker" not in str(error.value)
    row, scope = fixture()
    row["source_version"] = "not-provisioned"
    with pytest.raises(ValueError, match="^Psychometric capture could not be validated\\.$"):
        shortlist_capture.validate_private_psychometric_version(row, **scope)


@pytest.mark.parametrize("change", [
    {"response_version": True}, {"template_version": 0}, {"status": "revoked"},
    {"status": "pending"}, {"candidate_kind": "hunt"}, {"owner_id": str(uuid4())},
    {"candidate_id": str(uuid4())}, {"unexpected": "private"},
])
def test_invalid_scope_or_version_cannot_be_validated(change):
    row, scope = fixture()
    row.update(change)
    with pytest.raises(ValueError, match="^Psychometric capture could not be validated\\.$"):
        shortlist_capture.validate_private_psychometric_version(row, **scope)


def test_boolean_result_is_not_equal_to_integer_score():
    row, scope = fixture()
    row["result"]["leadership"]["dimensions"][0]["score"] = True
    with pytest.raises(ValueError):
        shortlist_capture.validate_private_psychometric_version(row, **scope)


def test_historical_projection_validates_without_private_source(monkeypatch):
    row, scope = fixture()
    captured = shortlist_capture.validate_private_psychometric_version(row, **scope)
    monkeypatch.setattr(shortlist_capture, "source_template", lambda *_: (_ for _ in ()).throw(ValueError("source unavailable")))
    result = shortlist_capture.CapturedPsychometric.model_validate(captured)
    assert result.result.source_version == "fictional-demo-v1"
    assert result.result.leadership.raw_score == row["result"]["leadership"]["raw_score"]


def test_historical_projection_rejects_forged_provenance_and_bools():
    row, scope = fixture()
    captured = shortlist_capture.validate_private_psychometric_version(row, **scope)
    for field, value in (("validation_version", True), ("source_kind", "authorized_private"),
                         ("template_kind", "leadership"), ("response_version", True)):
        bad = deepcopy(captured)
        bad[field] = value
        with pytest.raises(ValueError):
            shortlist_capture.CapturedPsychometric.model_validate(bad)
    bad = deepcopy(captured)
    bad["result"]["schema_version"] = True
    with pytest.raises(ValueError):
        shortlist_capture.CapturedPsychometric.model_validate(bad)


def test_new_snapshot_exports_frozen_interview_and_psychometric_without_ai():
    from io import BytesIO
    from openpyxl import load_workbook
    from pypdf import PdfReader
    from shortlist import Release, export_pdf, export_xlsx

    row, scope = fixture()
    psych = shortlist_capture.validate_private_psychometric_version(row, **scope)
    record = {"id": str(uuid4()), "candidate_kind": "apply", "candidate_id": row["candidate_id"],
        "status": "completed", "revision": 2, "scheduled_at": "2026-12-27T10:00:00Z", "duration_minutes": 30,
        "interviewer_name": "Fictional interviewer", "notes": "Fictional human notes", "questions": [
            {"id": str(uuid4()), "competency_name": "Fictional skill", "question": "Fictional question?"}],
        "answers": [], "evaluations": [{"competency_name": "Fictional skill", "rating": 71,
            "evidence": "Fictional human evidence", "note": "=2+2"}],
        "framework_revision": 3, "framework": {"competencies": [
            {"name": "Fictional skill", "description": "Fictional skill definition", "weight": 100}]},
        "framework_approved_at": "2026-12-24T09:00:00Z", "framework_approved_by": row["owner_id"],
        "created_by": row["owner_id"], "created_at": "2026-12-24T09:00:00Z", "updated_by": row["owner_id"],
        "updated_at": "2026-12-24T10:00:00Z"}
    raw = {"client_id": row["client_id"], "job_id": row["job_id"], "released_by": row["owner_id"],
           "version": 1, "release_id": str(uuid4()), "released_at": "2026-12-24T10:30:00Z", "draft_revision": 1,
           "note": "Fictional shortlist", "items": [{"kind": "apply", "id": row["candidate_id"], "note": "",
               "label": "Fictional candidate", "assessment": None, "interviews": [record], "psychometric": [psych]}]}
    release = Release.model_validate(raw)
    pdf = " ".join(p.extract_text() or "" for p in PdfReader(BytesIO(export_pdf(release))).pages)
    sheet = load_workbook(BytesIO(export_xlsx(release)), data_only=False).active
    xlsx = " ".join(str(v or "") for cells in sheet.values for v in cells)
    for text in (pdf, xlsx):
        assert "No saved AI assessment" in text
        assert "Fictional human evidence" in text
        assert "fictional-demo-v1" in text
        assert "not validated" in text.lower()
        assert "Fictional private reflection." not in text
    assert any(cell.value == "=2+2" and cell.data_type == "s" for cells in sheet.iter_rows() for cell in cells)
    for cells in sheet.iter_rows():
        assert all(cell.data_type == "s" for cell in cells if cell.value is not None)
    original = release.model_dump(mode="json")
    raw["items"][0]["interviews"][0]["evaluations"][0]["evidence"] = "Changed later"
    assert release.model_dump(mode="json") == original


def test_legacy_snapshot_shape_remains_unchanged_and_cannot_cross_candidate():
    from shortlist import Release
    owner, client, job, candidate = [str(uuid4()) for _ in range(4)]
    raw = {"client_id": client, "job_id": job, "released_by": owner, "version": 1,
           "release_id": str(uuid4()), "released_at": "2026-12-24T10:30:00Z", "draft_revision": 1,
           "note": "", "items": [{"kind": "apply", "id": candidate, "note": "", "label": "Fictional", "assessment": None}]}
    captured = Release.model_validate(raw).model_dump(mode="json")
    assert "interviews" not in captured["items"][0] and "psychometric" not in captured["items"][0]
    row, scope = fixture()
    psych = shortlist_capture.validate_private_psychometric_version(row, **scope)
    raw["items"][0]["psychometric"] = [psych]
    with pytest.raises(ValueError):
        Release.model_validate(raw)


def test_override_provenance_is_complete_preserved_and_exported_without_altering_legacy():
    from io import BytesIO
    from openpyxl import load_workbook
    from shortlist import Release, export_xlsx
    from test_shortlist_api import RELEASE
    old = deepcopy(RELEASE)
    before = Release.model_validate(old).model_dump(mode="json")
    assert "reason" not in before["items"][0]["assessment"]["overrides"][0]
    enriched = deepcopy(old)
    override = enriched["items"][0]["assessment"]["overrides"][0]
    override.update({"reason": "Fictional recruiter rationale", "actor_id": enriched["released_by"], "created_at": "2026-12-24T09:00:00Z"})
    parsed = Release.model_validate(enriched)
    assert parsed.items[0].assessment.overrides[0].reason == "Fictional recruiter rationale"
    sheet = load_workbook(BytesIO(export_xlsx(parsed)), data_only=False).active
    text = " ".join(str(v or "") for row in sheet.values for v in row)
    assert "Fictional recruiter rationale" in text and enriched["released_by"] in text
    del override["actor_id"]
    with pytest.raises(ValueError):
        Release.model_validate(enriched)


def test_override_export_attribution_uses_only_the_selected_snapshot():
    from io import BytesIO
    from openpyxl import load_workbook
    from pypdf import PdfReader
    from shortlist import Release, export_pdf, export_xlsx
    from test_shortlist_api import RELEASE

    data = deepcopy(RELEASE)
    override = data["items"][0]["assessment"]["overrides"][0]
    override.update({"reason": "Fictional review reason", "actor_id": data["released_by"], "created_at": "2026-12-24T09:00:00Z"})
    snapshot = Release.model_validate(data)
    before = snapshot.model_dump(mode="json")
    override["reason"] = "Later changed reason"
    pdf = "\n".join(page.extract_text() for page in PdfReader(BytesIO(export_pdf(snapshot))).pages)
    sheet = load_workbook(BytesIO(export_xlsx(snapshot)), data_only=False).active
    rows = list(sheet.values)
    assert "Manual override reason: Fictional review reason" in pdf
    assert f"Manual override actor: {data['released_by']}" in pdf
    assert ("Manual override reason", "Fictional review reason") in rows
    assert ("Manual override actor", data["released_by"]) in rows
    assert "Later changed reason" not in pdf and all("Later changed reason" not in str(row) for row in rows)
    assert snapshot.model_dump(mode="json") == before

    legacy = Release.model_validate(deepcopy(RELEASE))
    legacy_pdf = "\n".join(page.extract_text() for page in PdfReader(BytesIO(export_pdf(legacy))).pages)
    legacy_rows = list(load_workbook(BytesIO(export_xlsx(legacy)), data_only=False).active.values)
    assert "Manual override reason: Not captured" in legacy_pdf and "Manual override actor: Not captured" in legacy_pdf
    assert ("Manual override reason", "Not captured") in legacy_rows
    assert ("Manual override actor", "Not captured") in legacy_rows
