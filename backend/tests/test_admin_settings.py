"""Fictional inputs for the pure, disconnected settings domain."""
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from backend.admin_settings import (
    AdminSettings, CompetencyWeight, DataDefinition, JobSettingsVersion,
    LibraryItem, PlatformSettingsVersion, QuestionSetting, StageWeights,
    TierCutoffs, create_job_settings, initial_platform_settings,
    revise_job_settings, revise_platform_settings,
)


def with_changes(settings, **changes):
    values = settings.model_dump()
    values.update(changes)
    return AdminSettings.model_validate(values)


def test_only_confirmed_defaults_and_no_proposed_tier_cutoffs():
    initial = initial_platform_settings()
    assert initial.revision == 1
    assert initial.settings.stage_weights.model_dump() == {
        'cv': 30, 'questionnaire': 10, 'psychometric': 25, 'interview': 35,
    }
    assert initial.settings.salary_amber_max_above_percent == Decimal(15)
    assert initial.settings.tier_cutoffs is None
    assert initial.settings.competency_weights == initial.settings.questions == ()
    assert initial.settings.question_banks == initial.settings.templates == ()


def test_existing_job_keeps_copied_defaults_until_explicitly_changed():
    first = initial_platform_settings()
    job_a = create_job_settings(first, uuid4())
    new_values = with_changes(first.settings, stage_weights={
        'cv': 40, 'questionnaire': 10, 'psychometric': 20, 'interview': 30,
    }, salary_amber_max_above_percent=12)
    second = revise_platform_settings(first, new_values)
    job_b = create_job_settings(second, uuid4())
    assert second.revision == 2
    assert job_a.settings.stage_weights.cv == 30
    assert job_a.settings.salary_amber_max_above_percent == 15
    assert job_a.source_default_revision == 1
    assert job_b.settings.stage_weights.cv == 40
    assert job_b.source_default_revision == 2
    assert first.settings.stage_weights.cv == 30
    revised = revise_job_settings(job_a, new_values)
    assert revised.revision == 2 and revised.source_default_revision == 1
    assert revised.settings.stage_weights.cv == 40
    assert job_a.settings.stage_weights.cv == 30
    assert revise_job_settings(revised, revised.settings) is revised
    assert revise_platform_settings(second, second.settings) is second


def test_fictional_settings_are_immutable_and_copy_caller_data():
    rule = {'operator': 'fictional', 'values': ['example']}
    bank = {'items': [{'id': 'demo-1', 'prompt': 'Fictional item'}]}
    current = AdminSettings(
        competency_weights=[{'name': 'Fictional skill A', 'weight': 60}, {'name': 'Fictional skill B', 'weight': 40}],
        questions=[{'question_id': 1, 'points': 3.5, 'knockout': {'data': rule}}],
        question_banks=[{'key': 'fictional bank', 'revision': 1, 'definition': {'data': bank}}],
        templates=[{'key': 'fictional email', 'revision': 1, 'definition': {'data': {'body': 'Fictional template'}}}],
        tier_cutoffs={'tier_1_minimum': 80, 'tier_2_minimum': 50},
    )
    rule['values'].append('changed')
    bank['items'][0]['prompt'] = 'changed'
    assert current.questions[0].knockout.as_object()['values'] == ['example']
    assert current.question_banks[0].definition.as_object()['items'][0]['prompt'] == 'Fictional item'
    leaked_copy = current.question_banks[0].definition.as_object()
    leaked_copy['items'].clear()
    assert len(current.question_banks[0].definition.as_object()['items']) == 1
    assert 'Fictional item' not in repr(current)
    with pytest.raises(ValidationError):
        current.salary_amber_max_above_percent = 18


@pytest.mark.parametrize('bad', [True, '30', -1, 101, float('nan'), float('inf'), Decimal('0E-999999')])
def test_stage_weights_reject_invalid_numbers(bad):
    with pytest.raises((ValueError, ValidationError)):
        StageWeights(cv=bad, questionnaire=10, psychometric=25, interview=35)


def test_exact_weight_total_and_configurable_tiers():
    with pytest.raises(ValidationError):
        StageWeights(cv=Decimal('29.99999999999999999999999999999'), questionnaire=10, psychometric=25, interview=35)
    assert StageWeights(cv=30, questionnaire=10, psychometric=25, interview=35).cv == 30
    with pytest.raises(ValidationError):
        TierCutoffs(tier_1_minimum=50, tier_2_minimum=50)
    assert TierCutoffs(tier_1_minimum=80, tier_2_minimum=45).tier_1_minimum == 80


