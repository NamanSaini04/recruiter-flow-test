"""Fictional-only tests for advisory assessment and candidate capabilities."""
import asyncio
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psychometric

OWNER, CLIENT, JOB, CANDIDATE, TEMPLATE, ASSIGNMENT, REQUEST = [str(uuid4()) for _ in range(7)]
CAP = "A" * 43


def demo_spec(kind="integrated"):
    return psychometric.source_template("foundation", kind, "fictional-demo-v1")


def presentation(spec):
    result = []
    for item in spec["items"]:
        row = {"id": item["id"], "part": item["part"], "stem": item["stem"]}
        if item["part"] == "A":
            row["options"] = [{"id": o["id"], "text": o["text"]} for o in reversed(item["options"])]
        result.append(row)
    return list(reversed(result))


def answers(spec):
    return [{"item_id": item["id"], "value": item["options"][0]["id"] if item["part"] == "A" else 3 if item["part"] == "B" else "Fictional reflection."} for item in spec["items"]]


def metadata(**changes):
    return {"id": ASSIGNMENT, "status": "pending", "candidate_kind": "apply", "candidate_id": CANDIDATE,
            "template_id": TEMPLATE, "template_version": 1, "template_kind": "integrated", "layer": "foundation", "source_version": "fictional-demo-v1", "response_version": 0,
            "link_revision": 0, **changes}


def context(**changes):
    spec = demo_spec()
    return {"id": ASSIGNMENT, "status": "pending", "response_version": 0, "candidate_kind": "apply",
            "presentation": presentation(spec), "spec": spec, **changes}


@pytest.fixture
def api(cloud_app, monkeypatch):
    monkeypatch.setattr(cloud_app, "require_psychometric_mode", lambda: None)
    monkeypatch.setattr(cloud_app, "require_owned_application_job", lambda *args: ({}, "fictional-auth"))
    monkeypatch.setenv("HUNT_ENABLED", "true")
    monkeypatch.setattr(cloud_app._psychometric_limiter, "retry_after", lambda *args: 0)
    return cloud_app


def candidate():
    return SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))


def credentials():
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=CAP)


def test_fictional_result_is_explicitly_unvalidated_and_computed_from_responses():
    spec = demo_spec()
    result = psychometric.score_responses(spec, answers(spec))
    assert result["source_version"] == "fictional-demo-v1"
    assert result["validity"] == "Fictional demonstration only; not validated; not for hiring"
    assert result["leadership"]["raw_score"] == sum(item["options"][0]["score"] for item in spec["items"] if item["part"] == "A")
    assert result["saboteur"]["no_dominant_pattern"] is True
    assert result["saboteur"]["top_patterns"] == []
    assert result["saboteur"]["confidence"] == "Indicative"


def test_ties_are_not_automatically_interpreted_and_reflection_does_not_change_score():
    spec = demo_spec()
    values = answers(spec)
    for value in values:
        if "-B" in value["item_id"]:
            value["value"] = 5
    first = psychometric.score_responses(spec, values)
    assert first["saboteur"]["ties_unresolved"] is True
    assert first["saboteur"]["top_patterns"] == []
    altered = deepcopy(values)
    next(x for x in altered if "-C" in x["item_id"])["value"] = "Different fictional response."
    assert psychometric.score_responses(spec, altered) == first


def test_source_registry_retains_old_version_when_current_changes(monkeypatch):
    previous = demo_spec()
    monkeypatch.setitem(psychometric.SOURCES, "fictional-future-v2", deepcopy(psychometric.SOURCES["fictional-demo-v1"]))
    monkeypatch.setattr(psychometric, "CURRENT_SOURCE_VERSION", "fictional-future-v2")
    assert psychometric.source_template("foundation", "integrated", "fictional-demo-v1") == previous
    assert psychometric.source_template("foundation", "integrated")["source_version"] == "fictional-future-v2"
    with pytest.raises(ValueError):
        psychometric.source_template("foundation", "integrated", "nonexistent-source")


