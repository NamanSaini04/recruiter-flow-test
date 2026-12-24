"""Default-off exact-interview assignment and human scorecard API.

The database is the authorization boundary and checks the user's signed
PostgREST session, exact grant/assignment and scope under transaction locks.
This router forwards that same token. It does not authorize legacy routes,
make a hiring decision, or update AI assessments or released snapshots.
"""
import os
import unicodedata
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

if __package__:
    from .competency_framework import CompetencyFramework
    from .interviews import InterviewQuestion
else:
    from competency_framework import CompetencyFramework
    from interviews import InterviewQuestion

Kind = Literal['apply', 'hunt']
_MAX_REVISION = 2_147_483_647


def _nonzero(value: UUID) -> UUID:
    if not value.int:
        raise ValueError('Invalid identifier.')
    return value


def _visible(value: str, *, required: bool) -> str:
    if any(unicodedata.category(c) in ('Cc', 'Cf', 'Cs') and c not in '\n\t' for c in value):
        raise ValueError('Unsupported control character.')
    if required and not value.strip():
        raise ValueError('A visible value is required.')
    return value


class _Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', hide_input_in_errors=True)


class AssignmentInput(_Strict):
    id: UUID
    request_id: UUID
    grant_id: UUID
    candidate_kind: Kind
    _ids = field_validator('id', 'request_id', 'grant_id')(_nonzero)


class RevocationInput(_Strict):
    client_id: UUID
    job_id: UUID
    request_id: UUID
    expected_revision: int = Field(strict=True, ge=1, le=1)
    _ids = field_validator('client_id', 'job_id', 'request_id')(_nonzero)


class Evaluation(_Strict):
    competency_name: str = Field(strict=True, min_length=1, max_length=120)
    rating: int = Field(strict=True, ge=1, le=5)
    evidence: str = Field(strict=True, min_length=1, max_length=2000)
    note: str = Field(strict=True, max_length=2000)

    @field_validator('competency_name', 'evidence')
    @classmethod
    def required(cls, value):
        return _visible(value, required=True)

    @field_validator('note')
    @classmethod
    def optional(cls, value):
        return _visible(value, required=False)


class SubmissionInput(_Strict):
    request_id: UUID
    expected_revision: int = Field(strict=True, ge=0, le=_MAX_REVISION - 1)
    candidate_kind: Kind
    evaluations: list[Evaluation] = Field(min_length=1, max_length=10)
    _id = field_validator('request_id')(_nonzero)

    @model_validator(mode='after')
    def unique_competencies(self):
        if len({e.competency_name for e in self.evaluations}) != len(self.evaluations):
            raise ValueError('Duplicate competency.')
        return self


class Assignment(_Strict):
    id: UUID
    client_id: UUID
    job_id: UUID
    interview_id: UUID
    grant_id: UUID
    interviewer_id: UUID
    candidate_kind: Kind
    state: Literal['active', 'scope_unavailable', 'revoked']
    revision: int = Field(strict=True, ge=1, le=2)
    created_by: UUID
    created_at: AwareDatetime
    revoked_by: UUID | None
    revoked_at: AwareDatetime | None
    _ids = field_validator('id', 'client_id', 'job_id', 'interview_id', 'grant_id', 'interviewer_id', 'created_by')(_nonzero)

    @model_validator(mode='after')
    def state_matches_revision(self):
        if self.state in ('active', 'scope_unavailable'):
            if self.revision != 1 or self.revoked_by is not None or self.revoked_at is not None:
                raise ValueError('Invalid assignment state.')
        elif self.revision != 2 or self.revoked_by is None or not self.revoked_by.int or self.revoked_at is None:
            raise ValueError('Invalid assignment state.')
        return self


