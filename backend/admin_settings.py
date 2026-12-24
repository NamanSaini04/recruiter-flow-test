"""Pure versioned settings values for isolated Module 9 development.

No authorization, database persistence, publication, policy execution, or
candidate scoring is performed here. Knock-out and library definitions are
bounded data only: their semantics require a separately approved evaluator.
"""

from decimal import Decimal
from fractions import Fraction
import json
import math
import unicodedata
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

if __package__:
    from .candidate_assessment import validate_number
    from .stage_scoring import validate_stage_weights
else:
    from candidate_assessment import validate_number
    from stage_scoring import validate_stage_weights

_MAX_REVISION = 2_147_483_647
_MAX_PRECISION = 256
_MAX_POINTS = Decimal('1000000000')  # Technical input bound, not a scoring policy.


def _number(value, *, maximum=Decimal(100)):
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError('A finite numeric value is required.')
    result = Decimal(str(value))
    if not result.is_finite() or result < 0 or result > maximum:
        raise ValueError('Numeric value is out of range.')
    if len(result.as_tuple().digits) > _MAX_PRECISION or abs(result.as_tuple().exponent) > _MAX_PRECISION:
        raise ValueError('Numeric precision is unsupported.')
    return result


def _percentage(value):
    result = validate_number(value)
    if len(result.as_tuple().digits) > _MAX_PRECISION or abs(result.as_tuple().exponent) > _MAX_PRECISION:
        raise ValueError('Numeric precision is unsupported.')
    return result


def _visible_text(value):
    if not isinstance(value, str) or not value or value != value.strip() or len(value) > 120:
        raise ValueError('A bounded nonempty identifier is required.')
    if not any(not c.isspace() and not unicodedata.category(c).startswith('C') for c in value):
        raise ValueError('A visible identifier is required.')
    if any(unicodedata.category(c) in ('Cc', 'Cf', 'Cs') for c in value):
        raise ValueError('Control characters are not allowed.')
    return value


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate document key.')
        result[key] = value
    return result


