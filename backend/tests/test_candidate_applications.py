"""Offline Feature 15 regression tests; no real candidates or live Supabase."""
import json
from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient


OWNER, OTHER, CLIENT, JOB, APP, LINK = [str(uuid4()) for _ in range(6)]
PDF = b"%PDF-1.4\nsynthetic test fixture\n%%EOF\n"
ANSWERS = [
    {"question_id": 1, "answer": "Used Python to clean sales data."},
    {"question_id": 2, "answer": "Used SQL to aggregate revenue."},
]
PUBLIC = f"/public/requisitions/{LINK}/applications"
LIST = f"/clients/{CLIENT}/jobs/{JOB}/applications"
CV = f"{LIST}/{APP}/cv"


@pytest.fixture
def submission(cloud_app, monkeypatch):
    monkeypatch.setenv("CANDIDATE_APPLICATIONS_ENABLED", "true")
    monkeypatch.setenv("SUPABASE_CANDIDATE_SERVICE_KEY", "sb_secret_test_only")
    calls = []
    mode = {"result": True, "status": 200, "timeout": False}

    def fake_public(token, response):
        assert str(token) == LINK
        return SimpleNamespace(
            questions=[SimpleNamespace(question_id=n) for n in (1, 2)]
        )

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        if method == "DELETE":
            return httpx.Response(200, json={})
        if "/storage/v1/object/" in url:
            assert method == "POST"
            return httpx.Response(200, json={"Key": "test"})
        assert url.endswith("/rest/v1/rpc/save_candidate_application_contact_file")
        if mode["timeout"]:
            raise httpx.ReadTimeout("Simulated uncertain save")
        if mode["status"] != 200:
            return httpx.Response(
                mode["status"], json={"code": f"PT{mode['status']}"}
            )
        return httpx.Response(200, json=mode["result"])

    monkeypatch.setattr(cloud_app, "public_requisition", fake_public)
    monkeypatch.setattr(httpx, "request", fake_request)
    with TestClient(cloud_app.app) as client:
        yield SimpleNamespace(
            client=client, app=cloud_app, calls=calls, mode=mode
        )


def post_application(ctx, changes=None, file=None):
    data = {
        "candidate_name": " Demo Candidate ",
        "candidate_email": "FEATURE15.DEMO@EXAMPLE.COM",
        "answers": json.dumps(ANSWERS),
        "privacy_acknowledged": "true",
    }
    data.update(changes or {})
    files = {"cv": file or ("cv.pdf", PDF, "application/pdf")}
    return ctx.client.post(PUBLIC, data=data, files=files)


def test_public_candidate_submission(submission):
    result = post_application(submission)
    assert result.status_code == 202, result.text
    assert result.json() == {"status": "received"}
    assert result.headers["cache-control"] == "no-store"
    assert len(submission.calls) == 2
    upload, save = submission.calls
    payload = save[2]["json"]
    assert upload[1].endswith(
        "/talent-candidate-cvs/" + payload["p_application_id"] + "/cv.pdf"
    )
    assert upload[2]["headers"]["apikey"] == "sb_secret_test_only"
    assert "Authorization" not in upload[2]["headers"]
    assert upload[2]["headers"]["Content-Type"] == "application/pdf"
    assert upload[2]["headers"]["x-upsert"] == "false"
    assert upload[2]["content"] == PDF
    assert payload["p_token"] == LINK
    assert payload["p_name"] == "Demo Candidate"
    assert payload["p_email"] == "feature15.demo@example.com"
    assert payload["p_cv_size"] == len(PDF)
    assert payload["p_answers"] == ANSWERS
    assert payload["p_privacy_acknowledged"] is True
    assert payload["p_current_salary"] is None and payload["p_notice_period_days"] is None
    assert all(payload[f"p_{field}"] is None for field in ("mobile_number", "current_location", "linkedin_url", "work_status"))


def test_optional_contact_fields_are_canonicalized_without_external_fetch(submission):
    result = post_application(submission, {
        "mobile_number": " +971 50 123 4567 ", "current_location": " Dubai ",
        "linkedin_url": "https://linkedin.com/in/Fictional-Example/?track=123#ignored",
        "work_status": " Available to work ",
    })
    assert result.status_code == 202, result.text
    payload = submission.calls[-1][2]["json"]
    assert (payload["p_mobile_number"], payload["p_current_location"], payload["p_linkedin_url"], payload["p_work_status"]) == (
        "+971 50 123 4567", "Dubai", "https://www.linkedin.com/in/fictional-example/", "Available to work")
    assert len(submission.calls) == 2


