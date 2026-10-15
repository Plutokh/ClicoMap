from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import pandas as pd
import pytest

from clicomap.data_access.policy_targets import read_context
from clicomap.planning.policy_readiness import assess_targets, all_absent
from clicomap.planning.policy_actions import automatic_absence, make_action, AUTO_NO_TARGET
from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.drafts import new_draft
from clicomap.planning.service import evaluate_plan
from clicomap.planning.daily_export import export_daily_csv
from clicomap.scenarios.regional import POLICY_SECTORS
from planning_support import ROOT, certified_absence_context


def stock():
    return pd.DataFrame([dict(sgg_code='11110', year=2023, sector='도로이동오염원', nox_tpy=366.)])


def assess(frame, context=None, kind='industrial_control', pollutant='NOx'):
    return assess_targets(frame, ['11110'], 2023, kind, pollutant, context)[0]


def test_real_registry_has_factories_outside_complexes_and_no_certified_absence():
    context = read_context(ROOT / 'data/policy_targets/2026-10-15/regional_context.json')
    assert context['quality']['factory_rows'] == 220705
    assert context['quality']['factory_unmapped'] == 2302
    assert context['quality']['regions_with_factory_records'] == 250
    row = next(r for r in context['regions'] if r['region'] == '11110')
    assert row['factory_records'] == 183 and row['inside_complex_factory_records'] == 0
    assert row['absence_certified'] is False and not context['absence_evidence']
    result = assess(stock(), context)
    assert result['status'] == 'missing' and result['target_presence'] == 'unknown'


@pytest.mark.parametrize('change', [dict(year=2025), dict(count=False), dict(coverage_complete=False),
    dict(population='registered_factories_only'), dict(sectors=['製造業']), dict(valid_to='2023-12-01'),
    dict(valid_from='00', valid_to='zz'), dict(source_url='https://city.go.kr.evil.example/'),
    dict(source_sha256='x' * 64)])
def test_incomplete_stale_or_wrong_scope_proofs_never_become_zero(change):
    context = certified_absence_context()
    context['absence_evidence'][0].update(change)
    assert assess(stock(), context)['status'] == 'missing'


def test_positive_other_species_conflicts_with_source_absence_not_only_primary():
    extra = dict(sgg_code='11110', year=2023, sector='제조업 연소', nox_tpy=float('nan'), sox_tpy=2.)
    frame = pd.concat([stock(), pd.DataFrame([extra])])
    assert assess(frame, certified_absence_context())['status'] == 'conflict'


@pytest.mark.parametrize('kind', ['ev_transition', 'vehicle_restriction'])
def test_road_zero_missing_and_invalid_are_distinct(kind):
    assert assess(stock(), kind=kind)['status'] == 'ready'
    assert assess(stock().assign(nox_tpy=0.), kind=kind)['status'] == 'zero_emissions'
    assert assess(stock().assign(nox_tpy=float('nan')), kind=kind)['status'] == 'missing'
    assert assess(pd.concat([stock(), stock()]), kind=kind)['status'] == 'invalid'
    assert assess(stock().assign(nox_tpy=-1.), kind=kind)['status'] == 'invalid'


def test_automatic_absence_replays_exports_and_rejects_changed_evidence(tmp_path):
    context = certified_absence_context()
    d = new_draft('emissions', '11110', project_kind='short_term')
    d.update(year=2024, start='2024-01-01', end='2024-01-07')
    action = make_action('industrial_control', 'temporary', ['11110'], d['start'], d['end'], 'NOx', 30.)
    reports = assess_targets(stock(), ['11110'], 2023, 'industrial_control', 'NOx', context)
    assert all_absent(reports)
    d['plans']['A'] = [automatic_absence(action, reports)]
    assert action['eligible_fraction'] == 1
    assert d['plans']['A'][0]['assumption_note'].startswith(AUTO_NO_TARGET)
    edges = pd.DataFrame([dict(source_sgg='11110', receptor_sgg='11140', distance_km=10., bearing_deg=90., adjacent=False)])
    inputs = PlanningInputs(('11110', '11140'), {'response_model': 'synthetic'}, stock(), edges, target_context=context)
    c = evaluate_plan(d, inputs)
    assert all(r['reduction_tonnes'] == 0 for r in c['records'])
    assert any('자동 판별' in s for s in c['conditions'])
    export_daily_csv(c, inputs, tmp_path / 'daily.csv', {})
    with pytest.raises(ValueError, match='공식 대상 없음'):
        evaluate_plan(d, replace(inputs, target_context=None))
    with pytest.raises(ValueError, match='공식 대상 없음'):
        export_daily_csv(c, replace(inputs, target_context=None), tmp_path / 'other.csv', {})
    changed = deepcopy(context)
    changed['absence_evidence'][0]['source_sha256'] = '1' * 64
    with pytest.raises(ValueError, match='공식 대상 없음'):
        evaluate_plan(d, replace(inputs, target_context=changed))


def test_invalid_other_species_cannot_be_hidden_by_absence_proof():
    extra = dict(sgg_code='11110', year=2023, sector='제조업 연소', nox_tpy=float('nan'), sox_tpy=-2.)
    assert assess(pd.concat([stock(), pd.DataFrame([extra])]), certified_absence_context())['status'] == 'invalid'


def test_registry_hash_mismatch_is_not_read_as_an_empty_region(tmp_path):
    source = ROOT / 'data/policy_targets/2026-10-15'
    target = tmp_path / 'regional_context.json'
    target.write_bytes((source / target.name).read_bytes() + b'\n')
    (tmp_path / 'manifest.json').write_bytes((source / 'manifest.json').read_bytes())
    with pytest.raises(ValueError, match='해시'):
        read_context(target)
