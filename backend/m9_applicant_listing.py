"""Signed-user applicant listing adapter with a fail-closed response contract."""
from fastapi import HTTPException
from pydantic import ValidationError


def load_applicant_page(cloud, model, client_id, job_id, token, screening_revision, limit, offset):
    raw = cloud('POST', '/rest/v1/rpc/m9_list_job_applications', token, json={
        'p_client_id': str(client_id), 'p_job_id': str(job_id),
        'p_limit': limit, 'p_offset': offset,
    })
    if not isinstance(raw, dict):
        raise HTTPException(502, 'Invalid applicant response.')
    if raw == {'access': 'unavailable'}:
        raise HTTPException(503, 'Applicants unavailable.')
    if set(raw) != {'access', 'applications', 'has_more'} or raw['access'] != 'available' or type(raw['has_more']) is not bool:
        raise HTTPException(502, 'Invalid applicant response.')
    records = raw['applications']
    if not isinstance(records, list) or len(records) > limit:
        raise HTTPException(502, 'Invalid applicant response.')
    try:
        applicants = [model.model_validate(record) for record in records]
    except (ValidationError, ValueError, TypeError) as exc:
        raise HTTPException(502, 'Invalid applicant data.') from exc
    if any(a.job_id != job_id or a.screening_revision != screening_revision for a in applicants):
        raise HTTPException(502, 'Invalid applicant metadata.')
    return {'applications': applicants, 'has_more': raw['has_more']}
