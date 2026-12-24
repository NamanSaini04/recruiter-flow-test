"""Default-off availability preview; never derives a candidate stage score."""
import os
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

if __package__:
    from .module9_stage_settings import WeightStrings
else:
    from module9_stage_settings import WeightStrings

STAGES = ('cv', 'questionnaire', 'psychometric', 'interview')

class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', hide_input_in_errors=True)

class Selection(Strict):
    kind: Literal['apply', 'hunt']
    id: UUID

    @field_validator('id')
    @classmethod
    def nonzero(cls, value):
        if not value.int:
            raise ValueError('Invalid identifier.')
        return value

class Request(Strict):
    candidates: list[Selection] = Field(min_length=2, max_length=4)

    @model_validator(mode='after')
    def unique(self):
        keys = [(x.kind, x.id) for x in self.candidates]
        if len(keys) != len(set(keys)):
            raise ValueError('Duplicate selection.')
        return self

class Settings(Strict):
    incarnation_id: UUID
    revision: int = Field(strict=True, ge=1, le=2147483647)
    weights: WeightStrings

    @field_validator('incarnation_id')
    @classmethod
    def nonzero(cls, value):
        if not value.int:
            raise ValueError('Invalid identifier.')
        return value

class DBResult(Strict):
    client_id: UUID
    job_id: UUID
    configured: bool = Field(strict=True)
    settings: Settings | None
    candidates: list[Selection] = Field(min_length=2, max_length=4)

    @model_validator(mode='after')
    def valid_configuration(self):
        if self.configured != (self.settings is not None):
            raise ValueError('Invalid settings.')
        return self


def make_score_preview_router(identity, require_isolated, rpc):
    router = APIRouter(tags=['isolated score preview'])

    def gate():
        if any(os.getenv(name) != 'true' for name in ('MODULE9_ACCESS_DEV_ENABLED',
                'MODULE9_STAGE_SETTINGS_DEV_ENABLED', 'MODULE9_SCORE_PREVIEW_DEV_ENABLED')):
            raise HTTPException(503, 'Score preview unavailable.')
        require_isolated()

    @router.post('/clients/{client_id}/jobs/{job_id}/comparison/overall-preview')
    def preview(client_id: UUID, job_id: UUID, data: Request, response: Response,
                _ready=Depends(gate), user=Depends(identity)):
        if any(item.kind == 'hunt' for item in data.candidates) and os.getenv('HUNT_ENABLED') != 'true':
            raise HTTPException(503, 'Score preview unavailable.')
        if not client_id.int or not job_id.int:
            raise HTTPException(422, 'Invalid job scope.')
        raw = rpc('m9_score_availability_preview', user, {'p_client_id': str(client_id),
                  'p_job_id': str(job_id), 'p_items': [x.model_dump(mode='json') for x in data.candidates]})
        try:
            value = DBResult.model_validate(raw)
            if value.client_id != client_id or value.job_id != job_id or value.candidates != data.candidates:
                raise ValueError('Unexpected scope.')
        except (ValidationError, ValueError, TypeError):
            raise HTTPException(502, 'Score preview could not be verified.') from None
        response.headers['Cache-Control'] = 'no-store'
        # Deliberately avoid determining stage completion from record presence.
        return {'client_id': str(client_id), 'job_id': str(job_id),
                'configured': value.configured,
                'settings': value.settings.model_dump(mode='json') if value.settings else None,
                'candidates': [{**x.model_dump(mode='json'), 'overall_score': None,
                    'stages': [{'stage': stage, 'availability': 'unavailable', 'score': None}
                               for stage in STAGES]} for x in value.candidates]}
    return router