class Scorecard(_Strict):
    assignment_id: UUID
    interview_id: UUID
    client_id: UUID
    job_id: UUID
    candidate_kind: Kind
    interviewer_id: UUID
    revision: int = Field(strict=True, ge=1, le=_MAX_REVISION)
    request_id: UUID
    actor_id: UUID
    created_at: AwareDatetime
    evaluations: list[Evaluation] = Field(min_length=1, max_length=10)
    _ids = field_validator('assignment_id', 'interview_id', 'client_id', 'job_id', 'interviewer_id', 'request_id', 'actor_id')(_nonzero)

    @model_validator(mode='after')
    def consistent(self):
        if self.actor_id != self.interviewer_id:
            raise ValueError('Invalid scorecard actor.')
        if len({e.competency_name for e in self.evaluations}) != len(self.evaluations):
            raise ValueError('Duplicate competency.')
        return self


class AssignmentEvent(_Strict):
    id: int = Field(strict=True, ge=1, le=9007199254740991)
    assignment_id: UUID
    client_id: UUID
    job_id: UUID
    interview_id: UUID
    interviewer_id: UUID
    action: Literal['assigned', 'revoked', 'scope_detached', 'score_submitted']
    actor_id: UUID | None
    revision: int = Field(strict=True, ge=1, le=_MAX_REVISION)
    created_at: AwareDatetime
    _ids = field_validator('assignment_id', 'client_id', 'job_id', 'interview_id', 'interviewer_id')(_nonzero)

    @model_validator(mode='after')
    def actor_matches_action(self):
        if (self.action == 'scope_detached') != (self.actor_id is None):
            raise ValueError('Invalid event actor.')
        if self.actor_id is not None:
            _nonzero(self.actor_id)
        if self.action == 'score_submitted' and self.actor_id != self.interviewer_id:
            raise ValueError('Invalid scorecard actor.')
        return self


class InterviewProjection(_Strict):
    id: UUID
    candidate_kind: Kind
    candidate_id: UUID
    status: Literal['scheduled', 'completed', 'cancelled']
    scheduled_at: AwareDatetime
    duration_minutes: int = Field(strict=True, ge=1, le=480)
    questions: list[InterviewQuestion] = Field(min_length=1, max_length=30)
    framework_revision: int = Field(strict=True, ge=0, le=_MAX_REVISION)
    framework: CompetencyFramework
    framework_approved_at: AwareDatetime
    framework_approved_by: UUID
    _ids = field_validator('id', 'candidate_id', 'framework_approved_by')(_nonzero)

    @model_validator(mode='after')
    def valid_guide(self):
        question_ids = [q.id for q in self.questions]
        competencies = {c.name for c in self.framework.competencies}
        if len(question_ids) != len(set(question_ids)) or {q.competency_name for q in self.questions} != competencies:
            raise ValueError('Invalid captured guide.')
        return self


def _actor(user) -> UUID:
    try:
        return _nonzero(UUID(str(user[0])))
    except (ValueError, TypeError, IndexError):
        raise HTTPException(502, 'Identity could not be confirmed.') from None


def _assignment(raw, *, assignment_id=None, client=None, job=None, interview=None, kind=None):
    try:
        value = Assignment.model_validate(raw)
        if ((assignment_id is not None and value.id != assignment_id)
                or (client is not None and value.client_id != client)
                or (job is not None and value.job_id != job)
                or (interview is not None and value.interview_id != interview)
                or (kind is not None and value.candidate_kind != kind)):
            raise ValueError('Invalid assignment scope.')
        return value
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, 'Interview assignment could not be confirmed.') from None


def _score(raw, *, assignment=None, client=None, job=None, interview=None, kind=None, interviewer=None):
    try:
        value = Scorecard.model_validate(raw)
        if ((assignment is not None and value.assignment_id != assignment)
                or (client is not None and value.client_id != client)
                or (job is not None and value.job_id != job)
                or (interview is not None and value.interview_id != interview)
                or (kind is not None and value.candidate_kind != kind)
                or (interviewer is not None and value.interviewer_id != interviewer)):
            raise ValueError('Invalid scorecard scope.')
        return value
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, 'Interview scorecard could not be confirmed.') from None


