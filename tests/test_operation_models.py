"""Units, calendar reconciliation, time travel and paired operating-model evaluation."""
from io import BytesIO
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from clicomap.research_validation.operations import (
    SCHEMAS, read_operation_source, operating_months, reconcile_annual, annual_features)
from clicomap.research_validation.operation_models import (
    MODELS, evaluate_operations, operation_decisions, validate_operation_protocol)
from clicomap.research_validation.operation_suite import run_operations
from clicomap.research_validation.sources import digest, save_blob


def protocol():
    p = json.loads((Path(__file__).parents[1]/'data/case_validation/operation_protocol.json').read_bytes())
    p.update(target_period='2021-01/2022-12', test_year=2022)
    return p


def source(frame, kind):
    body = frame.to_csv(index=False).encode('cp949')
    return body, dict(id='operation_'+kind, adapter=kind, company='west', encoding='cp949',
        sha256=digest(body), expected_rows=len(frame), columns=list(frame.columns),
        unit={'fuel': 'per_row_Ton_Kg_KL', 'performance': 'MW_MWh_percent', 'utilization': 'percent'}[kind],
        source_page='https://www.data.go.kr/source', download_url='https://www.data.go.kr/file',
        role='features_after_reconciliation')


@pytest.fixture(scope='module')
def inputs():
    rows = []
    for unit in [1, 2]:
        for month in pd.period_range('2016-01', '2023-12', freq='M'):
            load = .25 + .04*month.month + .01*unit
            gen = 100*24*month.days_in_month*load
            rows.append({'발전소': '태안', '호기': f'{unit}호기', '날짜': str(month),
                '발전용량(MW)': 100, '발전량(MWh)': gen, 'SOx': gen*(.002+.001*load),
                'NOx': gen*(.003+.001*load), '먼지(TSP)': .1, '비고': ''})
    raw = pd.DataFrame(rows)
    body = raw.to_csv(index=False).encode('utf-8-sig')
    spec = dict(id='west', adapter='west_monthly_t', encoding='utf-8-sig', sha256=digest(body),
        expected_rows=len(raw), unit='t/month', source_page='https://www.data.go.kr/monthly',
        download_url='https://www.data.go.kr/monthly.csv')
    monthly = operating_months(body, spec)
    perf, fuel, util = [], [], []
    for (year, unit), x in monthly[monthly.pollutant.eq('NOx')].groupby(['year', 'unit_id']):
        gen = x.generation_mwh.sum()
        name = '태안#'+unit.removesuffix('호기')
        cf = gen/(100*24*x.days.sum())*100
        perf.append([year, name, '유연탄', 100, gen, 40., cf])
        fuel.append([year, name, '유연탄', gen*.4, 'Ton'])
        util.append([year, name, '유연탄', cf])
    sources = [source(pd.DataFrame(values, columns=SCHEMAS[kind]), kind)
        for values, kind in [(perf, 'performance'), (fuel, 'fuel'), (util, 'utilization')]]
    frames = [read_operation_source(b, s) for b, s in sources]
    audit = reconcile_annual(*frames, monthly, protocol())
    return monthly, audit, sources, body, spec


def test_mixed_mass_units_preserve_volume_and_reject_unreviewed_units():
    raw = pd.DataFrame([[2020, '태안#1', '유연탄', 1000, 'Ton'],
                        [2020, '서인천복합CC#1', 'LNG', 1000, 'Kg'],
                        [2020, '평택기력#1', '중유', 1000, 'KL']], columns=SCHEMAS['fuel'])
    b, s = source(raw, 'fuel')
    x = read_operation_source(b, s)
    assert x.fuel_t.iloc[:2].tolist() == [1000., 1.]
    assert pd.isna(x.fuel_t.iloc[2])
    assert x.fuel_unit_status.iloc[2] == 'volume_not_converted_to_mass'
    assert x.mapping_status.iloc[1] == 'outside_reviewed_scope'
    with pytest.raises(ValueError, match='company'):
        read_operation_source(b, {**s, 'company': 'koen'})
    raw.loc[0, '단위'] = 'unknown'
    b, s = source(raw, 'fuel')
    with pytest.raises(ValueError, match='unit'): read_operation_source(b, s)