def test_projection_has_no_hidden_keys_and_rejects_source_or_projection_tampering():
    spec = demo_spec()
    safe = psychometric.validate_presentation(spec, presentation(spec))
    assert all("score" not in str(item) and "pattern" not in item and "dimension" not in item for item in safe)
    bad = deepcopy(safe)
    next(item for item in bad if item["part"] == "A")["options"][0]["score"] = 4
    with pytest.raises(ValueError):
        psychometric.validate_presentation(spec, bad)
    altered = deepcopy(spec)
    next(item for item in altered["items"] if item["part"] == "A")["options"][0]["score"] = 9
    with pytest.raises(ValueError):
        psychometric.validate_source_template(altered)


def test_responses_reject_missing_duplicate_wrong_option_boolean_and_blank_reflection():
    spec = demo_spec()
    valid = answers(spec)
    for bad in (valid[:-1], valid + [valid[0]], [{**valid[0], "value": "Z"}] + valid[1:]):
        with pytest.raises(ValueError): psychometric.validate_responses(spec, bad)
    bad = deepcopy(valid); next(x for x in bad if "-B" in x["item_id"])["value"] = True
    with pytest.raises(ValueError): psychometric.validate_responses(spec, bad)
    bad = deepcopy(valid); next(x for x in bad if "-C" in x["item_id"])["value"] = " "
    with pytest.raises(ValueError): psychometric.validate_responses(spec, bad)


def test_candidate_view_returns_only_allowlist_and_never_keys(api, monkeypatch):
    monkeypatch.setattr(api, "assessment_service_rpc", lambda *args: context())
    result = api.psychometric_candidate_view(candidate(), Response(), credentials())
    assert set(result) == {"assignment_id", "status", "response_version", "source_kind", "items"}
    assert result["source_kind"] == "fictional_demo"
    assert result["items"] == presentation(demo_spec())
    for item in result["items"]:
        assert "pattern" not in item and "dimension" not in item and "score" not in str(item)
    monkeypatch.setattr(api, "assessment_service_rpc", lambda *args: context(status="completed", response_version=1))
    assert "items" not in api.psychometric_candidate_view(candidate(), Response(), credentials())


def test_submit_recomputes_from_private_snapshot_and_allows_same_request_replay(api, monkeypatch):
    ctx = context()
    calls = []
    def service(name, payload):
        calls.append((name, payload))
        if name == "psych_candidate_context": return ctx
        assert name == "psych_submit"
        return {"id": ASSIGNMENT, "status": "completed", "response_version": 1}
    monkeypatch.setattr(api, "assessment_service_rpc", service)
    req = api.PsychSubmitInput.model_validate({"request_id": REQUEST, "expected_version": 0, "responses": answers(demo_spec())})
    out = api.psychometric_candidate_submit(req, candidate(), Response(), credentials())
    assert out == {"assignment_id": ASSIGNMENT, "status": "completed", "response_version": 1}
    payload = calls[-1][1]
    assert CAP not in str(payload) and payload["p_result"] == psychometric.score_responses(demo_spec(), answers(demo_spec()))
    ctx["status"] = "completed"; ctx["response_version"] = 1
    assert api.psychometric_candidate_submit(req, candidate(), Response(), credentials()) == out
    assert calls[-1][1]["p_request_id"] == REQUEST
    with pytest.raises(ValidationError):
        api.PsychSubmitInput.model_validate({"request_id": REQUEST, "expected_version": 0, "responses": answers(demo_spec()), "result": {}})


def test_stale_submission_and_hunt_disabled_do_not_mutate(api, monkeypatch):
    ctx = context(response_version=1)
    calls = []
    monkeypatch.setattr(api, "assessment_service_rpc", lambda name, payload: calls.append(name) or ctx)
    req = api.PsychSubmitInput.model_validate({"request_id": REQUEST, "expected_version": 0, "responses": answers(demo_spec())})
    with pytest.raises(HTTPException) as err: api.psychometric_candidate_submit(req, candidate(), Response(), credentials())
    assert err.value.status_code == 409 and calls == ["psych_candidate_context"]
    ctx["candidate_kind"] = "hunt"
    monkeypatch.setenv("HUNT_ENABLED", "false")
    with pytest.raises(HTTPException) as err: api.psychometric_candidate_submit(req, candidate(), Response(), credentials())
    assert err.value.status_code == 503 and calls == ["psych_candidate_context", "psych_candidate_context"]