@pytest.mark.parametrize("changes", [
    {"mobile_number": "1234"}, {"mobile_number": "12345x"},
    {"current_location": "x" * 161}, {"work_status": "invisible\u202evalue"},
    {"linkedin_url": "https://example.test/in/person"},
    {"linkedin_url": "https://linkedin.com:443/in/person"},
    {"linkedin_url": "https://linkedin.com/in/" + "a" * 2050},
])
def test_invalid_contact_never_uploads(submission, changes):
    assert post_application(submission, changes).status_code == 422
    assert submission.calls == []


def test_optional_salary_and_notice_are_forwarded_exactly(submission):
    result = post_application(submission, {"current_salary":"12000.25", "expected_salary":"14500.00", "salary_currency":"AED", "salary_period":"monthly", "notice_period_days":"30", "mobile_number":"12345", "current_location":"Dubai", "linkedin_url":"https://linkedin.com/in/fictional/", "work_status":"Available"})
    assert result.status_code == 202
    payload = submission.calls[-1][2]["json"]
    assert (payload["p_current_salary"], payload["p_expected_salary"], payload["p_salary_currency"], payload["p_salary_period"], payload["p_notice_period_days"]) == ("12000.25", "14500.00", "AED", "monthly", 30)


@pytest.mark.parametrize("changes", [
    {"expected_salary":"2.001", "salary_currency":"AED", "salary_period":"monthly"},
    {"expected_salary":"-1", "salary_currency":"AED", "salary_period":"monthly"},
    {"expected_salary":"100", "salary_currency":"AED"},
    {"salary_currency":"AED", "salary_period":"monthly"},
    {"notice_period_days":"-1"}, {"notice_period_days":"3651"},
])
def test_invalid_optional_details_do_not_upload(submission, changes):
    assert post_application(submission, changes).status_code == 422
    assert submission.calls == []


def test_duplicate_does_not_keep_second_cv(submission):
    submission.mode["result"] = False
    result = post_application(submission)
    assert result.status_code == 202
    assert result.json() == {"status": "received"}
    assert [call[0] for call in submission.calls] == ["POST", "POST", "DELETE"]
    assert submission.calls[-1][1] == submission.calls[0][1]


@pytest.mark.parametrize("status", [404, 409, 422])
def test_definitive_database_rejection_cleans_cv(submission, status):
    submission.mode["status"] = status
    result = post_application(submission)
    assert result.status_code == status
    assert [call[0] for call in submission.calls] == ["POST", "POST", "DELETE"]
    assert submission.calls[-1][1] == submission.calls[0][1]


@pytest.mark.parametrize(
    "changes,file,status",
    [
        ({"candidate_name": "   "}, None, 422),
        ({"privacy_acknowledged": "false"}, None, 422),
        ({"answers": json.dumps(ANSWERS[:1])}, None, 422),
        ({"answers": json.dumps(ANSWERS[::-1])}, None, 422),
        ({}, ("cv.txt", b"not pdf", "text/plain"), 415),
        ({}, ("cv.pdf", b"not pdf", "application/pdf"), 422),
    ],
)
def test_invalid_submission_never_uploads(submission, changes, file, status):
    result = post_application(submission, changes, file)
    assert result.status_code == status, result.text
    assert submission.calls == []


def test_oversized_cv_never_uploads(submission):
    too_large = b"%PDF-" + b"x" * (10 * 1024 * 1024) + b"%%EOF"
    result = post_application(
        submission, file=("cv.pdf", too_large, "application/pdf")
    )
    assert result.status_code == 413, result.text
    assert submission.calls == []


def test_uncertain_database_save_does_not_delete_cv(submission):
    submission.mode["timeout"] = True
    result = post_application(submission)
    assert result.status_code == 503
    assert [call[0] for call in submission.calls] == ["POST", "POST"]


def test_disabled_intake_never_uploads(submission, monkeypatch):
    monkeypatch.setenv("CANDIDATE_APPLICATIONS_ENABLED", "false")
    assert post_application(submission).status_code == 503
    assert submission.calls == []


def test_unavailable_public_link_never_uploads(submission, monkeypatch):
    def unavailable(*args):
        raise HTTPException(404, "Application link unavailable.")

    monkeypatch.setattr(submission.app, "public_requisition", unavailable)
    assert post_application(submission).status_code == 404
    assert submission.calls == []


