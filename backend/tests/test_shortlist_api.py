"""Fictional API/export checks; database security is tested separately."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
from unittest.mock import Mock
from uuid import uuid4
from pathlib import Path
import asyncio
import sys

import pytest
import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shortlist import Release, export_pdf, export_xlsx, ExportError

CLIENT, JOB, OWNER, APP, HUNT, AID, REQUEST = [str(uuid4()) for _ in range(7)]
TOKEN = "fictional-token"
ROOT = f"/clients/{CLIENT}/jobs/{JOB}/shortlist"
FRAMEWORK = {"competencies": [{"name": "Python", "description": "Fictional programming", "weight": 60},
                                {"name": "SQL", "description": "Fictional data", "weight": 40}]}
ASSESSMENT = {"assessment_id": AID, "competency_revision": 3, "framework": FRAMEWORK,
              "assessment_result": {"competencies": [
                  {"competency_name": "Python", "score": 80, "rationale": "Caf\u00e9 evidence",
                   "evidence": [{"source": "screening", "question_id": 1, "quote": "Built a fictional caf\u00e9 report"}], "missing_evidence": []},
                  {"competency_name": "SQL", "score": None, "rationale": "Missing evidence", "evidence": [], "missing_evidence": ["Need a SQL example"]}]},
              "overall_score": None, "coverage": 60, "overrides": [{"competency_name": "SQL", "score": 70, "event_id": 4}],
              "adjusted_overall_score": 76, "adjusted_coverage": 100}
DRAFT = {"revision": 1, "note": "Fictional shortlist", "items": [{"kind": "apply", "id": APP, "note": "Review", "label": "Fictional Candidate"}]}
RELEASE = {"client_id": CLIENT, "job_id": JOB, "version": 1, "release_id": REQUEST,
           "released_at": "2026-12-24T10:00:00Z", "released_by": OWNER, "draft_revision": 1,
           "note": "Fictional shortlist", "items": [{"kind": "apply", "id": APP, "note": "Review", "label": "Fictional Candidate", "assessment": ASSESSMENT}]}


@pytest.fixture
def api(cloud_app, monkeypatch):
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: (OWNER, TOKEN))
    owned = Mock(return_value=({}, TOKEN))
    monkeypatch.setattr(cloud_app, "require_owned_application_job", owned)
    rpc = Mock()
    monkeypatch.setattr(cloud_app, "cloud", rpc)
    monkeypatch.delenv("HUNT_ENABLED", raising=False)
    return cloud_app, TestClient(cloud_app.app), owned, rpc


def test_draft_requires_owner_and_forwards_only_candidate_ids_and_notes(api):
    _, client, owned, rpc = api
    rpc.side_effect = [{"revision": 0, "note": "", "items": []}, deepcopy(DRAFT)]
    r = client.put(ROOT + "/draft", json={"expected_revision": 0, "note": DRAFT["note"],
                   "items": [{"kind": "apply", "id": APP, "note": "Review"}]})
    assert r.status_code == 200 and r.json() == DRAFT
    assert r.headers["cache-control"] == "no-store"
    assert str(owned.call_args.args[0]) == CLIENT and str(owned.call_args.args[1]) == JOB
    assert rpc.call_args.kwargs["json"]["p_items"] == [{"kind": "apply", "id": APP, "note": "Review"}]
    assert rpc.call_args.args == ("POST", "/rest/v1/rpc/save_shortlist_draft", TOKEN)


def test_apply_only_save_cannot_overwrite_existing_hunt_when_runtime_gate_is_disabled(api, monkeypatch):
    module, client, _, rpc = api
    hunt_draft = {"revision": 1, "note": "", "items": [
        {"kind": "hunt", "id": HUNT, "note": "", "label": "Unverified title"}]}
    rpc.return_value = hunt_draft
    body = {"expected_revision": 1, "note": "", "items": [{"kind": "apply", "id": APP, "note": ""}]}
    assert client.put(ROOT + "/draft", json=body).status_code == 503
    assert rpc.call_count == 1 and rpc.call_args.args[1].endswith("/get_shortlist_draft")
    monkeypatch.setenv("HUNT_ENABLED", "true")
    monkeypatch.setattr(module, "require_isolated_recruiter_assessment_access", Mock(side_effect=HTTPException(503)))
    rpc.reset_mock()
    assert client.put(ROOT + "/draft", json=body).status_code == 503
    assert rpc.call_count == 1 and rpc.call_args.args[1].endswith("/get_shortlist_draft")


def test_save_rejects_stale_existing_draft_before_mutating(api):
    _, client, _, rpc = api
    rpc.return_value = deepcopy(DRAFT)
    body = {"expected_revision": 0, "note": "", "items": []}
    assert client.put(ROOT + "/draft", json=body).status_code == 409
    assert rpc.call_count == 1 and rpc.call_args.args[1].endswith("/get_shortlist_draft")


def test_shortlist_put_cors_preflight_allows_only_configured_origin(api):
    _, client, _, rpc = api
    headers = {"Origin": "https://staging.example.test", "Access-Control-Request-Method": "PUT",
               "Access-Control-Request-Headers": "authorization,content-type"}
    allowed = client.options(ROOT + "/draft", headers=headers)
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == headers["Origin"]
    assert "PUT" in allowed.headers["access-control-allow-methods"]
    allowed_headers = allowed.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed_headers and "content-type" in allowed_headers
    headers["Origin"] = "https://untrusted.example.test"
    denied = client.options(ROOT + "/draft", headers=headers)
    assert denied.status_code == 400 and "access-control-allow-origin" not in denied.headers
    rpc.assert_not_called()


@pytest.mark.parametrize("body", [
    {"expected_revision": True, "note": "", "items": []},
    {"expected_revision": 0, "note": "", "items": [{"kind": "apply", "id": APP, "note": "", "score": 100}]},
    {"expected_revision": 0, "note": "", "items": [{"kind": "apply", "id": APP, "note": ""}] * 2},
    {"expected_revision": 0, "note": "invisible\u202e", "items": []},
    {"expected_revision": 0, "note": "", "items": [{"kind": "bad", "id": APP, "note": ""}]},
])
def test_invalid_inputs_never_reach_database(api, body):
    _, client, _, rpc = api
    assert client.put(ROOT + "/draft", json=body).status_code == 422
    rpc.assert_not_called()


@pytest.mark.parametrize("method,path,max_bytes", [
    ("PUT", ROOT + "/draft", 65536),
    ("POST", ROOT + "/releases", 8192),
    ("POST", ROOT + "/releases/reconcile", 8192),
])
@pytest.mark.parametrize("headers", [[], [(b"transfer-encoding", b"chunked")], [(b"content-length", b"1")]])
def test_shortlist_body_limit_enforces_actual_stream_before_parsing(api, method, path, max_bytes, headers):
    module, _, _, _ = api
    called, sent = [], []
    async def downstream(scope, receive, send):
        called.append(True)
    incoming = iter([{"type": "http.request", "body": b" " * max_bytes, "more_body": True},
                     {"type": "http.request", "body": b" ", "more_body": False}])
    async def receive(): return next(incoming)
    async def send(message): sent.append(message)
    asyncio.run(module.HuntSearchBodyLimitMiddleware(downstream)(
        {"type": "http", "method": method, "path": path, "headers": headers}, receive, send))
    assert not called and sent[0]["status"] == 413


def test_no_session_or_ownership_no_rpc(api):
    module, client, owned, rpc = api
    module.app.dependency_overrides.clear()
    assert client.get(ROOT + "/draft").status_code == 401
    rpc.assert_not_called()
    module.app.dependency_overrides[module.identity] = lambda: (OWNER, TOKEN)
    owned.side_effect = HTTPException(404, "Unavailable")
    assert client.get(ROOT + "/draft").status_code == 404
    rpc.assert_not_called()


def test_hunt_inputs_and_returned_drafts_are_gated(api, monkeypatch):
    module, client, _, rpc = api
    body = {"expected_revision": 0, "note": "", "items": [{"kind": "hunt", "id": HUNT, "note": ""}]}
    assert client.put(ROOT + "/draft", json=body).status_code == 503
    rpc.assert_not_called()
    monkeypatch.setenv("HUNT_ENABLED", "true")
    isolated = Mock(side_effect=HTTPException(503, "Unavailable"))
    monkeypatch.setattr(module, "require_isolated_recruiter_assessment_access", isolated)
    assert client.put(ROOT + "/draft", json=body).status_code == 503
    rpc.assert_not_called()
    rpc.return_value = {"revision": 1, "note": "", "items": [{"kind": "hunt", "id": HUNT, "note": "", "label": "Unverified title"}]}
    assert client.get(ROOT + "/draft").status_code == 503
    isolated.assert_called()


def test_release_calls_scoped_rpc_and_binds_receipt(api):
    _, client, _, rpc = api
    rpc.side_effect = [deepcopy(DRAFT), {"revision": 2, "release": deepcopy(RELEASE)}]
    r = client.post(ROOT + "/releases", json={"expected_revision": 1, "request_id": REQUEST})
    assert r.status_code == 200 and r.json()["release"]["release_id"] == REQUEST
    assert rpc.call_args.kwargs["json"] == {"p_client_id": CLIENT, "p_job_id": JOB,
                                             "p_expected_revision": 1, "p_request_id": REQUEST}


def test_reconcile_confirms_fence_or_returns_matching_completed_release(api):
    _, client, _, rpc = api
    body = {"expected_revision": 1, "request_id": REQUEST}
    rpc.side_effect = [deepcopy(DRAFT), {"state": "cancelled"}]
    r = client.post(ROOT + "/releases/reconcile", json=body)
    assert r.status_code == 200 and r.json() == {"state": "cancelled"}
    assert rpc.call_args.kwargs["json"]["p_request_id"] == REQUEST
    rpc.side_effect = [deepcopy(DRAFT), {"state": "completed", "revision": 2, "release": deepcopy(RELEASE)}]
    r = client.post(ROOT + "/releases/reconcile", json=body)
    assert r.status_code == 200 and r.json()["release"]["release_id"] == REQUEST
    wrong = deepcopy(RELEASE); wrong["release_id"] = str(uuid4())
    rpc.side_effect = [deepcopy(DRAFT), {"state": "completed", "revision": 2, "release": wrong}]
    assert client.post(ROOT + "/releases/reconcile", json=body).status_code == 502
    rpc.side_effect = [deepcopy(DRAFT), HTTPException(409, "Conflict")]
    assert client.post(ROOT + "/releases/reconcile", json=body).status_code == 409


def test_malformed_snapshot_scope_scores_and_unverified_evidence_fail_closed(api):
    _, client, _, rpc = api
    for transform in (lambda x: x.update(job_id=str(uuid4())),
                      lambda x: x.update(released_by=str(uuid4())),
                      lambda x: x["items"][0]["assessment"].update(adjusted_overall_score=99),
                      lambda x: x["items"][0]["assessment"]["assessment_result"]["competencies"][0]["evidence"][0].update(source="recruiter_submitted_unverified", question_id=None)):
        bad = deepcopy(RELEASE); transform(bad); rpc.return_value = bad
        assert client.get(ROOT + "/releases/1").status_code == 502


def test_audit_is_scoped_and_hunt_details_cannot_bypass_feature_gate(api):
    _, client, _, rpc = api
    event = {"id": 1, "action": "draft_saved", "actor_id": OWNER, "created_at": "2026-12-24T10:00:00Z",
             "revision": 1, "version": None, "details": {"added": [{"kind": "apply", "id": APP}],
                 "removed": [], "item_notes_changed": [], "shortlist_note_changed": True}}
    rpc.return_value = {"events": [event], "has_more": False}
    assert client.get(ROOT + "/history").status_code == 200
    wrong = deepcopy(event); wrong["actor_id"] = str(uuid4()); rpc.return_value = {"events": [wrong], "has_more": False}
    assert client.get(ROOT + "/history").status_code == 502
    hunt = deepcopy(event); hunt["details"]["added"] = [{"kind": "hunt", "id": HUNT}]; rpc.return_value = {"events": [hunt], "has_more": False}
    assert client.get(ROOT + "/history").status_code == 503
    cancelled = {"id": 2, "action": "release_cancelled", "actor_id": OWNER, "created_at": "2026-12-24T10:00:00Z",
                 "revision": 1, "version": None, "details": {"request_id": REQUEST, "expected_revision": 1}}
    rpc.return_value = {"events": [cancelled], "has_more": False}
    assert client.get(ROOT + "/history").status_code == 200


@pytest.mark.parametrize("status,body", [(401,{"code":"PGRST301"}), (403,{"code":"42501"}), (403,{"code":"PT403"})])
def test_postgrest_auth_failures_remain_redacted_access_denials(cloud_app, monkeypatch, status, body):
    monkeypatch.setattr(httpx, "request", lambda *args, **kwargs: httpx.Response(status, json=body))
    with pytest.raises(HTTPException) as captured:
        cloud_app.cloud("POST", "/rest/v1/rpc/get_shortlist_draft", TOKEN, json={})
    assert captured.value.status_code == status
    assert TOKEN not in str(captured.value.detail) and body["code"] not in str(captured.value.detail)


def test_non_auth_upstream_errors_require_expected_pt_code(cloud_app, monkeypatch):
    monkeypatch.setattr(httpx, "request", lambda *args, **kwargs: httpx.Response(409, json={"code": "23505"}))
    with pytest.raises(HTTPException) as captured:
        cloud_app.cloud("POST", "/rest/v1/rpc/release_shortlist", TOKEN, json={})
    assert captured.value.status_code == 502


def test_reconciliation_capacity_limit_is_redacted_429(cloud_app, monkeypatch):
    monkeypatch.setattr(httpx, "request", lambda *args, **kwargs: httpx.Response(429, json={"code": "PT429", "message": "private"}))
    with pytest.raises(HTTPException) as captured:
        cloud_app.cloud("POST", "/rest/v1/rpc/reconcile_shortlist_release", TOKEN, json={})
    assert captured.value.status_code == 429 and "private" not in str(captured.value.detail)


def test_hunt_release_does_not_bypass_isolated_gate(api, monkeypatch):
    module, client, _, rpc = api
    bad = deepcopy(RELEASE); bad["items"][0].update(kind="hunt", id=HUNT, assessment=None)
    rpc.return_value = bad
    assert client.get(ROOT + "/releases/1").status_code == 503
    monkeypatch.setenv("HUNT_ENABLED", "true")
    monkeypatch.setattr(module, "require_isolated_recruiter_assessment_access", Mock(side_effect=HTTPException(503)))
    assert client.get(ROOT + "/releases/1").status_code == 503


def test_exports_use_requested_immutable_snapshot_and_safe_response_headers(api):
    _, client, _, rpc = api
    old = deepcopy(RELEASE); old["note"] = "Old released snapshot"
    current = deepcopy(RELEASE); current.update(version=2, note="New changed candidate data")
    current["items"][0]["assessment"]["assessment_result"]["competencies"][0]["evidence"][0]["quote"] = "New fictional evidence"
    def fetch(method, path, token, **kwargs):
        assert path.endswith("/get_shortlist_release")
        return deepcopy(old if kwargs["json"]["p_version"] == 1 else current)
    rpc.side_effect = fetch
    for fmt in ("pdf", "xlsx"):
        r = client.get(ROOT + f"/releases/1/export?format={fmt}")
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["content-disposition"] == f'attachment; filename="shortlist-v1.{fmt}"'
        assert b"fictional-token" not in r.content
        if fmt == "pdf":
            text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(r.content)).pages)
            assert "Old released snapshot" in text and "New changed candidate data" not in text
            assert "Caf\u00e9 evidence" in text
            assert "Built a fictional caf\u00e9 report" in text and "New fictional evidence" not in text
            assert "Original AI score" in text and "Recruiter-adjusted score" in text
        else:
            book = load_workbook(BytesIO(r.content), data_only=False)
            values = [cell.value for row in book.active for cell in row]
            assert "Old released snapshot" in values and "New changed candidate data" not in values
            assert "Built a fictional caf\u00e9 report" in values
            assert "New fictional evidence" not in values
            assert "Original AI score" in values and "Recruiter-adjusted score" in values


def test_mixed_hunt_apply_release_renders_captured_evidence_and_override():
    data = deepcopy(RELEASE)
    hunt_assessment = deepcopy(ASSESSMENT)
    hunt_assessment["assessment_id"] = str(uuid4())
    hunt_assessment["model_id"] = "fictional-mock-only"
    hunt_assessment["assessment_result"]["competencies"][0]["evidence"] = [
        {"source": "recruiter_submitted_unverified", "question_id": None, "quote": "Fictional professional evidence"}]
    data["items"].append({"kind": "hunt", "id": HUNT, "note": "Fictional review", "label": "Unverified fictional title", "assessment": hunt_assessment})
    snapshot = Release.model_validate(data)
    captured = snapshot.model_dump(mode="json")
    data["items"][1]["assessment"]["assessment_result"]["competencies"][0]["evidence"][0]["quote"] = "Changed later"
    pdf = "\n".join(page.extract_text() for page in PdfReader(BytesIO(export_pdf(snapshot))).pages)
    assert "Fictional professional evidence" in pdf and "Changed later" not in pdf
    assert "Recruiter-submitted evidence (unverified)" in pdf and "FICTIONAL MOCK - NOT A REAL AI ASSESSMENT" in pdf
    assert "Original AI score: 80" in pdf and "Recruiter-adjusted score: 70" in pdf
    book = load_workbook(BytesIO(export_xlsx(snapshot)), data_only=False)
    values = [cell.value for row in book["Released shortlist"] for cell in row]
    assert "Fictional professional evidence" in values and "Changed later" not in values
    assert "Recruiter-submitted evidence (unverified)" in values
    assert "FICTIONAL MOCK - NOT A REAL AI ASSESSMENT" in values
    assert snapshot.model_dump(mode="json") == captured


def test_historical_snapshot_without_model_provenance_keeps_its_field_shape(api):
    _, client, _, rpc = api
    rpc.return_value = deepcopy(RELEASE)
    response = client.get(ROOT + "/releases/1")
    assert response.status_code == 200
    assert "model_id" not in response.json()["items"][0]["assessment"]
    snapshot = Release.model_validate(deepcopy(RELEASE))
    assert "model_id" not in snapshot.model_dump(mode="json")["items"][0]["assessment"]
    workbook = load_workbook(BytesIO(export_xlsx(snapshot)), data_only=False)
    assert "Not recorded in this release" in [cell.value for row in workbook.active for cell in row]


def test_mock_provenance_is_retained_and_prominent_in_both_exports(api):
    _, client, _, rpc = api
    fictional = deepcopy(RELEASE)
    fictional["items"][0]["assessment"]["model_id"] = "fictional-mock-only"
    rpc.return_value = fictional
    response = client.get(ROOT + "/releases/1")
    assert response.status_code == 200
    assert response.json()["items"][0]["assessment"]["model_id"] == "fictional-mock-only"
    for fmt in ("pdf", "xlsx"):
        response = client.get(ROOT + f"/releases/1/export?format={fmt}")
        assert response.status_code == 200
        if fmt == "pdf":
            values = "\n".join(page.extract_text() for page in PdfReader(BytesIO(response.content)).pages)
        else:
            workbook = load_workbook(BytesIO(response.content), data_only=False)
            values = "\n".join(str(cell.value) for row in workbook.active for cell in row if cell.value is not None)
        assert "fictional-mock-only" in values
        assert "FICTIONAL MOCK - NOT A REAL AI ASSESSMENT" in values


def test_export_capacity_is_checked_before_fetching_snapshot(api):
    module, client, _, rpc = api
    assert module._shortlist_export_capacity.acquire(blocking=False)
    assert module._shortlist_export_capacity.acquire(blocking=False)
    try:
        response = client.get(ROOT + "/releases/1/export?format=pdf")
        assert response.status_code == 429
        assert response.headers["cache-control"] == "no-store"
        rpc.assert_not_called()
    finally:
        module._shortlist_export_capacity.release()
        module._shortlist_export_capacity.release()
    rpc.side_effect = HTTPException(404, "Unavailable")
    assert client.get(ROOT + "/releases/1/export?format=pdf").status_code == 404
    assert module._shortlist_export_capacity.acquire(blocking=False)
    module._shortlist_export_capacity.release()


def test_excel_formula_looking_values_remain_exact_literal_strings():
    snapshot = deepcopy(RELEASE)
    malicious = '=HYPERLINK("https://example.test", "click")'
    snapshot["note"] = malicious
    snapshot["items"][0]["note"] = " \t+1+1"
    result = load_workbook(BytesIO(export_xlsx(Release.model_validate(snapshot))), data_only=False)
    cells = [cell for row in result.active for cell in row]
    assert next(cell for cell in cells if cell.value == malicious).data_type == "s"
    assert next(cell for cell in cells if cell.value == " \t+1+1").data_type == "s"
    assert not any(cell.data_type == "f" for cell in cells)
    assert next(cell for cell in cells if cell.value == malicious).alignment.wrap_text


def test_pdf_rejects_unsupported_glyphs_without_silent_substitution():
    snapshot = deepcopy(RELEASE); snapshot["note"] = "\u4e2d"
    with pytest.raises(ExportError, match="unsupported"):
        export_pdf(Release.model_validate(snapshot))


def test_pdf_wraps_long_snapshot_notes_without_dropping_characters():
    snapshot = deepcopy(RELEASE); snapshot["note"] = "Long-note-" * 150
    text = "".join(page.extract_text().replace("\n", "") for page in PdfReader(BytesIO(export_pdf(Release.model_validate(snapshot)))).pages)
    assert snapshot["note"] in text


def test_concurrent_pdf_exports_do_not_mix_candidate_text():
    def render(i):
        snapshot = deepcopy(RELEASE); snapshot["note"] = f"Fictional release marker {i}"
        data = export_pdf(Release.model_validate(snapshot))
        text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(data)).pages)
        return i, text
    with ThreadPoolExecutor(max_workers=4) as pool:
        outputs = list(pool.map(render, range(8)))
    for i, text in outputs:
        assert f"Fictional release marker {i}" in text
        assert all(f"Fictional release marker {other}" not in text for other in range(8) if other != i)
