"""Offline fictional tests for the unmerged shortlist review prototype."""
from copy import deepcopy
from uuid import uuid4
from unittest.mock import Mock

import pytest
import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient

from test_shortlist_capture import fixture as psych_fixture
import shortlist_capture


@pytest.fixture
def prepared(cloud_app, monkeypatch):
    row, scope = psych_fixture()
    owner, client_id, job, candidate = (row[x] for x in ("owner_id", "client_id", "job_id", "candidate_id"))
    root = f"/clients/{client_id}/jobs/{job}/shortlist"
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: (owner, "fictional-token"))
    monkeypatch.setattr(cloud_app, "require_isolated_recruiter_assessment_access", lambda: None)
    monkeypatch.setattr(cloud_app, "require_psychometric_mode", lambda: None)
    monkeypatch.setattr(cloud_app, "require_psychometric_hunt", lambda *_: None)
    session = uuid4()
    monkeypatch.setattr(cloud_app, "verified_assessment_session_id", lambda *_: session)
    draft = {"revision": 1, "note": "Fictional shortlist", "items": [{"kind": "apply", "id": candidate, "note": "Review", "label": "Fictional candidate"}]}
    binding = {k: row[k] for k in ("client_id", "job_id", "owner_id", "candidate_kind", "candidate_id", "assignment_id", "template_id", "template_version", "template_kind", "layer", "source_version", "response_version", "link_revision", "status")}
    fingerprint = [{"kind": "apply", "id": candidate, "assessment_watermark": {"assessment_id": None, "override_watermark": 0},
                    "content_sha256": "0" * 64, "interview_captured": False, "psychometric_captured": True, "interviews": [], "psychometric": [binding]}]
    preview = {"revision": 1, "fingerprint": fingerprint, "items": [{"kind": "apply", "id": candidate,
               "label": "Fictional candidate", "note": "Review", "assessment": None, "interviews": None, "psychometric": [row]}]}
    projection = shortlist_capture.validate_private_psychometric_version(row, **scope)
    request = str(uuid4())
    release = {"client_id": client_id, "job_id": job, "version": 1, "release_id": request,
               "released_at": "2026-12-24T10:00:00Z", "released_by": owner, "draft_revision": 1,
               "note": draft["note"], "items": [{**draft["items"][0], "assessment": None, "psychometric": [projection]}]}
    def shortlist_rpc(name, *_args):
        if name == "get_shortlist_request_result": return {"state": "not_found"}
        if name == "get_shortlist_draft": return deepcopy(draft)
        if name == "release_shortlist": return {"revision": 2, "release": deepcopy(release)}
        raise AssertionError(name)
    calls = []
    def service(name, payload):
        calls.append((name, deepcopy(payload)))
        if name == "shortlist_capture_preflight": return deepcopy(preview)
        if name == "shortlist_attest_capture": return {"request_id": request, "revision": 1}
        raise AssertionError(name)
    monkeypatch.setattr(cloud_app, "shortlist_rpc", Mock(side_effect=shortlist_rpc))
    monkeypatch.setattr(cloud_app, "assessment_service_rpc", service)
    return cloud_app, TestClient(cloud_app.app), root, row, preview, request, calls


def test_preview_redacts_private_material_and_identifies_captured_sources(prepared):
    _, client, root, row, preview, _, calls = prepared
    response = client.post(root + "/review", json={"expected_revision": 1})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["fingerprint"] == preview["fingerprint"]
    assert "interviews" not in body["items"][0]
    assert body["items"][0]["psychometric"][0]["result"] == row["result"]
    assert "Fictional private reflection." not in response.text and '"responses"' not in response.text and '"spec"' not in response.text
    assert [name for name, _ in calls] == ["shortlist_capture_preflight"]


def test_release_attests_exact_review_only_after_second_preflight(prepared):
    _, client, root, _, preview, request, calls = prepared
    response = client.post(root + "/releases/reviewed", json={"expected_revision": 1, "request_id": request, "fingerprint": preview["fingerprint"]})
    assert response.status_code == 200
    assert response.json()["release"]["items"][0]["psychometric"][0]["validation_version"] == 1
    assert [name for name, _ in calls] == ["shortlist_capture_preflight", "shortlist_attest_capture"]
    assert calls[-1][1]["p_fingerprint"] == preview["fingerprint"]
    assert '"responses"' not in str(calls[-1][1]) and '"spec"' not in str(calls[-1][1])


def test_stale_review_never_attests_or_commits(prepared):
    app, client, root, _, preview, request, calls = prepared
    changed = deepcopy(preview["fingerprint"])
    changed[0]["psychometric"][0]["link_revision"] = 1
    response = client.post(root + "/releases/reviewed", json={"expected_revision": 1, "request_id": request, "fingerprint": changed})
    assert response.status_code == 409
    assert [name for name, _ in calls] == ["shortlist_capture_preflight"]
    assert all(call.args[0] != "release_shortlist" for call in app.shortlist_rpc.call_args_list)


