"""Fictional API checks for the one-snapshot applicant listing."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

CLIENT = '00000000-0000-4000-8000-000000000001'
JOB = '00000000-0000-4000-8000-000000000002'
APP = '00000000-0000-4000-8000-000000000003'


@pytest.fixture
def api(cloud_app, monkeypatch):
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity,
                        lambda: ('fictional-user', 'fictional-signed-token'))
    monkeypatch.setattr(cloud_app, 'require_owned_application_job',
                        lambda *args: ({'screening_revision': 1}, 'fictional-signed-token'))
    state = SimpleNamespace(result={'access': 'available', 'applications': [], 'has_more': False}, calls=[])

    def cloud(*args, **kwargs):
        state.calls.append((args, kwargs))
        return state.result

    monkeypatch.setattr(cloud_app, 'cloud', cloud)
    with TestClient(cloud_app.app) as client:
        yield client, state


def test_empty_success_and_signed_rpc(api):
    client, state = api
    response = client.get(f'/clients/{CLIENT}/jobs/{JOB}/applications')
    assert response.status_code == 200
    assert response.json() == {'applications': [], 'has_more': False}
    assert response.headers['cache-control'] == 'no-store'
    assert state.calls[0][0] == ('POST', '/rest/v1/rpc/m9_list_job_applications', 'fictional-signed-token')


def test_unavailable_is_not_empty(api):
    client, state = api
    state.result = {'access': 'unavailable'}
    response = client.get(f'/clients/{CLIENT}/jobs/{JOB}/applications')
    assert response.status_code == 503
    assert response.json() == {'detail': 'Applicants unavailable.'}


def test_malformed_payload_does_not_fall_back(api):
    client, state = api
    state.result = {'access': 'unavailable', 'applications': []}
    assert client.get(f'/clients/{CLIENT}/jobs/{JOB}/applications').status_code == 502


def test_candidate_fields_preserved(api):
    client, state = api
    state.result = {'access': 'available', 'has_more': False, 'applications': [{
        'id': APP, 'job_id': JOB, 'candidate_name': 'Fictional',
        'candidate_email': 'fictional@example.test', 'cv_size_bytes': 100,
        'answers': [{'question_id': 1, 'answer': 'fictional'}],
        'screening_revision': 1, 'status': 'Applied', 'submitted_at': '2026-01-01T00:00:00Z',
    }]}
    response = client.get(f'/clients/{CLIENT}/jobs/{JOB}/applications')
    assert response.status_code == 200
    assert response.json()['applications'][0]['id'] == APP
    assert response.json()['applications'][0]['mobile_number'] is None


def test_salary_strings_preserve_exact_decimals_and_legacy_values_remain_null(api):
    client, state = api
    state.result = {'access': 'available', 'has_more': False, 'applications': [{
        'id': APP, 'job_id': JOB, 'candidate_name': 'Fictional', 'candidate_email': 'fictional@example.test',
        'cv_size_bytes': 100, 'answers': [{'question_id': 1, 'answer': 'fictional'}], 'screening_revision': 1,
        'status': 'Applied', 'submitted_at': '2026-01-01T00:00:00Z', 'current_salary': '0.01',
        'expected_salary': '9999999999.99', 'salary_currency': 'AED', 'salary_period': 'annual', 'notice_period_days': 0,
        'mobile_number': '+971 50 123 4567', 'current_location': 'Dubai',
        'linkedin_url': 'https://www.linkedin.com/in/fictional-example/', 'work_status': 'Available',
    }]}
    response = client.get(f'/clients/{CLIENT}/jobs/{JOB}/applications')
    assert response.status_code == 200
    result = response.json()['applications'][0]
    assert (result['current_salary'], result['expected_salary'], result['notice_period_days']) == ('0.01', '9999999999.99', 0)
    assert (result['mobile_number'], result['current_location'], result['linkedin_url'], result['work_status']) == (
        '+971 50 123 4567', 'Dubai', 'https://www.linkedin.com/in/fictional-example/', 'Available')


def test_malformed_stored_contact_fails_closed(api):
    client, state = api
    state.result = {'access': 'available', 'has_more': False, 'applications': [{
        'id': APP, 'job_id': JOB, 'candidate_name': 'Fictional', 'candidate_email': 'fictional@example.test',
        'cv_size_bytes': 100, 'answers': [{'question_id': 1, 'answer': 'fictional'}], 'screening_revision': 1,
        'status': 'Applied', 'submitted_at': '2026-01-01T00:00:00Z', 'linkedin_url': 'https://evil.example/in/fictional',
    }]}
    assert client.get(f'/clients/{CLIENT}/jobs/{JOB}/applications').status_code == 502
