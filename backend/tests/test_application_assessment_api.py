from copy import deepcopy
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient


OWNER, CLIENT, JOB, APP, ASSESSMENT = [
    str(uuid4()) for _ in range(5)
]

TOKEN = "synthetic-recruiter-token"

URL = (
    f"/clients/{CLIENT}/jobs/{JOB}"
    f"/applications/{APP}/assessment"
)

FRAMEWORK = {
    "competencies": [
        {
            "name": "Python",
            "description": "Python data analysis",
            "weight": 60,
        },
        {
            "name": "SQL",
            "description": "Database analysis",
            "weight": 40,
        },
    ]
}

QUESTIONNAIRE = {
    "questions": [
        {
            "competency_name": "Python",
            "question": "Describe your Python experience.",
            "evaluation_guidance": "Look for relevant examples.",
        },
        {
            "competency_name": "SQL",
            "question": "Describe your SQL experience.",
            "evaluation_guidance": "Look for querying experience.",
        },
    ]
}

CONTEXT = {
    "application_id": APP,
    "job_id": JOB,
    "competency_revision": 1,
    "screening_revision": 4,
    "competency_framework": FRAMEWORK,
    "screening_questionnaire": QUESTIONNAIRE,
    "captured_at": "2026-12-22T10:00:00Z",
}

RECORD = {
    "assessment_id": ASSESSMENT,
    "application_id": APP,
    "job_id": JOB,
    "competency_revision": 1,
    "screening_revision": 4,
    "model_id": "test-model",
    "rubric_version": "v1",
    "assessment_result": {
        "competencies": [
            {
                "competency_name": "Python",
                "score": 80,
                "rationale": "Relevant Python evidence.",
                "evidence": [
                    {
                        "source": "screening",
                        "question_id": 1,
                        "quote": "Used Python to analyse data.",
                    }
                ],
                "missing_evidence": [],
            },
            {
                "competency_name": "SQL",
                "score": 70,
                "rationale": "Relevant SQL evidence.",
                "evidence": [
                    {
                        "source": "screening",
                        "question_id": 2,
                        "quote": "Used SQL joins.",
                    }
                ],
                "missing_evidence": [],
            },
        ]
    },
    "overall_score": 76,
    "coverage": 100,
    "cv_text_available": True,
    "generated_by": OWNER,
    "generated_at": "2026-12-22T11:00:00Z",
}


@pytest.fixture
def assessment_api(cloud_app, monkeypatch):

    state = {
        "rows": [deepcopy(RECORD)],
    }

    monkeypatch.setitem(
        cloud_app.app.dependency_overrides,
        cloud_app.identity,
        lambda: (OWNER, TOKEN),
    )

    def fake_owned_job(client_id, job_id, user):
        assert str(client_id) == CLIENT
        assert str(job_id) == JOB
        assert user == (OWNER, TOKEN)

        return {
            "id": JOB,
            "screening_revision": 4,
        }, TOKEN

    def fake_cloud(method, path, token=None, **kwargs):

        assert method == "POST"
        assert token == TOKEN

        assert kwargs["json"] == {
            "p_client_id": CLIENT,
            "p_job_id": JOB,
            "p_application_id": APP,
        }

        if path == (
            "/rest/v1/rpc/"
            "get_latest_application_assessment"
        ):
            return state["rows"]

        if path == (
            "/rest/v1/rpc/"
            "get_application_assessment_context"
        ):
            return [deepcopy(CONTEXT)]

        raise AssertionError(f"Unexpected RPC: {path}")

    monkeypatch.setattr(
        cloud_app,
        "require_owned_application_job",
        fake_owned_job,
    )

    monkeypatch.setattr(
        cloud_app,
        "cloud",
        fake_cloud,
    )

    with TestClient(cloud_app.app) as client:
        yield client, state


def test_get_saved_assessment(assessment_api):

    client, state = assessment_api

    response = client.get(URL)

    assert response.status_code == 200, response.text

    result = response.json()["assessment"]

    assert result["assessment_id"] == ASSESSMENT
    assert result["application_id"] == APP
    assert result["overall_score"] == 76
    assert result["coverage"] == 100

    assert response.headers["cache-control"] == "no-store"


def test_application_without_assessment(assessment_api):

    client, state = assessment_api

    state["rows"] = []

    response = client.get(URL)

    assert response.status_code == 200
    assert response.json() == {"assessment": None}
    assert response.headers["cache-control"] == "no-store"