def test_duplicates_hash_and_nonfinite_are_rejected(inputs):
    _, _, sources, _, _ = inputs
    b, s = sources[0]
    with pytest.raises(ValueError, match='version'): read_operation_source(b+b' ', s)
    raw = pd.read_csv(BytesIO(b), encoding='cp949')
    b2, s2 = source(pd.concat([raw, raw.iloc[[0]]]), 'performance')
    with pytest.raises(ValueError, match='duplicate'): read_operation_source(b2, s2)
    raw.loc[0, '발전량(MWh)'] = np.inf
    b2, s2 = source(raw, 'performance')
    with pytest.raises(ValueError, match='nonfinite'): read_operation_source(b2, s2)


def test_partial_calendar_and_disagreeing_annual_totals_are_not_features(inputs):
    monthly, audit, sources, _, _ = inputs
    assert audit.feature_eligible.all()
    frames = [read_operation_source(b, s) for b, s in sources]
    broken = monthly[~monthly.month.eq('2019-12')]
    actual = reconcile_annual(*frames, broken, protocol())
    assert not actual[actual.year == 2019].feature_eligible.any()
    frames[0].loc[frames[0].year == 2020, 'annual_generation_mwh'] /= 2
    actual = reconcile_annual(*frames, monthly, protocol())
    assert actual[actual.year == 2020].reasons.str.contains('generation_disagreement').all()
    assert not actual[actual.year == 2020].feature_eligible.any()
    frames[1]['company'] = 'koen'
    with pytest.raises(ValueError, match='wrong-company'):
        reconcile_annual(*frames, monthly, protocol())


def test_missing_reported_utilization_cannot_pass_a_numeric_tolerance(inputs):
    monthly, _, sources, _, _ = inputs
    frames = [read_operation_source(b, s) for b, s in sources]
    frames[0].loc[frames[0].year == 2020, 'utilization_pct'] = np.nan
    audit = reconcile_annual(*frames, monthly, protocol())
    assert not audit[audit.year == 2020].feature_eligible.any()
    assert audit[audit.year == 2020].reasons.str.contains('calendar_utilization_disagreement').all()


def test_annual_features_respect_availability_and_expiry(inputs):
    _, audit, _, _, _ = inputs
    assert annual_features(audit, '1호기', '2021-06', protocol())['annual_feature_year'] == 2019
    assert annual_features(audit, '1호기', '2021-07', protocol())['annual_feature_year'] == 2020
    old = audit[audit.year <= 2017]
    assert annual_features(old, '1호기', '2021-01', protocol()) is None
    assert annual_features(audit, 'unknown', '2021-01', protocol()) is None


@pytest.fixture(scope='module')
def evaluated(inputs):
    return evaluate_operations(inputs[0], inputs[1], protocol())


def test_common_cohorts_and_development_only_selection(evaluated):
    predictions, excluded, scores, _ = evaluated
    assert not predictions.empty
    assert predictions.groupby(['mode', 'pollutant', 'unit_id', 'month']).model.nunique().eq(len(MODELS)).all()
    assert excluded.reason.eq('missing_target_record').any()
    before = operation_decisions(scores)
    changed = scores.copy()
    changed.loc[changed.phase.eq('retrospective_test'), 'macro_plant_mae_t'] *= 20
    after = operation_decisions(changed)
    assert [d['selected_on_development'] for d in before] == [d['selected_on_development'] for d in after]
    assert all(not d['auto_promote'] and not d['policy_effect_validated'] for d in after)


def test_future_mass_activity_and_annual_records_cannot_change_january_forecasts(inputs, evaluated):
    monthly, audit = inputs[0].copy(), inputs[1].copy()
    monthly.loc[monthly.month >= '2021-10', 'emissions_t'] *= 3
    # Different future target activity changes reconstruction, not forecast inputs.
    monthly.loc[monthly.month >= '2022-01', 'generation_mwh'] *= .9
    monthly.loc[monthly.month >= '2022-01', 'load_fraction'] *= .9
    audit.loc[audit.year >= 2021, 'fuel_t_per_mwh'] *= 5
    after, _, _, _ = evaluate_operations(monthly, audit, protocol())
    def values(x, mode):
        return x[x.month.eq('2022-01') & x['mode'].eq(mode)].sort_values(['pollutant','unit_id','model']).predicted_t.to_numpy()
    np.testing.assert_allclose(values(evaluated[0], 'past_activity_forecast'), values(after, 'past_activity_forecast'))
    assert not np.allclose(values(evaluated[0], 'observed_activity_reconstruction'), values(after, 'observed_activity_reconstruction'))


