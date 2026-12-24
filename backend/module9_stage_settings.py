"""Default-off isolated Admin API for versioned stage weights.

The database independently enforces its gates, signed session, Admin + AAL2,
job scope, exact decimal validation and serialization. This router does not
change legacy authorization, calculate rankings or publish notifications.
"""
import os
import re
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

if __package__:
    from .module9_access import _api_admin_aal2
    from .stage_scoring import validate_stage_weights
else:
    from module9_access import _api_admin_aal2
    from stage_scoring import validate_stage_weights

_MAX_REV = 2_147_483_647
_NUMERIC = re.compile(r'^(?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,256})?$', re.ASCII)


def _canonical(value):
    if type(value) is not str or len(value) > 260 or _NUMERIC.fullmatch(value) is None:
        raise ValueError('Invalid stage weight.')
    number = Decimal(value)
    if number > 100:
        raise ValueError('Invalid stage weight.')
    return value.rstrip('0').rstrip('.') if '.' in value else value


def _nonzero(value):
    if not value.int:
        raise ValueError('Invalid identifier.')
    return value


class _Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', hide_input_in_errors=True)


class WeightStrings(_Strict):
    cv: str
    questionnaire: str
    psychometric: str
    interview: str

    _values = field_validator('cv', 'questionnaire', 'psychometric', 'interview', mode='before')(_canonical)

    @model_validator(mode='after')
    def exact_total(self):
        validate_stage_weights({k: Decimal(v) for k, v in self.model_dump().items()})
        return self


class UpdateInput(_Strict):
    expected_revision: int = Field(strict=True, ge=0, le=_MAX_REV)
    request_id: UUID
    weights: WeightStrings
    _id = field_validator('request_id')(_nonzero)


class DefaultSnapshot(_Strict):
    revision: int = Field(strict=True, ge=1, le=_MAX_REV)
    weights: WeightStrings
    actor_id: UUID | None
    created_at: AwareDatetime

    @field_validator('actor_id')
    @classmethod
    def actor_nonzero(cls, value):
        return None if value is None else _nonzero(value)


class JobSnapshot(DefaultSnapshot):
    client_id: UUID
    job_id: UUID
    source_default_revision: int | None = Field(strict=True, ge=1, le=_MAX_REV)
    _ids = field_validator('client_id', 'job_id')(_nonzero)


class Event(_Strict):
    id: int = Field(strict=True, ge=1, le=9007199254740991)
    actor_id: UUID | None
    operation: Literal['default_update', 'job_snapshot', 'job_update']
    client_id: UUID | None
    job_id: UUID | None
    previous_revision: int = Field(strict=True, ge=0, le=_MAX_REV)
    revision: int = Field(strict=True, ge=1, le=_MAX_REV)
    created_at: AwareDatetime

    @model_validator(mode='after')
    def consistent(self):
        for value in (self.actor_id, self.client_id, self.job_id):
            if value is not None:
                _nonzero(value)
        if self.operation == 'default_update':
            if self.client_id is not None or self.job_id is not None or self.actor_id is None or self.previous_revision < 1:
                raise ValueError('Invalid event.')
        else:
            if self.client_id is None or self.job_id is None or (self.operation == 'job_update' and self.actor_id is None):
                raise ValueError('Invalid event.')
            if self.operation == 'job_snapshot' and self.previous_revision != 0:
                raise ValueError('Invalid event.')
        if self.revision != self.previous_revision + 1:
            raise ValueError('Invalid event.')
        return self


def _snapshot(raw, *, client=None, job=None, revision=None):
    try:
        value = (DefaultSnapshot if job is None else JobSnapshot).model_validate(raw)
        if revision is not None and value.revision != revision:
            raise ValueError('Unexpected revision.')
        if job is not None and (value.job_id != job or value.client_id != client):
            raise ValueError('Unexpected scope.')
        return value
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, 'Stage settings could not be verified.') from None


def _write_result(raw, data, *, actor, client=None, job=None):
    try:
        if (not isinstance(raw, dict) or set(raw) != {'snapshot','changed','replayed'}
                or type(raw['changed']) is not bool or type(raw['replayed']) is not bool):
            raise ValueError('Invalid result.')
        changed = raw['changed']
        if data.expected_revision == 0 and not changed:
            raise ValueError('Invalid initial version.')
        expected = data.expected_revision + int(changed)
        value = _snapshot(raw['snapshot'], client=client, job=job, revision=expected)
        if value.weights != data.weights:
            raise ValueError('Unexpected weights.')
        if changed and value.actor_id != actor:
            raise ValueError('Unexpected actor.')
        return {'snapshot': value, 'changed': changed, 'replayed': raw['replayed']}
    except (ValueError, TypeError):
        raise HTTPException(502, 'Stage settings could not be verified.') from None