def test_incomplete_assessment(assessment_api):

    client, state = assessment_api

    record = state["rows"][0]

    sql = record["assessment_result"]["competencies"][1]

    sql["score"] = None
    sql["evidence"] = []
    sql["missing_evidence"] = ["Specific SQL example."]

    record["overall_score"] = None
    record["coverage"] = 60

    response = client.get(URL)

    assert response.status_code == 200

    result = response.json()["assessment"]

    assert result["overall_score"] is None
    assert result["coverage"] == 60


@pytest.mark.parametrize(
    "field,value",
    [
        ("application_id", str(uuid4())),
        ("job_id", str(uuid4())),
        ("generated_by", str(uuid4())),
        ("screening_revision", 999),
        ("competency_revision", 999),
        ("overall_score", 99),
        ("coverage", 50),
        ("coverage", True),
    ],
)
def test_invalid_assessment_metadata(
    assessment_api, field, value
):

    client, state = assessment_api

    state["rows"][0][field] = value

    response = client.get(URL)

    assert response.status_code == 502


def test_invalid_rpc_response(assessment_api):

    client, state = assessment_api

    state["rows"] = {"unexpected": "response"}

    response = client.get(URL)

    assert response.status_code == 502


def test_anonymous_access_denied(cloud_app):

    with TestClient(cloud_app.app) as client:
        response = client.get(URL)

    assert response.status_code == 401

@pytest.mark.parametrize(
    "status,expected_detail",
    [
        (401, "Authentication required."),
        (404, "Application unavailable."),
        (409, "Assessment context unavailable."),
        (422, "Invalid application identifiers."),
    ],
)
def test_assessment_rpc_error_mapping(
    cloud_app,
    monkeypatch,
    status,
    expected_detail,
):
    import httpx
    from fastapi import HTTPException

    def fake_request(method, url, **kwargs):

        return httpx.Response(
            status,
            json={
                "code": f"PT{status}",
                "message": "Internal database information.",
            },
        )

    monkeypatch.setattr(httpx, "request", fake_request)

    with pytest.raises(HTTPException) as exc:

        cloud_app.cloud(
            "POST",
            "/rest/v1/rpc/get_latest_application_assessment",
            TOKEN,
            json={
                "p_client_id": CLIENT,
                "p_job_id": JOB,
                "p_application_id": APP,
            },
        )

    assert exc.value.status_code == status
    assert exc.value.detail == expected_detail


@pytest.mark.parametrize(
    "body",
    [
        b"Invalid JSON",
        b"[]",
        b'{"code":"PT404"}',
        b'{"message":"Internal database information."}',
    ],
)
def test_malformed_assessment_rpc_error(
    cloud_app,
    monkeypatch,
    body,
):
    import httpx
    from fastapi import HTTPException

    def fake_request(method, url, **kwargs):

        return httpx.Response(
            409,
            content=body,
        )

    monkeypatch.setattr(httpx, "request", fake_request)

    with pytest.raises(HTTPException) as exc:

        cloud_app.cloud(
            "POST",
            "/rest/v1/rpc/get_latest_application_assessment",
            TOKEN,
            json={
                "p_client_id": CLIENT,
                "p_job_id": JOB,
                "p_application_id": APP,
            },
        )

    assert exc.value.status_code == 502
    assert (
        exc.value.detail
        == "Invalid assessment service response."
    )