@pytest.fixture
def recruiter(cloud_app, monkeypatch):
    monkeypatch.setenv("CANDIDATE_APPLICATIONS_ENABLED", "true")
    monkeypatch.setenv("SUPABASE_CANDIDATE_SERVICE_KEY", "sb_secret_test_only")
    state = {
        "owner": OWNER,
        "applications": [
            {
                "id": APP,
                "job_id": JOB,
                "candidate_name": "Demo Candidate",
                "candidate_email": "feature15.demo@example.com",
                "cv_size_bytes": len(PDF),
                "answers": ANSWERS,
                "screening_revision": 2,
                "status": "Applied",
                "submitted_at": "2026-12-20T10:00:00Z",
            }
        ],
        "metadata": {
            "id": APP,
            "job_id": JOB,
            "cv_object_path": APP + "/cv.pdf",
            "cv_size_bytes": len(PDF),
        },
        "document": PDF,
    }
    calls, downloads = [], []

    monkeypatch.setitem(
        cloud_app.app.dependency_overrides,
        cloud_app.identity,
        lambda: (state["owner"], "recruiter-test-token"),
    )

    def fake_cloud(method, path, token=None, **kwargs):
        assert token == "recruiter-test-token"
        if method == "POST":
            assert path == "/rest/v1/rpc/m9_list_job_applications"
            assert set(kwargs) == {"json"}
            payload = kwargs["json"]
            assert set(payload) == {"p_client_id", "p_job_id", "p_limit", "p_offset"}
            assert payload["p_client_id"] == CLIENT and payload["p_job_id"] == JOB
            assert type(payload["p_limit"]) is int and 1 <= payload["p_limit"] <= 100
            assert type(payload["p_offset"]) is int and payload["p_offset"] >= 0
            calls.append((path, payload))
            offset, limit = payload["p_offset"], payload["p_limit"]
            page = state["applications"][offset:offset + limit + 1]
            return {"access": "available", "applications": page[:limit], "has_more": len(page) > limit}
        assert method == "GET"
        params = kwargs["params"]
        calls.append((path, params))
        if path == "/rest/v1/talent_clients":
            if (
                params.get("owner_id") == f"eq.{OWNER}"
                and params.get("id") == f"eq.{CLIENT}"
            ):
                return [{"id": CLIENT}]
            return []
        if path == "/rest/v1/talent_roles":
            if (
                params.get("owner_id") != f"eq.{OWNER}"
                or params.get("client_id") != f"eq.{CLIENT}"
                or params.get("id") != f"eq.{JOB}"
            ):
                return []
            return [{
                "id": JOB, "client_id": CLIENT, "owner_id": OWNER,
                "status": "Active", "screening_revision": 2,
            }]
        assert path == "/rest/v1/talent_applications"
        assert params["job_id"] == f"eq.{JOB}"
        if "cv_object_path" in params["select"]:
            if params.get("id") != f"eq.{APP}":
                return []
            return [state["metadata"]]
        assert "cv_object_path" not in params["select"]
        offset = int(params["offset"])
        return state["applications"][offset:offset + int(params["limit"])]

    @contextmanager
    def fake_stream(method, url, **kwargs):
        downloads.append((method, url, kwargs))
        yield httpx.Response(
            200,
            content=state["document"],
            headers={"Content-Type": "application/pdf"},
        )

    monkeypatch.setattr(cloud_app, "cloud", fake_cloud)
    monkeypatch.setattr(httpx, "stream", fake_stream)
    with TestClient(cloud_app.app) as client:
        yield SimpleNamespace(
            client=client, app=cloud_app, state=state,
            calls=calls, downloads=downloads,
        )


def test_owner_can_list_applications(recruiter):
    result = recruiter.client.get(LIST)
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    data = result.json()
    assert data["has_more"] is False
    assert len(data["applications"]) == 1
    item = data["applications"][0]
    assert item["id"] == APP
    assert item["answers"] == ANSWERS
    assert "cv_object_path" not in item
    assert recruiter.downloads == []


def test_list_pagination(recruiter):
    template = recruiter.state["applications"][0]
    recruiter.state["applications"] = [
        {**template, "id": str(uuid4())} for _ in range(26)
    ]
    first = recruiter.client.get(LIST).json()
    second = recruiter.client.get(LIST + "?offset=25").json()
    assert len(first["applications"]) == 25
    assert first["has_more"] is True
    assert len(second["applications"]) == 1
    assert second["has_more"] is False