def make_stage_settings_router(identity, require_isolated, rpc):
    """Pass verified identity dependency, isolated gate, and user-token RPC.

    rpc(name, user, payload) must forward the exact caller JWT, map upstream
    errors generically, and never use a service credential. The host must apply
    a bounded request-body limit and redact validation errors.
    """
    router = APIRouter(prefix='/module9/stage-settings', tags=['isolated stage settings'])

    def gate():
        if os.getenv('MODULE9_ACCESS_DEV_ENABLED') != 'true' or os.getenv('MODULE9_STAGE_SETTINGS_DEV_ENABLED') != 'true':
            raise HTTPException(503, 'Stage settings unavailable.')
        require_isolated()

    @router.get('/defaults')
    def get_defaults(response: Response, revision: int | None = Query(None, ge=1, le=_MAX_REV),
                     _ready=Depends(gate), user=Depends(identity)):
        _api_admin_aal2(user)
        raw = rpc('m9_stage_get_defaults', user, {'p_revision': revision})
        value = _snapshot(raw, revision=revision)
        response.headers['Cache-Control'] = 'no-store'
        return value

    @router.post('/defaults')
    def set_defaults(data: UpdateInput, response: Response, _ready=Depends(gate), user=Depends(identity)):
        actor = _api_admin_aal2(user)
        if data.expected_revision < 1:
            raise HTTPException(422, 'Invalid stage request.')
        raw = rpc('m9_stage_set_defaults', user, {'p_expected_revision': data.expected_revision,
                  'p_request_id': str(data.request_id), 'p_weights': data.weights.model_dump()})
        result = _write_result(raw, data, actor=actor)
        response.headers['Cache-Control'] = 'no-store'
        return result

    @router.get('/clients/{client_id}/jobs/{job_id}')
    def get_job(client_id: UUID, job_id: UUID, response: Response,
                revision: int | None = Query(None, ge=1, le=_MAX_REV), _ready=Depends(gate), user=Depends(identity)):
        _api_admin_aal2(user)
        if not client_id.int or not job_id.int:
            raise HTTPException(422, 'Invalid job scope.')
        raw = rpc('m9_stage_get_job', user, {'p_client_id': str(client_id), 'p_job_id': str(job_id), 'p_revision': revision})
        if (not isinstance(raw, dict) or set(raw) != {'configured','snapshot'} or type(raw['configured']) is not bool
                or (raw['configured'] is False and (raw['snapshot'] is not None or revision is not None))):
            raise HTTPException(502, 'Stage settings could not be verified.')
        value = _snapshot(raw['snapshot'], client=client_id, job=job_id, revision=revision) if raw['configured'] else None
        response.headers['Cache-Control'] = 'no-store'
        return {'configured': raw['configured'], 'snapshot': value}

    @router.post('/clients/{client_id}/jobs/{job_id}')
    def set_job(client_id: UUID, job_id: UUID, data: UpdateInput, response: Response,
                _ready=Depends(gate), user=Depends(identity)):
        actor = _api_admin_aal2(user)
        if not client_id.int or not job_id.int:
            raise HTTPException(422, 'Invalid job scope.')
        raw = rpc('m9_stage_set_job', user, {'p_client_id': str(client_id), 'p_job_id': str(job_id),
                  'p_expected_revision': data.expected_revision, 'p_request_id': str(data.request_id),
                  'p_weights': data.weights.model_dump()})
        result = _write_result(raw, data, actor=actor, client=client_id, job=job_id)
        response.headers['Cache-Control'] = 'no-store'
        return result

    @router.get('/history')
    def history(response: Response, client_id: UUID | None = None, job_id: UUID | None = None,
                offset: int = Query(0, ge=0, le=1000000), _ready=Depends(gate), user=Depends(identity)):
        _api_admin_aal2(user)
        if ((client_id is None) != (job_id is None) or (client_id is not None and (not client_id.int or not job_id.int))):
            raise HTTPException(422, 'Invalid history scope.')
        raw = rpc('m9_stage_history', user, {'p_client_id': str(client_id) if client_id else None,
                  'p_job_id': str(job_id) if job_id else None, 'p_offset': offset})
        try:
            if (not isinstance(raw, dict) or set(raw) != {'events','has_more'} or not isinstance(raw['events'], list)
                    or len(raw['events']) > 50 or type(raw['has_more']) is not bool):
                raise ValueError('Invalid events.')
            events = [Event.model_validate(item) for item in raw['events']]
            if any(item.client_id != client_id or item.job_id != job_id for item in events) or len({x.id for x in events}) != len(events):
                raise ValueError('Invalid event scope.')
        except (ValidationError, ValueError, TypeError):
            raise HTTPException(502, 'Stage settings history could not be verified.') from None
        response.headers['Cache-Control'] = 'no-store'
        return {'events': events, 'has_more': raw['has_more']}

    return router