@pytest.fixture
def generation_api(cloud_app, monkeypatch):
    # Exercise the mocked persistence/recovery contract beneath the privacy
    # stop. Separate tests assert the real guard before any reservation.
    monkeypatch.setattr(cloud_app, "require_candidate_generation_privacy", lambda: None)

    import httpx
    import jwt
    import time

    from uuid import UUID
    from fastapi import HTTPException

    session_id = str(uuid4())

    token = jwt.encode(
        {
            "sub": OWNER,
            "role": "authenticated",
            "session_id": session_id,
            "exp": int(time.time()) + 3600,
        },
        "synthetic-test-signing-key-for-unit-tests-only",
        algorithm="HS256",
    )

    pdf = b"%PDF-1.4\nSynthetic CV\n%%EOF"

    answers = [
        {
            "question_id": 1,
            "answer": "Used Python to analyse data.",
        },
        {
            "question_id": 2,
            "answer": "Used SQL joins.",
        },
    ]

    state = {
        "mode": "success",
        "calls": [],
        "cv_text": "Synthetic Python and SQL experience.",
    }

    monkeypatch.setenv(
        "CANDIDATE_ASSESSMENT_AI_ENABLED",
        "true",
    )

    monkeypatch.setenv(
        "CANDIDATE_ASSESSMENT_DEMO_APPLICATION_ID",
        APP,
    )

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")

    monkeypatch.setattr(
        cloud_app,
        "BASE",
        "http://127.0.0.1:54321",
    )

    monkeypatch.setitem(
        cloud_app.app.dependency_overrides,
        cloud_app.identity,
        lambda: (OWNER, token),
    )

    def fake_owned_job(client_id, job_id, user):

        assert str(client_id) == CLIENT
        assert str(job_id) == JOB
        assert user == (OWNER, token)

        return {"screening_revision": 4}, token

    def fake_rate_limit(user, operation):

        assert operation == "assessment"

        if state["mode"] == "rate_limited":
            raise HTTPException(429, "Too many requests.")

    def fake_cloud(method, path, token=None, **kwargs):

        if path == "/rest/v1/rpc/get_application_assessment_context":

            state["calls"].append("context")

            return [deepcopy(CONTEXT)]

        if path == "/rest/v1/talent_applications":

            state["calls"].append("application")

            if state["mode"] == "missing":
                return []

            submitted_answers = deepcopy(answers)

            if state["mode"] == "invalid_answers":
                submitted_answers[1]["question_id"] = 1

            return [
                {
                    "id": APP,
                    "job_id": JOB,
                    "answers": submitted_answers,
                    "screening_revision": 4,
                    "cv_object_path": f"{APP}/cv.pdf",
                    "cv_size_bytes": len(pdf),
                }
            ]

        if path == "/auth/v1/user":

            state["calls"].append("reauth")

            if state["mode"] == "expired":
                raise HTTPException(401, "Session expired.")

            return {"id": OWNER}

        raise AssertionError(f"Unexpected request: {path}")

    def fake_download(
        base, headers, application_id, expected_size
    ):

        state["calls"].append("download")

        assert str(application_id) == APP
        assert expected_size == len(pdf)

        return pdf

    def fake_extract(data):

        state["calls"].append("extract")

        assert data == pdf

        return {
            "status": (
                "available"
                if state["cv_text"] is not None
                else "unavailable"
            ),
            "text": state["cv_text"],
        }

    def fake_generate(
        framework, questionnaire, candidate_answers, cv_text
    ):

        state["calls"].append("generate")

        assert len(framework.competencies) == 2
        assert len(questionnaire.questions) == 2
        assert len(candidate_answers) == 2
        assert cv_text == state["cv_text"]

        result = deepcopy(RECORD["assessment_result"])

        if state["mode"] == "invalid_evidence":

            result["competencies"][0]["evidence"][0][
                "quote"
            ] = "Invented candidate evidence."

        return cloud_app.CandidateAssessmentResult.model_validate(
            result
        )

    def fake_save(method, url, **kwargs):

        state["calls"].append("save")

        assert method == "POST"

        assert url.endswith(
            "/rest/v1/rpc/save_application_assessment"
        )

        assert kwargs["headers"]["apikey"] == "sb_secret_test"

        payload = kwargs["json"]

        UUID(payload["p_assessment_id"])

        assert payload["p_application_id"] == APP
        assert payload["p_client_id"] == CLIENT
        assert payload["p_job_id"] == JOB
        assert payload["p_recruiter_id"] == OWNER
        assert payload["p_session_id"] == session_id
        assert payload["p_expected_competency_revision"] == 1
        assert payload["p_expected_screening_revision"] == 4
        assert payload["p_model_id"] == "test-model"

        assert "overall_score" not in payload
        assert "coverage" not in payload

        assert "reauth" in state["calls"][
            state["calls"].index("generate") + 1:
        ]

        if state["mode"] == "revoked_at_save":

            return httpx.Response(
                401,
                json={"code": "PT401"},
            )

        return httpx.Response(
            200,
            json=[
                {
                    "id": payload["p_assessment_id"],
                    "application_id": APP,
                    "generated_by": OWNER,
                    "model_id": payload["p_model_id"],
                    "rubric_version": payload["p_rubric_version"],
                    "assessment_result": payload["p_assessment_result"],
                    "overall_score": 76,
                    "coverage": 100,
                    "cv_text_available": payload[
                        "p_cv_text_available"
                    ],
                    "generated_at": "2026-12-22T11:00:00Z",
                }
            ],
        )

    monkeypatch.setattr(
        cloud_app,
        "require_owned_application_job",
        fake_owned_job,
    )

    monkeypatch.setattr(
        cloud_app,
        "enforce_ai_generation_rate_limit",
        fake_rate_limit,
    )

    monkeypatch.setattr(cloud_app, "cloud", fake_cloud)

    monkeypatch.setattr(
        cloud_app,
        "candidate_service_headers",
        lambda: {"apikey": "sb_secret_test"},
    )

    monkeypatch.setattr(
        cloud_app,
        "download_candidate_cv",
        fake_download,
    )

    monkeypatch.setattr(
        cloud_app,
        "extract_candidate_cv_text",
        fake_extract,
        raising=False,
    )

    monkeypatch.setattr(
        cloud_app,
        "generate_candidate_assessment",
        fake_generate,
        raising=False,
    )

    monkeypatch.setattr(httpx, "request", fake_save)

    with TestClient(cloud_app.app) as client:
        yield client, state, cloud_app