@pytest.mark.parametrize("path", [LIST, CV])
def test_anonymous_recruiter_access_denied(recruiter, path):
    recruiter.app.app.dependency_overrides.pop(recruiter.app.identity)
    result = recruiter.client.get(path)
    assert result.status_code == 401
    assert recruiter.calls == recruiter.downloads == []


@pytest.mark.parametrize("path", [LIST, CV])
def test_other_recruiter_denied_before_storage(recruiter, path):
    recruiter.state["owner"] = OTHER
    result = recruiter.client.get(path)
    assert result.status_code == 404
    assert len(recruiter.calls) == 1
    assert recruiter.downloads == []


@pytest.mark.parametrize("path", [LIST, CV])
def test_wrong_requisition_denied(recruiter, path):
    result = recruiter.client.get(path.replace(JOB, str(uuid4())))
    assert result.status_code == 404
    assert recruiter.downloads == []


def test_wrong_application_id_denied(recruiter):
    result = recruiter.client.get(CV.replace(APP, str(uuid4())))
    assert result.status_code == 404
    assert recruiter.downloads == []


def test_invalid_upstream_applicant_job_rejected(recruiter):
    recruiter.state["applications"][0]["job_id"] = str(uuid4())
    result = recruiter.client.get(LIST)
    assert result.status_code == 502


def test_owner_downloads_pdf_attachment(recruiter):
    result = recruiter.client.get(CV)
    assert result.status_code == 200, result.text
    assert result.content == PDF
    assert result.headers["content-type"] == "application/pdf"
    assert result.headers["content-disposition"] == 'attachment; filename="candidate-cv.pdf"'
    assert result.headers["cache-control"] == "no-store"
    assert result.headers["x-content-type-options"] == "nosniff"
    method, url, kwargs = recruiter.downloads[0]
    assert method == "GET"
    assert url.endswith("/storage/v1/object/authenticated/talent-candidate-cvs/" + APP + "/cv.pdf")
    assert kwargs["headers"]["apikey"] == "sb_secret_test_only"
    assert kwargs["follow_redirects"] is False
    reads = [call for call in recruiter.calls if call[0] == '/rest/v1/talent_applications']
    assert len(reads) == 2 and reads[0] == reads[1]


@pytest.mark.parametrize('denial', [401, 403, 404, 503])
def test_cv_is_not_returned_if_signed_access_is_lost_during_storage_read(recruiter, monkeypatch, denial):
    original_cloud = recruiter.app.cloud
    state = {'downloaded': False}
    def signed_cloud(method, path, token=None, **kwargs):
        if state['downloaded'] and path == '/rest/v1/talent_applications':
            if denial == 404:
                return []  # RLS can represent revoked access as an empty list.
            raise HTTPException(denial, 'Unavailable')
        return original_cloud(method, path, token, **kwargs)
    def storage_read(*_args, **_kwargs):
        state['downloaded'] = True
        return PDF
    monkeypatch.setattr(recruiter.app, 'cloud', signed_cloud)
    monkeypatch.setattr(recruiter.app, 'download_candidate_cv', storage_read)
    result = recruiter.client.get(CV)
    assert state['downloaded'] and result.status_code == denial
    assert PDF not in result.content and result.headers.get('content-type') != 'application/pdf'


def test_cv_metadata_change_during_storage_read_fails_closed(recruiter, monkeypatch):
    def storage_read(*_args, **_kwargs):
        recruiter.state['metadata']['cv_object_path'] = APP + '/cv.docx'
        return PDF
    monkeypatch.setattr(recruiter.app, 'download_candidate_cv', storage_read)
    result = recruiter.client.get(CV)
    assert result.status_code == 409 and PDF not in result.content


def test_job_closure_during_storage_read_prevents_cv_delivery(recruiter, monkeypatch):
    original_cloud = recruiter.app.cloud
    state = {'downloaded': False}
    def signed_cloud(method, path, token=None, **kwargs):
        data = original_cloud(method, path, token, **kwargs)
        if state['downloaded'] and path == '/rest/v1/talent_roles':
            return [{**data[0], 'status': 'Closed'}]
        return data
    def storage_read(*_args, **_kwargs):
        state['downloaded'] = True
        return PDF
    monkeypatch.setattr(recruiter.app, 'cloud', signed_cloud)
    monkeypatch.setattr(recruiter.app, 'download_candidate_cv', storage_read)
    result = recruiter.client.get(CV)
    assert result.status_code == 409 and PDF not in result.content


