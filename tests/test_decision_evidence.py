"""Capture-time evidence must survive JSON, outages, scope changes and cache hits."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json

import pytest

from clicomap.planning.decision_evidence import capture_evidence, validate_evidence
from clicomap.planning.documents import (snapshot, make_document, document_for_save,
    dumps, parse_document, is_stale, fingerprint)
from clicomap.planning.drafts import new_draft

NOW = datetime(2026, 9, 24, 12, tzinfo=timezone(timedelta(hours=9)))


@pytest.fixture
def context():
    draft = new_draft('emissions', '11110', project_kind='short_term')
    draft.update(start='2026-09-24', end='2026-09-30', year=2026)
    observation = dict(region='11110', sido='서울', city='종로구', scope='종로구', pm25=0,
                       observed_at=NOW.isoformat(), checked_at=NOW.isoformat(), status='ok', broader=False,
                       serviceKey='do-not-save-this-key')
    forecast = dict(region='11110', start=draft['start'], end=draft['end'], sido='서울', areas=['서울'],
                    checked_at=NOW.isoformat(), status='ok', items=[dict(date='2026-09-24',
                    issued_at=NOW.isoformat(), status='ok', grades={'서울': '보통'},
                    cause='대기 정체', overall='전국 원문', serviceKey='do-not-save-this-key')])
    return draft, observation, forecast


def test_allowlisted_capture_does_not_mutate_inputs_or_include_credentials(context):
    draft, obs, forecast = context
    evidence = capture_evidence(*context, now=NOW)
    assert evidence['observation']['pm25'] == 0
    assert len(evidence['forecast']['coverage']) == 7
    assert sum(row['available'] for row in evidence['forecast']['coverage']) == 1
    assert 'serviceKey' not in dumps(evidence) and 'do-not-save' not in dumps(evidence)
    forecast['items'][0]['grades']['서울'] = '나쁨'
    obs['pm25'] = 70
    assert evidence['forecast']['items'][0]['grades']['서울'] == '보통'
    assert evidence['observation']['pm25'] == 0


def test_recheck_age_at_capture_and_failed_attempt_does_not_save_last_success(context):
    draft, obs, forecast = context
    evidence = capture_evidence(*context, now=NOW + timedelta(days=1))
    assert evidence['observation']['status'] == 'stale'
    assert evidence['forecast']['items'][0]['status'] == 'stale'
    assert not any(row['available'] for row in evidence['forecast']['coverage'])
    obs['status'] = 'auth'
    forecast['status'] = 'network'
    evidence = capture_evidence(*context, now=NOW)
    assert evidence['observation']['status'] == 'auth'
    assert evidence['observation']['pm25'] is None
    assert evidence['observation']['observed_at'] is None
    assert evidence['forecast']['items'] == []


def test_region_and_window_do_not_reuse_other_scope(context):
    draft, obs, forecast = context
    draft['region'] = '11140'
    evidence = capture_evidence(*context, now=NOW)
    assert evidence['observation']['status'] == evidence['forecast']['status'] == 'not_checked'
    draft['region'] = '11110'
    draft['end'] = '2026-09-26'
    evidence = capture_evidence(*context, now=NOW)
    assert evidence['observation']['status'] == 'ok'
    assert evidence['forecast']['status'] == 'not_checked'
    assert len(evidence['forecast']['coverage']) == 3


def test_partial_areas_and_invalid_time_are_preserved_without_imputation(context):
    draft, obs, fc = context
    fc['areas'] = ['경기남부', '경기북부']
    fc['sido'] = '경기'
    fc['items'][0].update(grades={'경기남부': '좋음', '경기북부': None}, status='no_grade')
    evidence = capture_evidence(*context, now=NOW)
    assert not evidence['forecast']['coverage'][0]['available']
    fc['items'][0].update(issued_at=None, status='invalid_time')
    assert capture_evidence(*context, now=NOW)['forecast']['items'][0]['issued_at'] is None


@pytest.mark.parametrize('mutation', [
    lambda e: e.update(api_key='forbidden'),
    lambda e: e.update(region='11140'),
    lambda e: e.update(captured_at='2026-09-24T12:00:00'),
    lambda e: e['observation'].update(pm25=float('nan')),
    lambda e: e['observation'].update(checked_at='2026-09-25T12:00:00+09:00'),
    lambda e: e['forecast']['items'][0]['grades'].update(서울='unknown'),
    lambda e: e['forecast']['coverage'][0].update(available=False),
    lambda e: e['forecast']['items'].append(deepcopy(e['forecast']['items'][0])),
])
def test_rejects_invalid_or_unbounded_imports(context, mutation):
    evidence = capture_evidence(*context, now=NOW)
    mutation(evidence)
    with pytest.raises(ValueError):
        validate_evidence(evidence, context[0])


def test_snapshot_evidence_is_separate_from_inputs_and_old_formats(context):
    draft, obs, fc = context
    evidence = capture_evidence(*context, now=NOW)
    original = snapshot(draft, {'response_model': 'test'}, [], [])
    result = snapshot(draft, {'response_model': 'test'}, [], [], decision_evidence=evidence)
    assert 'decision_evidence' not in original
    assert result['input_hash'] == original['input_hash']
    assert not is_stale(result, draft, original['versions'])
    evidence['observation']['pm25'] = 10
    assert result['decision_evidence']['observation']['pm25'] == 0
    assert result['decision_evidence_hash'] == fingerprint(result['decision_evidence'])
    saved = document_for_save(make_document(draft, result))
    assert json.loads(dumps(saved))['calculation']['decision_evidence'] == result['decision_evidence']


def test_long_term_and_legacy_capture_do_not_add_a_fake_forecast():
    for kind in ('long_term', 'legacy'):
        assert capture_evidence(new_draft('emissions', '11110', project_kind=kind)) is None