def test_generate_and_save_assessment(generation_api):

    client, state, _ = generation_api

    response = client.post(URL, json={})

    assert response.status_code == 201, response.text

    result = response.json()["assessment"]

    assert result["application_id"] == APP
    assert result["overall_score"] == 76
    assert result["coverage"] == 100
    assert result["cv_text_available"] is True

    assert response.headers["cache-control"] == "no-store"

    assert state["calls"].count("generate") == 1
    assert state["calls"].count("save") == 1


@pytest.mark.parametrize(
    "mode,expected_status",
    [
        ("missing", 404),
        ("invalid_answers", 502),
        ("invalid_evidence", 502),
        ("expired", 401),
        ("rate_limited", 429),
    ],
)
def test_generation_failure_never_saves(
    generation_api, mode, expected_status
):

    client, state, _ = generation_api

    state["mode"] = mode

    response = client.post(URL, json={})

    assert response.status_code == expected_status
    assert "save" not in state["calls"]

    if mode in (
        "missing",
        "invalid_answers",
        "rate_limited",
    ):
        assert "generate" not in state["calls"]


@pytest.mark.parametrize(
    "configuration",
    [
        "disabled",
        "not_allowlisted",
        "remote_database",
    ],
)
def test_generation_configuration_guard(
    generation_api, monkeypatch, configuration
):

    client, state, module = generation_api

    if configuration == "disabled":

        monkeypatch.setenv(
            "CANDIDATE_ASSESSMENT_AI_ENABLED",
            "false",
        )

    elif configuration == "not_allowlisted":

        monkeypatch.setenv(
            "CANDIDATE_ASSESSMENT_DEMO_APPLICATION_ID",
            str(uuid4()),
        )

    else:

        monkeypatch.setattr(
            module,
            "BASE",
            "https://example.com",
        )

    response = client.post(URL, json={})

    assert response.status_code == 503

    assert "generate" not in state["calls"]
    assert "save" not in state["calls"]


def test_generate_without_readable_cv(generation_api):

    client, state, _ = generation_api

    state["cv_text"] = None

    response = client.post(URL, json={})

    assert response.status_code == 201

    result = response.json()["assessment"]

    assert result["cv_text_available"] is False
    assert result["overall_score"] == 76


def test_client_cannot_supply_assessment_score(generation_api):

    client, state, _ = generation_api

    response = client.post(
        URL,
        json={"overall_score": 100},
    )

    assert response.status_code == 422

    assert "generate" not in state["calls"]
    assert "save" not in state["calls"]


def test_session_revoked_before_save(generation_api):

    client, state, _ = generation_api

    state["mode"] = "revoked_at_save"

    response = client.post(URL, json={})

    assert response.status_code == 401


def test_anonymous_assessment_generation(cloud_app):

    with TestClient(cloud_app.app) as client:

        response = client.post(URL, json={})

    assert response.status_code == 401


@pytest.mark.parametrize(
    "status,body,expected_status",
    [
        (404, b'{"code":"PT404"}', 404),
        (409, b'{"code":"PT409"}', 409),
        (409, b'{"code":"PT404"}', 502),
        (422, b'{"code":"PT422"}', 502),
        (200, b'[]', 502),
        (200, b'{}', 502),
        (200, b'[{},{}]', 502),
        (200, b'["invalid"]', 502),
        (200, b'Invalid JSON', 502),
    ],
)
def test_assessment_persistence_errors(
    cloud_app,
    monkeypatch,
    status,
    body,
    expected_status,
):
    import httpx
    from fastapi import HTTPException

    def fake_request(method, url, **kwargs):

        return httpx.Response(
            status,
            content=body,
        )

    monkeypatch.setattr(
        httpx,
        "request",
        fake_request,
    )

    with pytest.raises(HTTPException) as exc:

        cloud_app.save_generated_application_assessment(
            {"apikey": "synthetic-test-key"},
            {},
        )

    assert exc.value.status_code == expected_status