def test_forged_result_or_private_fingerprint_field_cannot_escape(prepared):
    app, client, root, row, preview, _, _ = prepared
    preview["items"][0]["psychometric"][0]["result"]["leadership"]["raw_score"] = 39
    response = client.post(root + "/review", json={"expected_revision": 1})
    assert response.status_code == 502 and "Fictional private reflection" not in response.text
    preview["items"][0]["psychometric"][0] = row
    preview["fingerprint"][0]["psychometric"][0]["responses"] = row["responses"]
    response = client.post(root + "/review", json={"expected_revision": 1})
    assert response.status_code == 502 and "Fictional private reflection" not in response.text


def test_disabled_runtime_does_not_release(prepared, monkeypatch):
    app, client, root, _, preview, request, calls = prepared
    monkeypatch.setattr(app, "require_psychometric_mode", Mock(side_effect=HTTPException(503, "Unavailable.")))
    response = client.post(root + "/releases/reviewed", json={"expected_revision": 1, "request_id": request, "fingerprint": preview["fingerprint"]})
    assert response.status_code == 503
    assert [name for name, _ in calls] == ["shortlist_capture_preflight"]
    assert all(call.args[0] != "release_shortlist" for call in app.shortlist_rpc.call_args_list)


def test_explicit_guard_denial_is_not_misreported_as_502_or_released(prepared, monkeypatch):
    app, client, root, _, preview, request, _ = prepared
    monkeypatch.setattr(app, "assessment_service_rpc", Mock(side_effect=HTTPException(503, "Unavailable.")))
    response = client.post(root + "/releases/reviewed", json={"expected_revision": 1, "request_id": request, "fingerprint": preview["fingerprint"]})
    assert response.status_code == 503
    assert app.assessment_service_rpc.call_args.args[0] == "shortlist_capture_preflight"
    assert all(call.args[0] != "release_shortlist" for call in app.shortlist_rpc.call_args_list)


def test_service_adapter_preserves_explicit_pt503_but_rejects_malformed_error(cloud_app, monkeypatch):
    monkeypatch.setattr(cloud_app, "candidate_service_headers", lambda: {})
    for payload, expected in (({"code": "PT503"}, 503), ({"code": "unexpected"}, 502)):
        monkeypatch.setattr(cloud_app.httpx, "request", lambda *_args, payload=payload, **_kwargs: httpx.Response(503, json=payload))
        with pytest.raises(HTTPException) as exc:
            cloud_app.assessment_service_rpc("shortlist_capture_preflight", {})
        assert exc.value.status_code == expected


def test_unavailable_pinned_source_rejects_before_attestation(prepared, monkeypatch):
    app, client, root, _, preview, request, calls = prepared
    monkeypatch.setattr(shortlist_capture, "source_template", Mock(side_effect=ValueError("private marker")))
    response = client.post(root + "/releases/reviewed", json={"expected_revision": 1, "request_id": request, "fingerprint": preview["fingerprint"]})
    assert response.status_code == 502 and "private marker" not in response.text
    assert [name for name, _ in calls] == ["shortlist_capture_preflight"]
    assert all(call.args[0] != "release_shortlist" for call in app.shortlist_rpc.call_args_list)


def test_malformed_numeric_fingerprint_cannot_bypass_review(prepared):
    _, client, root, _, preview, request, calls = prepared
    altered = deepcopy(preview["fingerprint"])
    altered[0]["psychometric"][0]["template_version"] = True
    response = client.post(root + "/releases/reviewed", json={"expected_revision": 1, "request_id": request, "fingerprint": altered})
    assert response.status_code == 409
    assert [name for name, _ in calls] == ["shortlist_capture_preflight"]


