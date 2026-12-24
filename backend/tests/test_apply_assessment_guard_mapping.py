"""Offline status mapping for the scoped APPLY assessment guard."""
import httpx
import pytest
from fastapi import HTTPException


@pytest.mark.parametrize('name', ['get_application_assessment_context','get_latest_application_assessment'])
@pytest.mark.parametrize('status', [401,403,404,409,422,503])
def test_scoped_assessment_errors_are_redacted(cloud_app, monkeypatch, name, status):
    monkeypatch.setattr(httpx,'request',lambda *a,**k: httpx.Response(status,json={'code':f'PT{status}','message':'fictional internal secret'}))
    with pytest.raises(HTTPException) as exc:
        cloud_app.cloud('POST','/rest/v1/rpc/'+name,'fictional-token',json={})
    assert exc.value.status_code==status
    assert 'fictional internal secret' not in str(exc.value.detail)
    if status==503:
        assert exc.value.detail=='Assessment functionality is unavailable.'


@pytest.mark.parametrize('name', ['get_application_assessment_context','get_latest_application_assessment'])
@pytest.mark.parametrize('body', [b'not json',b'[]',b'{}',b'{"code":"PT404"}'])
def test_malformed_unavailable_is_not_trusted(cloud_app, monkeypatch, name, body):
    monkeypatch.setattr(httpx,'request',lambda *a,**k: httpx.Response(503,content=body))
    with pytest.raises(HTTPException) as exc:
        cloud_app.cloud('POST','/rest/v1/rpc/'+name,'fictional-token',json={})
    assert exc.value.status_code==502


@pytest.mark.parametrize('name', ['get_application_assessment_context','get_latest_application_assessment'])
def test_unrelated_upstream_failure_stays_generic(cloud_app, monkeypatch, name):
    monkeypatch.setattr(httpx,'request',lambda *a,**k: httpx.Response(500,json={'message':'fictional internal secret'}))
    with pytest.raises(HTTPException) as exc:
        cloud_app.cloud('POST','/rest/v1/rpc/'+name,'fictional-token',json={})
    assert exc.value.status_code==502
    assert 'fictional internal secret' not in str(exc.value.detail)