def test_wrong_cv_path_never_downloaded(recruiter):
    recruiter.state["metadata"]["cv_object_path"] = str(uuid4()) + "/cv.pdf"
    assert recruiter.client.get(CV).status_code == 502
    assert recruiter.downloads == []


def test_corrupted_stored_cv_rejected(recruiter):
    recruiter.state["document"] = b"x" * len(PDF)
    assert recruiter.client.get(CV).status_code == 502


def fictional_docx():
    from io import BytesIO
    from docx import Document
    document = Document()
    document.add_paragraph('Fictional candidate built a data pipeline.')
    result = BytesIO()
    document.save(result)
    return result.getvalue()


def test_docx_upload_and_duplicate_cleanup_use_matching_private_path(submission):
    docx = fictional_docx()
    result = post_application(submission, file=('fictional.docx', docx, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'))
    assert result.status_code == 202, result.text
    upload, save = submission.calls
    assert upload[1].endswith('/cv.docx')
    assert upload[2]['headers']['Content-Type'] == 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    assert save[2]['json']['p_cv_format'] == 'docx'
    submission.calls.clear()
    submission.mode['result'] = False
    assert post_application(submission, file=('fictional.docx', docx, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')).status_code == 202
    assert submission.calls[-1][0] == 'DELETE' and submission.calls[-1][1].endswith('/cv.docx')


def test_pdf_over_previous_limit_is_accepted(submission):
    pdf = b'%PDF-1.4\n' + b' ' * (5 * 1024 * 1024) + b'\n%%EOF'
    result = post_application(submission, file=('fictional.pdf', pdf, 'application/pdf'))
    assert result.status_code == 202
    assert submission.calls[-1][2]['json']['p_cv_format'] == 'pdf'


@pytest.mark.parametrize('file', [
    ('fictional.docx', b'PK\x03\x04not a word document', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
    ('fictional.doc', b'not a word document', 'application/msword'),
    ('fictional.docx', PDF, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
    ('fictional.pdf', PDF, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
])
def test_spoofed_or_unsupported_cv_is_rejected_before_storage(submission, file):
    assert post_application(submission, file=file).status_code in (415, 422)
    assert submission.calls == []


def test_owner_downloads_docx_as_attachment(recruiter):
    docx = fictional_docx()
    recruiter.state['metadata']['cv_object_path'] = APP + '/cv.docx'
    recruiter.state['metadata']['cv_size_bytes'] = len(docx)
    recruiter.state['document'] = docx
    response = recruiter.client.get(CV)
    assert response.status_code == 200
    assert response.content == docx
    assert response.headers['content-type'] == 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    assert response.headers['content-disposition'] == 'attachment; filename="candidate-cv.docx"'
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert recruiter.downloads[-1][1].endswith('/cv.docx')


def test_exact_ten_megabyte_pdf_is_accepted(submission):
    pdf = b'%PDF-1.4\n' + b' ' * (10 * 1024 * 1024 - len(b'%PDF-1.4\n') - len(b'\n%%EOF')) + b'\n%%EOF'
    assert len(pdf) == 10 * 1024 * 1024
    assert post_application(submission, file=('fictional.pdf', pdf, 'application/pdf')).status_code == 202


def test_docx_over_previous_limit_is_accepted(submission):
    from io import BytesIO
    from zipfile import ZIP_STORED, ZipFile
    docx = BytesIO(fictional_docx())
    with ZipFile(docx, 'a', compression=ZIP_STORED) as archive:
        archive.writestr('word/media/fictional.png', b'x' * (6 * 1024 * 1024))
    data = docx.getvalue()
    assert 5 * 1024 * 1024 < len(data) <= 10 * 1024 * 1024
    assert post_application(submission, file=('fictional.docx', data, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')).status_code == 202


def test_other_recruiter_cannot_read_docx(recruiter):
    docx = fictional_docx()
    recruiter.state['metadata']['cv_object_path'] = APP + '/cv.docx'
    recruiter.state['metadata']['cv_size_bytes'] = len(docx)
    recruiter.state['document'] = docx
    recruiter.state['owner'] = OTHER
    assert recruiter.client.get(CV).status_code == 404
    assert recruiter.downloads == []


def test_corrupt_stored_docx_never_downloaded_to_recruiter(recruiter):
    recruiter.state['metadata']['cv_object_path'] = APP + '/cv.docx'
    recruiter.state['document'] = b'PK\x03\x04fictional corrupted data'
    recruiter.state['metadata']['cv_size_bytes'] = len(recruiter.state['document'])
    assert recruiter.client.get(CV).status_code == 502