@pytest.mark.parametrize('bad', [-1, True, '1', float('nan'), float('inf'), Decimal('0E-999999'), 1_000_000_001])
def test_question_points_reject_invalid_values(bad):
    with pytest.raises((ValueError, ValidationError)):
        QuestionSetting(question_id=1, points=bad)


def test_question_and_competency_identifiers_and_totals_are_validated():
    with pytest.raises(ValidationError):
        AdminSettings(questions=[QuestionSetting(question_id=1), QuestionSetting(question_id=1)])
    with pytest.raises(ValidationError):
        AdminSettings(competency_weights=[CompetencyWeight(name='Skill', weight=60)])
    with pytest.raises(ValidationError):
        AdminSettings(competency_weights=[{'name': 'Skill', 'weight': 50}, {'name': 'skill', 'weight': 50}])
    with pytest.raises(ValidationError):
        QuestionSetting(question_id=True, points=1)
    with pytest.raises(ValidationError):
        QuestionSetting(question_id=1, knockout={'data': {}})
    with pytest.raises(ValidationError):
        AdminSettings(questions={QuestionSetting(question_id=1)})


@pytest.mark.parametrize('bad', [[], {'x': float('nan')}, {'x': object()}, '{"x":1,"x":2}', {'bad\x00key': 1}, {'x': '\x00'}])
def test_generic_definitions_reject_invalid_or_non_json_values(bad):
    with pytest.raises((ValueError, ValidationError)):
        DataDefinition(data=bad)


def test_generic_definitions_are_bounded_and_round_trip_canonically():
    with pytest.raises(ValidationError):
        DataDefinition(data={'x': 'a' * 4001})
    with pytest.raises(ValidationError):
        DataDefinition(data={'x': {'x': {'x': {'x': {'x': {'x': {'x': {'x': {'x': 1}}}}}}}}})
    doc = DataDefinition(data={'z': 1, 'a': [True, None, 1.5]})
    assert DataDefinition.model_validate(doc.model_dump()) == doc
    assert doc.as_object() == {'a': [True, None, 1.5], 'z': 1}
    cyclic = {}
    cyclic['self'] = cyclic
    with pytest.raises(ValidationError):
        DataDefinition(data=cyclic)
    with pytest.raises(ValidationError):
        DataDefinition(data='\ud800')


def test_duplicate_library_keys_rejected_within_each_library():
    item = {'key': 'Fictional', 'revision': 1, 'definition': {'data': {}}}
    with pytest.raises(ValidationError):
        AdminSettings(templates=[item, {**item, 'key': 'fictional'}])
    with pytest.raises(ValidationError):
        LibraryItem(key='', revision=1, definition={'data': {}})


def test_invalid_job_and_bypassed_snapshot_validation_are_rejected():
    initial = initial_platform_settings()
    with pytest.raises((ValueError, ValidationError)):
        create_job_settings(initial, UUID(int=0))
    corrupted = initial.model_copy(update={'revision': 0})
    with pytest.raises((ValueError, ValidationError)):
        create_job_settings(corrupted, uuid4())
    invalid_settings = initial.settings.model_copy(update={'stage_weights': {'cv': 100}})
    with pytest.raises((ValueError, ValidationError)):
        revise_platform_settings(initial, invalid_settings)
    job = create_job_settings(initial, uuid4())
    bad_job = job.model_copy(update={'revision': True})
    with pytest.raises((ValueError, ValidationError)):
        revise_job_settings(bad_job, job.settings)


def test_revision_overflow_fails_without_mutating_existing_snapshot():
    base = initial_platform_settings()
    platform = PlatformSettingsVersion(revision=2_147_483_647, settings=base.settings)
    changed = with_changes(platform.settings, salary_amber_max_above_percent=10)
    with pytest.raises(ValidationError):
        revise_platform_settings(platform, changed)
    job = JobSettingsVersion(job_id=uuid4(), revision=2_147_483_647, source_default_revision=1, settings=base.settings)
    with pytest.raises(ValidationError):
        revise_job_settings(job, changed)
    assert platform.revision == job.revision == 2_147_483_647