def test_reviewed_release_body_is_bounded_before_service_calls(prepared):
    _, client, root, _, _, _, calls = prepared
    response = client.post(root + "/releases/reviewed", content=b" " * 131073,
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 413 and calls == []


def test_label_changed_during_preflight_requires_new_review(prepared):
    app, client, root, _, preview, request, calls = prepared
    preview["items"][0]["label"] = "Changed fictional label"
    response = client.post(root + "/releases/reviewed", json={"expected_revision": 1, "request_id": request, "fingerprint": preview["fingerprint"]})
    assert response.status_code == 409
    assert [name for name, _ in calls] == ["shortlist_capture_preflight"]
    assert all(call.args[0] != "release_shortlist" for call in app.shortlist_rpc.call_args_list)


def test_committed_same_id_replay_uses_saved_snapshot_after_sources_change(prepared):
    app, client, root, _, preview, request, calls = prepared
    earlier = app.shortlist_rpc.side_effect
    receipt = earlier("release_shortlist")
    def rpc(name, *args):
        if name == "get_shortlist_request_result":
            return {"state": "completed", **deepcopy(receipt), "fingerprint": deepcopy(preview["fingerprint"])}
        raise AssertionError("Completed retry must not read changed live records.")
    app.shortlist_rpc.side_effect = rpc
    response = client.post(root + "/releases/reviewed", json={"expected_revision": 1, "request_id": request, "fingerprint": preview["fingerprint"]})
    assert response.status_code == 200 and response.json()["release"]["release_id"] == request
    assert calls == []
    changed = deepcopy(preview["fingerprint"])
    changed[0]["content_sha256"] = "1" * 64
    assert client.post(root + "/releases/reviewed", json={"expected_revision": 1, "request_id": request, "fingerprint": changed}).status_code == 409
    assert calls == []


@pytest.mark.parametrize("failure", ["invalid_response", "lost_response"])
def test_post_commit_failure_recovers_only_verified_same_request(prepared, failure):
    app, client, root, _, preview, request, _ = prepared
    original = app.shortlist_rpc.side_effect
    saved = original("release_shortlist")
    stored = None
    writes = 0
    lookups = 0
    def rpc(name, *args):
        nonlocal stored, writes, lookups
        if name == "get_shortlist_request_result":
            lookups += 1
            return {"state": "not_found"} if stored is None else deepcopy(stored)
        if name == "release_shortlist":
            writes += 1
            stored = {"state": "completed", **deepcopy(saved), "fingerprint": deepcopy(preview["fingerprint"])}
            if failure == "lost_response":
                raise HTTPException(503, "Fictional response lost.")
            changed = deepcopy(saved)
            changed["release"]["items"][0]["note"] = "Invalid response after commit"
            return changed
        return original(name, *args)
    app.shortlist_rpc.side_effect = rpc
    body = {"expected_revision": 1, "request_id": request, "fingerprint": preview["fingerprint"]}
    response = client.post(root + "/releases/reviewed", json=body)
    assert response.status_code == 200
    assert app.ShortlistReceipt.model_validate(response.json()) == app.ShortlistReceipt.model_validate(saved)
    assert response.headers["cache-control"] == "no-store" and writes == 1 and lookups == 2
    assert client.post(root + "/releases/reviewed", json=body).json() == response.json()
    assert writes == 1


@pytest.mark.parametrize("failure", ["unconfirmed", "unauthorized", "expired", "foreign_scope", "fingerprint", "snapshot"])
def test_post_commit_recovery_fails_closed_without_verified_authorized_match(prepared, failure):
    app, client, root, _, preview, request, _ = prepared
    original = app.shortlist_rpc.side_effect
    saved = original("release_shortlist")
    written = False
    def rpc(name, *args):
        nonlocal written
        if name == "get_shortlist_request_result":
            if not written or failure == "unconfirmed":
                return {"state": "not_found"}
            if failure in ("unauthorized", "expired", "foreign_scope"):
                raise HTTPException({"unauthorized": 403, "expired": 401, "foreign_scope": 404}[failure], "Access unavailable.")
            result = {"state": "completed", **deepcopy(saved), "fingerprint": deepcopy(preview["fingerprint"])}
            if failure == "fingerprint":
                result["fingerprint"][0]["content_sha256"] = "1" * 64
            if failure == "snapshot":
                result["release"]["items"][0]["note"] = "Different stored note"
            return result
        if name == "release_shortlist":
            assert not written
            written = True
            raise HTTPException(502, "Fictional response unavailable.")
        return original(name, *args)
    app.shortlist_rpc.side_effect = rpc
    body = {"expected_revision": 1, "request_id": request, "fingerprint": preview["fingerprint"]}
    response = client.post(root + "/releases/reviewed", json=body)
    assert response.status_code == {"unconfirmed": 502, "unauthorized": 403, "expired": 401, "foreign_scope": 404, "fingerprint": 409, "snapshot": 502}[failure]
    assert written and "release" not in response.json()


def test_default_off_remote_mode_retains_explicit_legacy_release(prepared, monkeypatch):
    app, client, root, _, _, request, _ = prepared
    earlier = app.shortlist_rpc.side_effect
    def rpc(name, *args):
        if name == "shortlist_capture_capabilities": return {"interview_enabled": False, "psychometric_enabled": False}
        result = earlier(name, *args)
        if name == "release_shortlist": result["release"]["items"][0].pop("psychometric")
        return result
    app.shortlist_rpc.side_effect = rpc
    monkeypatch.setattr(app, "require_isolated_recruiter_assessment_access", Mock(side_effect=HTTPException(503, "Disabled.")))
    result = client.get(root + "/capabilities")
    assert result.status_code == 200 and result.json() == {"review_mode": "legacy"}
    # The API must not require enhanced service configuration to use the
    # owner-authorized existing release path when both gates are off.
    result = client.post(root + "/releases", json={"expected_revision": 1, "request_id": request})
    assert result.status_code == 200
    assert "psychometric" not in result.json()["release"]["items"][0]
    app.require_isolated_recruiter_assessment_access.assert_not_called()


def test_capability_never_turns_outages_or_invalid_gate_data_into_legacy(prepared, monkeypatch):
    app, client, root, _, _, _, _ = prepared
    app.shortlist_rpc.side_effect = lambda *args: {"interview_enabled": True, "psychometric_enabled": False}
    monkeypatch.setattr(app, "candidate_service_headers", lambda: {})
    monkeypatch.setattr(app, "require_interview_mode", lambda: None)
    assert client.get(root + "/capabilities").json() == {"review_mode": "enhanced"}
    monkeypatch.setattr(app, "require_interview_mode", Mock(side_effect=HTTPException(503, "Unavailable.")))
    assert client.get(root + "/capabilities").json() == {"review_mode": "unavailable"}
    app.shortlist_rpc.side_effect = HTTPException(503, "Service unavailable.")
    assert client.get(root + "/capabilities").status_code == 503
    app.shortlist_rpc.side_effect = lambda *args: {"interview_enabled": 0, "psychometric_enabled": False}
    assert client.get(root + "/capabilities").status_code == 502


def test_guarded_capabilities_keep_history_available_without_downgrading_errors(prepared):
    app, client, root, *_ = prepared
    for interview, psych in ((True, False), (False, True), (True, True)):
        app.shortlist_rpc.side_effect = lambda *_: {
            "interview_enabled": interview, "psychometric_enabled": psych, "guarded_unavailable": True}
        result = client.get(root + "/capabilities")
        assert result.status_code == 200 and result.json() == {"review_mode": "unavailable"}
        assert result.headers["cache-control"] == "no-store"
    malformed = [
        {"interview_enabled": False, "psychometric_enabled": False, "guarded_unavailable": True},
        {"interview_enabled": True, "psychometric_enabled": False, "guarded_unavailable": False},
        {"interview_enabled": True, "psychometric_enabled": False, "guarded_unavailable": 1},
        {"interview_enabled": True, "guarded_unavailable": True},
        {"interview_enabled": True, "psychometric_enabled": False, "guarded_unavailable": True, "extra": 1},
    ]
    for value in malformed:
        app.shortlist_rpc.side_effect = lambda *_, value=value: value
        assert client.get(root + "/capabilities").status_code == 502
    for status in (401, 403, 404, 503):
        app.shortlist_rpc.side_effect = HTTPException(status, "Unavailable.")
        assert client.get(root + "/capabilities").status_code == status


def test_unsupported_pdf_content_fails_before_attestation(prepared, monkeypatch):
    app, client, root, row, preview, request, calls = prepared
    monkeypatch.setattr(app, "require_interview_mode", lambda: None)
    monkeypatch.setattr(app, "require_interview_hunt", lambda *_: None)
    owner = row["owner_id"]
    interview = {"id": str(uuid4()), "candidate_kind": "apply", "candidate_id": row["candidate_id"],
        "status": "completed", "revision": 1, "scheduled_at": "2026-12-27T10:00:00Z", "duration_minutes": 30,
        "interviewer_name": "Fictional interviewer", "notes": "A fictional emoji \U0001f603", "questions": [
            {"id": str(uuid4()), "competency_name": "Skill", "question": "Fictional question?"}],
        "answers": [], "evaluations": [], "framework_revision": 3, "framework": {"competencies": [
            {"name": "Skill", "description": "Fictional definition", "weight": 100}]},
        "framework_approved_at": "2026-12-24T09:00:00Z", "framework_approved_by": owner,
        "created_by": owner, "created_at": "2026-12-24T09:00:00Z", "updated_by": owner, "updated_at": "2026-12-24T10:00:00Z"}
    preview["items"][0]["interviews"] = [interview]
    preview["fingerprint"][0]["interview_captured"] = True
    preview["fingerprint"][0]["interviews"] = [{"id": interview["id"], "revision": 1}]
    response = client.post(root + "/releases/reviewed", json={"expected_revision": 1, "request_id": request, "fingerprint": preview["fingerprint"]})
    assert response.status_code == 422
    assert [name for name, _ in calls] == ["shortlist_capture_preflight"]
    assert all(call.args[0] != "release_shortlist" for call in app.shortlist_rpc.call_args_list)