def _page(raw, parser):
    if (not isinstance(raw, dict) or set(raw) != {'items', 'has_more'}
            or not isinstance(raw['items'], list) or len(raw['items']) > 25 or type(raw['has_more']) is not bool):
        raise HTTPException(502, 'Interview records could not be confirmed.')
    items = [parser(item) for item in raw['items']]
    return {'items': items, 'has_more': raw['has_more']}


def make_interviewer_router(identity, require_isolated, rpc):
    """Create isolated APIs; ``rpc`` forwards the caller's authenticated JWT."""
    router = APIRouter(prefix='/module9/interviewer', tags=['isolated interviewer assignment'])

    def metadata_gate():
        if any(os.getenv(key) != 'true' for key in
               ('MODULE9_ACCESS_DEV_ENABLED', 'MODULE9_INTERVIEWER_DEV_ENABLED')):
            raise HTTPException(503, 'Interviewer functionality is unavailable.')
        require_isolated()

    def gate():
        metadata_gate()
        if os.getenv('INTERVIEW_DEV_ENABLED') != 'true':
            raise HTTPException(503, 'Interview functionality is unavailable.')

    def kind_gate(kind):
        if kind == 'hunt' and os.getenv('HUNT_ENABLED') != 'true':
            raise HTTPException(503, 'HUNT functionality is unavailable.')

    @router.post('/clients/{client_id}/jobs/{job_id}/interviews/{interview_id}/assignments')
    def assign(client_id: UUID, job_id: UUID, interview_id: UUID, data: AssignmentInput, response: Response,
               _ready=Depends(gate), user=Depends(identity)):
        if not client_id.int or not job_id.int or not interview_id.int:
            raise HTTPException(422, 'Invalid interview scope.')
        kind_gate(data.candidate_kind)
        raw = rpc('m9_interview_assign', user, {'p_id': str(data.id), 'p_request_id': str(data.request_id),
                  'p_client_id': str(client_id), 'p_job_id': str(job_id), 'p_interview_id': str(interview_id),
                  'p_grant_id': str(data.grant_id), 'p_candidate_kind': data.candidate_kind})
        value = _assignment(raw, assignment_id=data.id, client=client_id, job=job_id, interview=interview_id, kind=data.candidate_kind)
        if value.created_by != _actor(user) or value.grant_id != data.grant_id:
            raise HTTPException(502, 'Interview assignment could not be confirmed.')
        response.headers['Cache-Control'] = 'no-store'
        return value

    @router.post('/assignments/{assignment_id}/revoke')
    def revoke(assignment_id: UUID, data: RevocationInput, response: Response,
               _ready=Depends(metadata_gate), user=Depends(identity)):
        if not assignment_id.int:
            raise HTTPException(422, 'Invalid assignment.')
        raw = rpc('m9_interview_revoke', user, {'p_id': str(assignment_id), 'p_client_id': str(data.client_id),
                  'p_job_id': str(data.job_id), 'p_expected_revision': data.expected_revision, 'p_request_id': str(data.request_id)})
        value = _assignment(raw, assignment_id=assignment_id, client=data.client_id, job=data.job_id)
        if value.state != 'revoked' or value.revoked_by != _actor(user):
            raise HTTPException(502, 'Interview revocation could not be confirmed.')
        response.headers['Cache-Control'] = 'no-store'
        return value

    @router.get('/assignments')
    def list_assignments(response: Response, candidate_kind: Kind, offset: int = Query(0, ge=0, le=1000000),
                         _ready=Depends(gate), user=Depends(identity)):
        kind_gate(candidate_kind)
        actor = _actor(user)
        raw = rpc('m9_interviewer_list', user, {'p_candidate_kind': candidate_kind, 'p_offset': offset})
        page = _page(raw, lambda item: _assignment(item, kind=candidate_kind))
        if any(x.interviewer_id != actor or x.state != 'active' for x in page['items']) or len({x.id for x in page['items']}) != len(page['items']):
            raise HTTPException(502, 'Interview assignments could not be confirmed.')
        response.headers['Cache-Control'] = 'no-store'
        return page

    @router.get('/assignments/{assignment_id}')
    def get_assignment(assignment_id: UUID, response: Response, candidate_kind: Kind,
                       _ready=Depends(gate), user=Depends(identity)):
        if not assignment_id.int:
            raise HTTPException(422, 'Invalid assignment.')
        kind_gate(candidate_kind)
        raw = rpc('m9_interviewer_get', user, {'p_id': str(assignment_id), 'p_candidate_kind': candidate_kind})
        if not isinstance(raw, dict) or set(raw) != {'assignment', 'interview', 'scorecard'}:
            raise HTTPException(502, 'Interview assignment could not be confirmed.')
        actor = _actor(user)
        assignment = _assignment(raw['assignment'], assignment_id=assignment_id, kind=candidate_kind)
        try:
            interview = InterviewProjection.model_validate(raw['interview'])
            if (assignment.interviewer_id != actor or assignment.state != 'active'
                    or interview.id != assignment.interview_id or interview.candidate_kind != candidate_kind
                    or interview.status == 'cancelled'
                    or interview.framework_approved_by != assignment.created_by):
                raise ValueError('Invalid interview scope.')
            score = None if raw['scorecard'] is None else _score(raw['scorecard'], assignment=assignment_id,
                client=assignment.client_id, job=assignment.job_id, interview=interview.id, kind=candidate_kind, interviewer=actor)
            if score is not None and not {e.competency_name for e in score.evaluations}.issubset({c.name for c in interview.framework.competencies}):
                raise ValueError('Invalid scorecard competencies.')
        except (ValidationError, ValueError, TypeError):
            raise HTTPException(502, 'Interview assignment could not be confirmed.') from None
        response.headers['Cache-Control'] = 'no-store'
        return {'assignment': assignment, 'interview': interview, 'scorecard': score}

    @router.post('/assignments/{assignment_id}/scorecards')
    def submit(assignment_id: UUID, data: SubmissionInput, response: Response,
               _ready=Depends(gate), user=Depends(identity)):
        if not assignment_id.int:
            raise HTTPException(422, 'Invalid assignment.')
        kind_gate(data.candidate_kind)
        raw = rpc('m9_interviewer_submit', user, {'p_id': str(assignment_id), 'p_request_id': str(data.request_id),
                  'p_expected_revision': data.expected_revision, 'p_candidate_kind': data.candidate_kind,
                  'p_evaluations': [e.model_dump(mode='json') for e in data.evaluations]})
        value = _score(raw, assignment=assignment_id, kind=data.candidate_kind, interviewer=_actor(user))
        if value.request_id != data.request_id or value.revision != data.expected_revision + 1 or value.evaluations != data.evaluations:
            raise HTTPException(502, 'Interview scorecard could not be confirmed.')
        response.headers['Cache-Control'] = 'no-store'
        return value

    @router.get('/assignments/{assignment_id}/history')
    def history(assignment_id: UUID, response: Response, candidate_kind: Kind, offset: int = Query(0, ge=0, le=1000000),
                _ready=Depends(gate), user=Depends(identity)):
        if not assignment_id.int:
            raise HTTPException(422, 'Invalid assignment.')
        kind_gate(candidate_kind)
        raw = rpc('m9_interviewer_history', user, {'p_id': str(assignment_id), 'p_candidate_kind': candidate_kind, 'p_offset': offset})
        page = _page(raw, lambda item: _score(item, assignment=assignment_id, kind=candidate_kind, interviewer=_actor(user)))
        if len({x.revision for x in page['items']}) != len(page['items']):
            raise HTTPException(502, 'Interview history could not be confirmed.')
        response.headers['Cache-Control'] = 'no-store'
        return page

    @router.get('/clients/{client_id}/jobs/{job_id}/interviews/{interview_id}/scorecards')
    def owner_scores(client_id: UUID, job_id: UUID, interview_id: UUID, response: Response, candidate_kind: Kind,
                     offset: int = Query(0, ge=0, le=1000000), _ready=Depends(gate), user=Depends(identity)):
        if not client_id.int or not job_id.int or not interview_id.int:
            raise HTTPException(422, 'Invalid interview scope.')
        kind_gate(candidate_kind)
        raw = rpc('m9_owner_interviewer_scores', user, {'p_client_id': str(client_id), 'p_job_id': str(job_id),
                  'p_interview_id': str(interview_id), 'p_candidate_kind': candidate_kind, 'p_offset': offset})
        page = _page(raw, lambda item: _score(item, client=client_id, job=job_id, interview=interview_id, kind=candidate_kind))
        if len({(x.assignment_id, x.revision) for x in page['items']}) != len(page['items']):
            raise HTTPException(502, 'Interview scorecards could not be confirmed.')
        response.headers['Cache-Control'] = 'no-store'
        return page

    @router.get('/clients/{client_id}/jobs/{job_id}/interviews/{interview_id}/assignments')
    def owner_assignments(client_id: UUID, job_id: UUID, interview_id: UUID, response: Response, candidate_kind: Kind,
                          offset: int = Query(0, ge=0, le=1000000), _ready=Depends(metadata_gate), user=Depends(identity)):
        if not client_id.int or not job_id.int or not interview_id.int:
            raise HTTPException(422, 'Invalid interview scope.')
        # Metadata is needed for owner recovery/revocation even when the HUNT
        # content gate is closed. The RPC independently enforces ownership.
        raw = rpc('m9_owner_interview_assignments', user, {'p_client_id': str(client_id), 'p_job_id': str(job_id),
                  'p_interview_id': str(interview_id), 'p_candidate_kind': candidate_kind, 'p_offset': offset})
        page = _page(raw, lambda item: _assignment(item, client=client_id, job=job_id, interview=interview_id, kind=candidate_kind))
        if any(x.created_by != _actor(user) for x in page['items']) or len({x.id for x in page['items']}) != len(page['items']):
            raise HTTPException(502, 'Interview assignments could not be confirmed.')
        response.headers['Cache-Control'] = 'no-store'
        return page

    @router.get('/clients/{client_id}/jobs/{job_id}/interviews/{interview_id}/assignments/history')
    def owner_history(client_id: UUID, job_id: UUID, interview_id: UUID, response: Response, candidate_kind: Kind,
                      offset: int = Query(0, ge=0, le=1000000), _ready=Depends(metadata_gate), user=Depends(identity)):
        if not client_id.int or not job_id.int or not interview_id.int:
            raise HTTPException(422, 'Invalid interview scope.')
        # Scope-bound audit metadata remains available for offboarding.
        raw = rpc('m9_owner_interview_assignment_history', user, {'p_client_id': str(client_id), 'p_job_id': str(job_id),
                  'p_interview_id': str(interview_id), 'p_candidate_kind': candidate_kind, 'p_offset': offset})
        try:
            if (not isinstance(raw, dict) or set(raw) != {'events', 'has_more'} or not isinstance(raw['events'], list)
                    or len(raw['events']) > 25 or type(raw['has_more']) is not bool):
                raise ValueError('Invalid events.')
            events = [AssignmentEvent.model_validate(item) for item in raw['events']]
            if (any(x.client_id != client_id or x.job_id != job_id or x.interview_id != interview_id for x in events)
                    or any(x.action in ('assigned', 'revoked') and x.actor_id != _actor(user) for x in events)
                    or len({x.id for x in events}) != len(events)):
                raise ValueError('Invalid event scope.')
        except (ValidationError, ValueError, TypeError):
            raise HTTPException(502, 'Interview history could not be confirmed.') from None
        response.headers['Cache-Control'] = 'no-store'
        return {'events': events, 'has_more': raw['has_more']}

    return router