def test_results_reject_modified_score_and_unknown_source(api):
    result = psychometric.score_responses(demo_spec(), answers(demo_spec()))
    assert api._psych_validated_result(result) == result
    bad = deepcopy(result); bad["leadership"]["core_index"] = 100
    with pytest.raises(HTTPException) as err: api._psych_validated_result(bad)
    assert err.value.status_code == 502
    bad = deepcopy(result); bad["source_version"] = "other"
    with pytest.raises(HTTPException): api._psych_validated_result(bad)


def test_disabled_gate_and_bad_capability_fail_closed(cloud_app, monkeypatch):
    monkeypatch.delenv("PSYCHOMETRIC_DEV_ENABLED", raising=False)
    monkeypatch.setattr(cloud_app, "require_isolated_recruiter_assessment_access", lambda: None)
    with pytest.raises(HTTPException) as err: cloud_app.require_psychometric_mode()
    assert err.value.status_code == 503
    with pytest.raises(HTTPException) as err: cloud_app._psych_candidate_capability(HTTPAuthorizationCredentials(scheme="Bearer", credentials="bad"), candidate())
    assert err.value.status_code == 401


def test_rotate_and_revoke_check_both_link_revision_and_response_version(api, monkeypatch):
    calls = []
    def rpc(name, client_id, job_id, user, extra=None):
        calls.append((name, extra))
        if name == "psych_get_assignment": return metadata(response_version=2, link_revision=7, status="completed")
        assert extra["p_expected_revision"] == 7 and extra["p_expected_response_version"] == 2
        return metadata(response_version=2, link_revision=8, status="pending" if name == "psych_rotate_capability" else "revoked")
    monkeypatch.setattr(api, "_psych_owner_rpc", rpc)
    monkeypatch.setattr(api, "_psych_owner_service_rpc", rpc)
    data = api.PsychLinkRevision(expected_revision=7, expected_response_version=2)
    rotated = api.psychometric_rotate(api.UUID(CLIENT), api.UUID(JOB), api.UUID(ASSIGNMENT), data, Response(), (OWNER, "fictional-auth"))
    assert rotated["assignment"]["link_revision"] == 8 and len(rotated["capability"]) == 43
    revoked = api.psychometric_revoke(api.UUID(CLIENT), api.UUID(JOB), api.UUID(ASSIGNMENT), data, Response(), (OWNER, "fictional-auth"))
    assert revoked["assignment"]["status"] == "revoked" and "capability" not in revoked
    with pytest.raises(HTTPException) as err:
        api.psychometric_rotate(api.UUID(CLIENT), api.UUID(JOB), api.UUID(ASSIGNMENT), api.PsychLinkRevision(expected_revision=6, expected_response_version=2), Response(), (OWNER, "fictional-auth"))
    assert err.value.status_code == 409 and calls[-1][0] == "psych_get_assignment"
    # A completion does not change link_revision. The stale UI must not
    # silently reopen or revoke a completed assessment.
    for action in (api.psychometric_rotate, api.psychometric_revoke):
        with pytest.raises(HTTPException) as err:
            action(api.UUID(CLIENT), api.UUID(JOB), api.UUID(ASSIGNMENT), api.PsychLinkRevision(expected_revision=7, expected_response_version=1), Response(), (OWNER, "fictional-auth"))
        assert err.value.status_code == 409 and calls[-1][0] == "psych_get_assignment"


def test_chunked_body_is_bounded_before_route(api):
    async def run():
        messages = iter([{"type":"http.request", "body":b"x" * 40000, "more_body":True},
                         {"type":"http.request", "body":b"x" * 30000, "more_body":False}])
        sent = []
        async def receive(): return next(messages)
        async def send(msg): sent.append(msg)
        async def downstream(*args): raise AssertionError("Oversized request reached endpoint")
        scope = {"type":"http", "method":"POST", "path":"/psychometric/candidate/submit"}
        await api.HuntSearchBodyLimitMiddleware(downstream)(scope, receive, send)
        return sent
    sent = asyncio.run(run())
    assert sent[0]["status"] == 413