def test_zero_or_missing_mass_not_imputed_into_accuracy(inputs):
    m = inputs[0].copy()
    m.loc[m.month.eq('2022-01'), ['emissions_t', 'mass_status']] = [0., 'zero_cause_unconfirmed']
    result, excluded, _, _ = evaluate_operations(m, inputs[1], protocol())
    assert not result.month.eq('2022-01').any()
    assert excluded[excluded.month.eq('2022-01')].reason.eq('target_mass_or_load_not_eligible').sum() == 4


def test_protocol_rejects_silent_hyperparameter_or_time_change():
    for key, value in [('mass_delay_months', 0), ('auto_promote', True), ('candidate_models', ['invented']),
                       ('tree_parameters', {}), ('test_year', 2000)]:
        with pytest.raises(ValueError): validate_operation_protocol({**protocol(), key: value})


def test_collection_runs_offline_and_preserves_reference_sources(tmp_path, inputs):
    _, _, sources, body, spec = inputs
    cache = tmp_path/'clicomap/data/raw/cache'
    for b, _ in sources: save_blob(cache, b)
    reference = b'name,nominal_removal_percent\nexample,99\n'
    save_blob(cache, reference)
    catalog = dict(id='koen_design', adapter='catalog', sha256=digest(reference), expected_rows=1,
        columns=['name', 'nominal_removal_percent'], encoding='utf-8', company='koen',
        source_page='https://www.data.go.kr/design', download_url='https://www.data.go.kr/design.csv',
        role='screened_reference_not_model_input')
    reg = dict(datasets=[spec], operation_datasets=[s for _, s in sources]+[catalog])
    summary, tables, receipts, failures = run_operations(reg, {'west': body}, tmp_path, cache,
                                                        protocol(), offline=True, refresh=False)
    assert not failures
    assert summary['eligible_annual_unit_years'] == 16
    assert summary['decisions'] and 'operation_load_scores' in tables
    assert summary['sources'][-1]['role'] == 'screened_reference_not_model_input'
    assert tables['operation_source_koen_design'].nominal_removal_percent.iloc[0] == '99'
    assert all(r['status'] == 'verified_local' for r in receipts)


def test_full_suite_includes_operation_protocol_and_verifiable_artifacts(tmp_path, inputs):
    from clicomap.research_validation.suite import run_suite
    _, _, sources, body, spec = inputs
    cache = tmp_path/'clicomap/data/raw/cache'
    for b in [body]+[b for b, _ in sources]: save_blob(cache, b)
    path = tmp_path/'data/case_validation/operation_protocol.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(protocol()), encoding='utf-8')
    reg = dict(schema_version=1, datasets=[spec], cases=[],
        operation_datasets=[s for _, s in sources], operation_protocol_path='data/case_validation/operation_protocol.json')
    registry = tmp_path/'registry.json'
    registry.write_text(json.dumps(reg), encoding='utf-8')
    out, summary = run_suite(tmp_path, registry, tmp_path/'tmp/reports', cache, offline=True)
    assert summary['status'] == 'complete'
    assert summary['operation_evaluation']['decisions']
    manifest = json.loads((out/'manifest.json').read_bytes())
    assert manifest['operation_protocol_sha256'] == digest(path.read_bytes())
    assert 'scikit-learn' in manifest['environment']
    for name in ['operation_protocol_snapshot.json', 'operation_scores.csv', 'operation_annual_audit.csv']:
        assert manifest['artifacts'][name] == digest((out/name).read_bytes())
    assert '공개 운전자료 수집과 모델 비교' in (out/'report.html').read_text(encoding='utf-8')