def _canonical_document(value):
    """Freeze a bounded JSON object without evaluating or interpreting it."""
    if isinstance(value, str):
        try:
            length = len(value.encode('utf-8'))
        except UnicodeError as exc:
            raise ValueError('Invalid document text.') from exc
        if length > 1_048_576:
            raise ValueError('Document too large.')
        try:
            value = json.loads(value, object_pairs_hook=_unique_pairs,
                               parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Invalid number.')))
        except (TypeError, ValueError, RecursionError) as exc:
            raise ValueError('Invalid document.') from exc
    if type(value) is not dict:
        raise ValueError('Document must be an object.')
    stack = [(value, 0)]
    nodes = 0
    while stack:
        current, depth = stack.pop()
        nodes += 1
        if nodes > 10_000 or depth > 8:
            raise ValueError('Document is too complex.')
        if type(current) is dict:
            if len(current) > 1_000:
                raise ValueError('Document is too complex.')
            for key, child in current.items():
                if not isinstance(key, str) or not key or len(key) > 120 or '\x00' in key:
                    raise ValueError('Invalid document key.')
                stack.append((child, depth + 1))
        elif type(current) is list:
            if len(current) > 1_000:
                raise ValueError('Document is too complex.')
            stack.extend((child, depth + 1) for child in current)
        elif isinstance(current, str):
            if len(current) > 4_000 or '\x00' in current:
                raise ValueError('Invalid document text.')
        elif current is None or type(current) is bool:
            pass
        elif type(current) is int:
            if abs(current) > 1_000_000_000:
                raise ValueError('Invalid document number.')
        elif type(current) is float:
            if not math.isfinite(current) or abs(current) > 1_000_000_000:
                raise ValueError('Invalid document number.')
        else:
            raise ValueError('Document must contain only JSON values.')
    try:
        result = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
        if len(result.encode('utf-8')) > 1_048_576:
            raise ValueError('Document too large.')
        return result
    except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
        raise ValueError('Invalid document.') from exc


class _FrozenModel(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, validate_default=True, hide_input_in_errors=True)


class StageWeights(_FrozenModel):
    cv: Decimal = Decimal(30)
    questionnaire: Decimal = Decimal(10)
    psychometric: Decimal = Decimal(25)
    interview: Decimal = Decimal(35)

    @field_validator('cv', 'questionnaire', 'psychometric', 'interview', mode='before')
    @classmethod
    def valid_percentage(cls, value):
        return _percentage(value)

    @model_validator(mode='after')
    def total_is_exact(self):
        validate_stage_weights(self.model_dump())
        return self


class CompetencyWeight(_FrozenModel):
    name: str
    weight: Decimal

    _name = field_validator('name', mode='before')(_visible_text)
    _weight = field_validator('weight', mode='before')(_percentage)


class TierCutoffs(_FrozenModel):
    tier_1_minimum: Decimal
    tier_2_minimum: Decimal

    _cutoffs = field_validator('tier_1_minimum', 'tier_2_minimum', mode='before')(_percentage)

    @model_validator(mode='after')
    def ordered(self):
        if self.tier_1_minimum <= self.tier_2_minimum:
            raise ValueError('Tier 1 must start above Tier 2.')
        return self


class DataDefinition(_FrozenModel):
    # Canonical string avoids retaining a mutable caller-supplied dict. Its
    # repr is hidden; do not log it or put private banks in the public repo.
    data: str = Field(repr=False)

    _data = field_validator('data', mode='before')(_canonical_document)

    def as_object(self):
        return json.loads(self.data)


class QuestionSetting(_FrozenModel):
    question_id: int = Field(strict=True, ge=1, le=_MAX_REVISION)
    points: Decimal | None = None
    knockout: DataDefinition | None = None

    @field_validator('points', mode='before')
    @classmethod
    def valid_points(cls, value):
        return None if value is None else _number(value, maximum=_MAX_POINTS)

    @model_validator(mode='after')
    def knockout_has_definition(self):
        if self.knockout is not None and not self.knockout.as_object():
            raise ValueError('Knock-out definition must not be empty.')
        return self


class LibraryItem(_FrozenModel):
    """Editable data-only library item; no actual question content is supplied."""
    key: str
    revision: int = Field(strict=True, ge=1, le=_MAX_REVISION)
    definition: DataDefinition

    _key = field_validator('key', mode='before')(_visible_text)


class AdminSettings(_FrozenModel):
    stage_weights: StageWeights = Field(default_factory=StageWeights)
    # The specification's starting threshold is 15% above band. Neither a
    # salary flag nor a hiring outcome is computed by this model.
    salary_amber_max_above_percent: Decimal = Decimal(15)
    # 75/50 tier cutoffs in the specification are explicitly proposals.
    tier_cutoffs: TierCutoffs | None = None
    competency_weights: tuple[CompetencyWeight, ...] = Field(default=(), max_length=100)
    questions: tuple[QuestionSetting, ...] = Field(default=(), max_length=1_000)
    question_banks: tuple[LibraryItem, ...] = Field(default=(), max_length=100)
    templates: tuple[LibraryItem, ...] = Field(default=(), max_length=100)

    @field_validator('salary_amber_max_above_percent', mode='before')
    @classmethod
    def valid_salary_threshold(cls, value):
        return _number(value, maximum=_MAX_POINTS)

    @field_validator('competency_weights', 'questions', 'question_banks', 'templates', mode='before')
    @classmethod
    def ordered_items(cls, value):
        if not isinstance(value, (list, tuple)):
            raise ValueError('Items must be ordered.')
        return value

    @model_validator(mode='after')
    def no_duplicates_and_valid_competencies(self):
        names = [x.name.casefold() for x in self.competency_weights]
        if len(names) != len(set(names)):
            raise ValueError('Duplicate competency.')
        if names and sum((Fraction(x.weight) for x in self.competency_weights), Fraction(0)) != 100:
            raise ValueError('Competency weights must total 100.')
        ids = [x.question_id for x in self.questions]
        if len(ids) != len(set(ids)):
            raise ValueError('Duplicate question.')
        for items in (self.question_banks, self.templates):
            keys = [x.key.casefold() for x in items]
            if len(keys) != len(set(keys)):
                raise ValueError('Duplicate library item.')
        return self


class PlatformSettingsVersion(_FrozenModel):
    revision: int = Field(strict=True, ge=1, le=_MAX_REVISION)
    settings: AdminSettings


class JobSettingsVersion(_FrozenModel):
    job_id: UUID
    revision: int = Field(strict=True, ge=1, le=_MAX_REVISION)
    source_default_revision: int = Field(strict=True, ge=1, le=_MAX_REVISION)
    settings: AdminSettings

    @field_validator('job_id')
    @classmethod
    def nonzero_job(cls, value):
        if not value.int:
            raise ValueError('Invalid job.')
        return value


def initial_platform_settings():
    return PlatformSettingsVersion(revision=1, settings=AdminSettings())


def _validated_settings(value):
    if not isinstance(value, AdminSettings):
        raise ValueError('Validated settings are required.')
    # Revalidate a dump, rather than trusting model_copy(update=...), which
    # intentionally bypasses Pydantic validation.
    return AdminSettings.model_validate(value.model_dump(warnings='none'))


def revise_platform_settings(current, proposed):
    if not isinstance(current, PlatformSettingsVersion):
        raise ValueError('Invalid platform snapshot.')
    PlatformSettingsVersion.model_validate(current.model_dump(warnings='none'))
    proposed = _validated_settings(proposed)
    if proposed == current.settings:
        return current
    return PlatformSettingsVersion(revision=current.revision + 1, settings=proposed)


def create_job_settings(defaults, job_id):
    if not isinstance(defaults, PlatformSettingsVersion):
        raise ValueError('Invalid platform snapshot.')
    PlatformSettingsVersion.model_validate(defaults.model_dump(warnings='none'))
    return JobSettingsVersion(job_id=job_id, revision=1, source_default_revision=defaults.revision,
                              settings=_validated_settings(defaults.settings))


def revise_job_settings(current, proposed):
    if not isinstance(current, JobSettingsVersion):
        raise ValueError('Invalid job snapshot.')
    JobSettingsVersion.model_validate(current.model_dump(warnings='none'))
    proposed = _validated_settings(proposed)
    if proposed == current.settings:
        return current
    return JobSettingsVersion(job_id=current.job_id, revision=current.revision + 1,
                              source_default_revision=current.source_default_revision, settings=proposed)