def test_private_source_requires_strict_file_and_directory_permissions(tmp_path, monkeypatch):
    import hashlib
    import os
    fixture = (Path(__file__).resolve().parents[1] / "psychometric_demo_source.json").read_bytes()
    private_dir = tmp_path / "private"
    private_dir.mkdir(mode=0o700)
    private_path = private_dir / (psychometric._PRIVATE_VERSION + ".json")
    private_path.write_bytes(fixture)
    private_path.chmod(0o600)
    monkeypatch.setenv("PSYCHOMETRIC_DEV_ENABLED", "true")
    monkeypatch.setenv("PSYCHOMETRIC_PRIVATE_SOURCE_DIR", str(private_dir))
    monkeypatch.setattr(psychometric, "is_isolated_assessment_runtime", lambda *args: True)
    monkeypatch.setitem(psychometric._PRIVATE_DIGESTS, psychometric._PRIVATE_VERSION, hashlib.sha256(fixture).hexdigest())
    assert psychometric._PRIVATE_VERSION in psychometric._load_sources()
    private_path.chmod(0o644)
    with pytest.raises(RuntimeError, match="private source is unavailable"):
        psychometric._load_sources()
    private_path.chmod(0o600)
    private_dir.chmod(0o755)
    with pytest.raises(RuntimeError, match="private source is unavailable"):
        psychometric._load_sources()
    private_dir.chmod(0o700)
    target = private_dir / "target.json"
    private_path.rename(target)
    os.symlink(target, private_path)
    with pytest.raises(RuntimeError, match="private source is unavailable"):
        psychometric._load_sources()


def test_owner_history_validates_versions_and_returns_sanitized_question_text(api, monkeypatch):
    spec = demo_spec(); values = answers(spec)
    result = psychometric.score_responses(spec, values)
    current = metadata(status="completed", response_version=1)
    history = {"assignment": current, "versions": [{"version": 1, "responses": values, "result": result, "submitted_at": "2026-12-24T00:00:00Z"}],
               "events": [{"action": "submitted", "actor_id": None, "created_at": "2026-12-24T00:00:00Z"}]}
    monkeypatch.setattr(api, "_psych_owner_rpc", lambda name, *args: current if name == "psych_get_assignment" else history)
    out = api.psychometric_history(api.UUID(CLIENT), api.UUID(JOB), api.UUID(ASSIGNMENT), Response(), (OWNER, "fictional-auth"))
    assert out["versions"][0]["result"] == result and len(out["items"]) == 23
    assert all("pattern" not in item and "dimension" not in item and "score" not in str(item) for item in out["items"])
    history["versions"][0]["responses"][0]["value"] = "wrong"
    with pytest.raises(HTTPException) as err:
        api.psychometric_history(api.UUID(CLIENT), api.UUID(JOB), api.UUID(ASSIGNMENT), Response(), (OWNER, "fictional-auth"))
    assert err.value.status_code == 502


def test_template_creation_uses_service_only_and_server_source_keys(api, monkeypatch):
    monkeypatch.setattr(api, "verified_assessment_session_id", lambda *args: api.UUID(REQUEST))
    calls = []
    def service(name, payload):
        calls.append((name,payload))
        return {"id": TEMPLATE, "kind": "leadership", "version": 1, "label": "Fictional demo", "spec": payload["p_spec"]}
    monkeypatch.setattr(api, "assessment_service_rpc", service)
    data = api.PsychTemplateInput(template_id=TEMPLATE, expected_version=0, kind="leadership", label="Fictional demo", layer="foundation")
    result = api.psychometric_save_template(api.UUID(CLIENT), api.UUID(JOB), data, Response(), (OWNER, "fictional-auth"))
    assert result["source_kind"] == "fictional_demo" and "spec" not in result
    assert calls[0][0] == "psych_save_template" and calls[0][1]["p_spec"] == demo_spec("leadership")
    with pytest.raises(ValidationError):
        api.PsychTemplateInput.model_validate({"template_id": TEMPLATE, "expected_version": 0, "kind": "leadership", "label": "Fictional demo", "layer": "foundation", "spec": {}})