def test_assessment_persistence_timeout(
    cloud_app,
    monkeypatch,
):
    import httpx
    from fastapi import HTTPException

    def fake_request(method, url, **kwargs):

        raise httpx.ReadTimeout(
            "Simulated persistence timeout"
        )

    monkeypatch.setattr(
        httpx,
        "request",
        fake_request,
    )

    with pytest.raises(HTTPException) as exc:

        cloud_app.save_generated_application_assessment(
            {"apikey": "synthetic-test-key"},
            {},
        )

    assert exc.value.status_code == 503

    assert "could not be confirmed" in exc.value.detail

def test_real_assessment_rate_limit(
    cloud_app,
    monkeypatch,
):
    from fastapi import HTTPException

    clock = [100.0]

    limiter = cloud_app._AIGenerationRateLimiter(
        clock=lambda: clock[0]
    )

    monkeypatch.setattr(
        cloud_app,
        "_ai_generation_rate_limiter",
        limiter,
    )

    user = (OWNER, TOKEN)

    for _ in range(5):

        cloud_app.enforce_ai_generation_rate_limit(
            user,
            "assessment",
        )

    with pytest.raises(HTTPException) as exc:

        cloud_app.enforce_ai_generation_rate_limit(
            user,
            "assessment",
        )

    assert exc.value.status_code == 429
    assert exc.value.headers["Retry-After"] == "60"

    clock[0] += 60

    cloud_app.enforce_ai_generation_rate_limit(
        user,
        "assessment",
    )


def test_assessment_combined_rate_limit(cloud_app):

    limiter = cloud_app._AIGenerationRateLimiter(
        clock=lambda: 100.0
    )

    for _ in range(5):
        assert limiter.retry_after(OWNER, "assessment") == 0

    for _ in range(5):
        assert limiter.retry_after(OWNER, "screening") == 0

    assert limiter.retry_after(OWNER, "jd") == 60

    other_owner = str(uuid4())

    assert limiter.retry_after(
        other_owner, "assessment"
    ) == 0


@pytest.mark.parametrize("scenario", ["unchanged", "changed_answers", "changed_answer_whitespace", "changed_pdf", "missing_source"])
def test_isolated_apply_rechecks_original_sources_before_saving(generation_api, monkeypatch, scenario):
    client, state, module = generation_api
    monkeypatch.setattr(module, "require_recruiter_assessment_mode", lambda: "test-model")
    monkeypatch.setattr(module, "assessment_service_rpc", lambda name, payload: True)
    monkeypatch.setattr(module, "_assessment_dispatch_limiter", module._HuntProviderDispatchLimiter())
    original_cloud = module.cloud
    original_download = module.download_candidate_cv
    reads = {"application": 0, "pdf": 0}
    def cloud(method, path, token=None, **kwargs):
        if path.endswith("/reserve_recruiter_application_assessment"):
            return {"state": "created", "assessment_id": None}
        result = original_cloud(method, path, token, **kwargs)
        if path == "/rest/v1/talent_applications":
            reads["application"] += 1
            if reads["application"] == 2 and scenario == "changed_answers":
                result[0]["answers"][0]["answer"] = "Changed fictional Python response."
            if reads["application"] == 2 and scenario == "changed_answer_whitespace":
                result[0]["answers"][0]["answer"] = " " + result[0]["answers"][0]["answer"] + " "
            if reads["application"] == 2 and scenario == "missing_source":
                return []
        return result
    def download(*args):
        value = original_download(*args)
        reads["pdf"] += 1
        if reads["pdf"] == 2 and scenario == "changed_pdf":
            return value.replace(b"Synthetic CV", b"Synthetic XX")
        return value
    def save(headers, payload, rpc_name):
        assert rpc_name == "finalize_recruiter_application_assessment"
        return {"id": payload["p_assessment_id"], "application_id": APP, "generated_by": OWNER,
                "model_id": payload["p_model_id"], "rubric_version": payload["p_rubric_version"],
                "assessment_result": payload["p_assessment_result"], "overall_score": 76,
                "coverage": 100, "cv_text_available": True, "generated_at": "2026-12-22T11:00:00Z"}
    save_mock = Mock(side_effect=save)
    failure_release = Mock()
    monkeypatch.setattr(module, "cloud", cloud)
    monkeypatch.setattr(module, "download_candidate_cv", download)
    monkeypatch.setattr(module, "save_generated_application_assessment", save_mock)
    monkeypatch.setattr(module, "fail_assessment_request", failure_release)
    result = client.post(URL + "/generate", json={"request_id": str(uuid4())})
    assert reads["application"] == 2
    if scenario == "unchanged":
        assert result.status_code == 201 and reads["pdf"] == 2
        save_mock.assert_called_once()
    else:
        assert result.status_code == 409
        save_mock.assert_not_called()
    # A dispatch happened; an uncertain request is never automatically released.
    failure_release.assert_not_called()