def test_private_registry_loads_every_retained_version_and_rejects_missing_selection(tmp_path, monkeypatch):
    import hashlib
    source = (Path(__file__).resolve().parents[1] / "psychometric_demo_source.json").read_bytes()
    directory = tmp_path / "private"
    directory.mkdir(mode=0o700)
    for version in ("fictional-a-v1", "fictional-b-v2"):
        path = directory / (version + ".json")
        path.write_bytes(source); path.chmod(0o600)
        monkeypatch.setitem(psychometric._PRIVATE_DIGESTS, version, hashlib.sha256(source).hexdigest())
    monkeypatch.setenv("PSYCHOMETRIC_DEV_ENABLED", "true")
    monkeypatch.setenv("PSYCHOMETRIC_PRIVATE_SOURCE_DIR", str(directory))
    monkeypatch.setenv("PSYCHOMETRIC_PRIVATE_SOURCE_VERSION", "fictional-b-v2")
    monkeypatch.setattr(psychometric, "is_isolated_assessment_runtime", lambda *args: True)
    sources = psychometric._load_sources()
    assert {"fictional-a-v1", "fictional-b-v2"}.issubset(sources)
    (directory / "fictional-b-v2.json").unlink()
    with pytest.raises(RuntimeError, match="private source is unavailable"):
        psychometric._load_sources()


def test_template_list_is_metadata_only_and_rejects_unregistered_source(api, monkeypatch):
    row = {"id": TEMPLATE, "kind": "integrated", "version": 1, "label": "Fictional demo", "layer": "foundation", "source_version": "fictional-demo-v1"}
    monkeypatch.setattr(api, "_psych_owner_rpc", lambda *args: {"templates": [row]})
    out = api.psychometric_list_templates(api.UUID(CLIENT), api.UUID(JOB), Response(), (OWNER, "fictional-auth"))
    assert out["templates"][0]["source_kind"] == "fictional_demo"
    assert "spec" not in out["templates"][0]
    row["source_version"] = "unregistered"
    with pytest.raises(HTTPException) as err:
        api.psychometric_list_templates(api.UUID(CLIENT), api.UUID(JOB), Response(), (OWNER, "fictional-auth"))
    assert err.value.status_code == 502


def test_result_layer_and_kind_must_match_frozen_assignment(api, monkeypatch):
    current = metadata(status="completed", response_version=1)
    result = psychometric.score_responses(demo_spec(), answers(demo_spec()))
    upstream = {"assignments": [{**current, "latest_result": result}]}
    monkeypatch.setattr(api, "_psych_owner_rpc", lambda *args: upstream)
    out = api.psychometric_list_assignments(api.UUID(CLIENT), api.UUID(JOB), Response(), "apply", api.UUID(CANDIDATE), (OWNER, "fictional-auth"))
    assert out["assignments"][0]["latest_result"] == result
    for layer, kind in (("management", "integrated"), ("foundation", "leadership")):
        spec = psychometric.source_template(layer, kind, "fictional-demo-v1")
        upstream["assignments"][0]["latest_result"] = psychometric.score_responses(spec, answers(spec))
        with pytest.raises(HTTPException) as err:
            api.psychometric_list_assignments(api.UUID(CLIENT), api.UUID(JOB), Response(), "apply", api.UUID(CANDIDATE), (OWNER, "fictional-auth"))
        assert err.value.status_code == 502


def test_capability_issuance_uses_verified_owner_service_rpc(api, monkeypatch):
    monkeypatch.setattr(api, "verified_assessment_session_id", lambda *args: api.UUID(REQUEST))
    calls = []
    monkeypatch.setattr(api, "assessment_service_rpc", lambda name, payload: calls.append((name, payload)) or {"ok": True})
    assert api._psych_owner_service_rpc("psych_assign", api.UUID(CLIENT), api.UUID(JOB), (OWNER, "fictional-auth"), {"p_assignment_id": ASSIGNMENT}) == {"ok": True}
    assert calls == [("psych_assign", {"p_client_id": CLIENT, "p_job_id": JOB, "p_actor_id": OWNER, "p_session_id": REQUEST, "p_assignment_id": ASSIGNMENT})]
