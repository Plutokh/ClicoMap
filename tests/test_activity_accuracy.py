"""As-of activity linkage and honest accuracy evaluation, without network access."""
from io import BytesIO
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from clicomap.research_validation.activity import (
    DAILY, MODELS, RECENT, ROLLING_BASE, forecast_month, normalize_daily,
    reconcile_daily, rolling_benchmark, validate_protocol)
from clicomap.research_validation.accuracy import accuracy_table, rolling_accuracy, rolling_decisions
from clicomap.research_validation.normalize import normalize_source
from clicomap.research_validation.sources import digest, save_blob
from clicomap.research_validation.suite import run_suite


def sources():
    dates = pd.date_range('2019-01-01', '2022-12-31')
    d = pd.DataFrame({'기관명': '한국서부발전', '발전소명': '태안', '호기': '1', '발전원': '유연탄',
        '연월일': dates.strftime('%Y-%m-%d'), '설비용량(MW)': 100,
        '발전량(MWh)': 100 + dates.month*10 + (dates.year-2019)*20,
        '열효율(퍼센트)': 40, '이용율(퍼센트)': 20})
    body = d.to_csv(index=False).encode('cp949')
    spec = dict(id='daily', adapter='west_taean_daily_mwh', unit='MWh/day', sha256=digest(body),
        encoding='cp949', expected_rows=len(d), actual_period='2019-01-01/2022-12-31',
        unit_mapping={'1': '1호기'}, emissions_dataset_id='west', rounding_tolerance_mwh=1., monthly_generation_quantum_mwh=1.,
        source_page='https://www.data.go.kr/data/15106338/fileData.do', download_url='https://www.data.go.kr/daily.csv')
    monthly = d.groupby(d['연월일'].str[:7])['발전량(MWh)'].sum()
    m = pd.DataFrame({'발전소': '태안', '호기': '1호기', '날짜': monthly.index, '발전용량(MW)': 100,
        '발전량(MWh)': monthly.values, 'SOx': monthly.values*.01,
        'NOx': monthly.values*.02, '먼지(TSP)': np.nan, '비고': ''})
    mb = m.to_csv(index=False).encode('utf-8-sig')
    ms = dict(id='west', adapter='west_monthly_t', unit='t/month', sha256=digest(mb),
        encoding='utf-8-sig', expected_rows=len(m), source_page='https://www.data.go.kr/monthly',
        download_url='https://www.data.go.kr/monthly.csv')
    return body, spec, mb, ms


def inputs():
    b, s, mb, ms = sources()
    return normalize_daily(b, s), normalize_source(mb, ms), s


def protocol():
    value = json.loads((Path(__file__).parents[1]/'data/case_validation/activity_protocol.json').read_text(encoding='utf-8'))
    value.update(target_period='2021-01/2022-12', test_year=2022,
                 mass_delay_months=[3], activity_delay_days=[1])
    return value


def test_daily_source_hash_scope_duplicates_and_units_are_enforced():
    b, s, _, _ = sources()
    raw = pd.read_csv(BytesIO(b), encoding='cp949')
    with pytest.raises(ValueError, match='version'):
        normalize_daily(b, {**s, 'unit': 'kWh/day'})
    for column, value, expected in [('발전소명', '평택', 'scope'), ('호기', 20, 'Unmapped'),
                                    ('발전량(MWh)', -1, 'Negative')]:
        x = raw.copy()
        x.loc[0, column] = value
        body = x.to_csv(index=False).encode('cp949')
        with pytest.raises(ValueError, match=expected):
            normalize_daily(body, {**s, 'sha256': digest(body)})
    body = pd.concat([raw, raw.iloc[[0]]]).to_csv(index=False).encode('cp949')
    with pytest.raises(ValueError, match='Duplicate'):
        normalize_daily(body, {**s, 'sha256': digest(body), 'expected_rows': len(raw)+1})


def test_daily_zero_missing_and_impossible_capacity_remain_distinct():
    b, s, _, _ = sources()
    x = pd.read_csv(BytesIO(b), encoding='cp949')
    x.loc[0, '발전량(MWh)'] = 0
    x.loc[1, '발전량(MWh)'] = np.nan
    x.loc[2, '발전량(MWh)'] = 100000
    x.loc[3, ['발전량(MWh)', '설비용량(MW)']] = [0, 0]
    body = x.to_csv(index=False).encode('cp949')
    d = normalize_daily(body, {**s, 'sha256': digest(body)})
    assert d.activity_status.iloc[:3].tolist() == ['reported_zero', 'missing_value', 'above_daily_capacity']
    assert d.activity_status.iloc[3] == 'capacity_unconfirmed'


def test_nonfinite_daily_generation_is_rejected_before_precision_parsing():
    b, s, _, _ = sources()
    x = pd.read_csv(BytesIO(b), encoding='cp949', dtype=str)
    x.loc[0, '발전량(MWh)'] = 'inf'
    body = x.to_csv(index=False).encode('cp949')
    with pytest.raises(ValueError, match='nonfinite'):
        normalize_daily(body, {**s, 'sha256': digest(body)})


def test_reconciliation_keeps_missing_days_and_whole_missing_months():
    d, m, s = inputs()
    a = reconcile_daily(d, m, s)
    assert a.status.eq('matched_within_rounding').all()
    reduced = d[~d.month.eq('2020-02') & d.date.ne(pd.Timestamp('2020-01-01'))]
    a = reconcile_daily(reduced, m, s).set_index('month')
    assert a.loc['2020-02', 'missing_days'] == 29
    assert pd.isna(a.loc['2020-02', 'daily_sum_mwh'])
    assert a.loc['2020-01', 'missing_days'] == 1
    assert pd.isna(a.loc['2020-01', 'difference_mwh'])
    assert a.loc['2020-01', 'status'] == 'incomplete_daily_month'


def test_many_to_many_monthly_join_is_rejected():
    d, m, s = inputs()
    with pytest.raises(ValueError, match='Ambiguous'):
        reconcile_daily(d, pd.concat([m, m[m.pollutant == 'NOx'].iloc[[0]]]), s)


def test_reconciliation_reports_precision_assumption_without_hiding_strict_result():
    d, m, s = inputs()
    m.loc[(m.month == '2020-01') & m.pollutant.eq('NOx'), 'generation_mwh'] += 3
    a = reconcile_daily(d, m, s).set_index('month')
    assert a.loc['2020-01', 'status'] == 'compatible_reported_precision'
    assert a.loc['2020-01', 'reported_precision_bound_mwh'] == 16
    assert not a.loc['2020-01', 'strict_tolerance_match']
    m.loc[(m.month == '2020-01') & m.pollutant.eq('NOx'), 'generation_mwh'] += 100
    a = reconcile_daily(d, m, s).set_index('month')
    assert a.loc['2020-01', 'status'] == 'generation_disagreement'


def test_month_forecast_rejects_unavailable_inputs_and_identity_mismatch():
    d, m, _ = inputs()
    h = m[(m.pollutant == 'NOx') & (m.month <= '2021-09')]
    a = d[d.date < '2022-01-01']
    result, receipt = forecast_month(h, a, '2022-01', 3, 1)
    assert set(result) == set(MODELS)
    assert receipt['mass_training_end'] == '2021-09'
    assert receipt['activity_training_end'] == '2021-12-31'
    with pytest.raises(ValueError, match='cutoff'):
        forecast_month(m[m.pollutant == 'NOx'], a, '2022-01', 3, 1)
    with pytest.raises(ValueError, match='cutoff'):
        forecast_month(h, d, '2022-01', 3, 1)
    with pytest.raises(ValueError, match='identity'):
        forecast_month(h, a.assign(unit_id='2호기'), '2022-01', 3, 1)


def test_daily_gap_is_not_filled_with_zero_but_reported_zeros_are_used():
    d, m, _ = inputs()
    h = m[(m.pollutant == 'NOx') & (m.month <= '2021-09')]
    a = d[d.date < '2022-01-01'].copy()
    with pytest.raises(ValueError, match='thirty'):
        forecast_month(h, a.iloc[:-1], '2022-01', 3, 1)
    a.loc[a.date >= '2021-12-02', ['generation_mwh', 'activity_status']] = [0, 'reported_zero']
    forecast, _ = forecast_month(h, a, '2022-01', 3, 1)
    assert forecast[DAILY] == 0
    assert forecast[ROLLING_BASE] > 0


def test_publication_delay_and_leap_month_use_actual_calendar_days():
    d, m, _ = inputs()
    h = m[(m.pollutant == 'NOx') & (m.month <= '2020-01')]
    estimate, _ = forecast_month(h, d[d.date < '2020-02-01'], '2020-02', 0, 1)
    assert estimate[DAILY] == pytest.approx(130*.02*29)
    assert estimate[RECENT] == pytest.approx(h.emissions_t.tail(3).sum()/92*29)


def test_unavailable_mass_and_target_activity_cannot_change_earlier_forecast():
    d, m, s = inputs()
    p = protocol()
    audit = reconcile_daily(d, m, s)
    before, _ = rolling_benchmark(m, d, audit, p, s)
    changed_m, changed_d = m.copy(), d.copy()
    changed_m.loc[changed_m.month >= '2021-10', 'emissions_t'] *= 4
    changed_d.loc[changed_d.date >= '2022-01-01', 'generation_mwh'] *= 2
    after, _ = rolling_benchmark(changed_m, changed_d, audit, p, s)
    np.testing.assert_allclose(before[before.month == '2022-01'].predicted_t,
                               after[after.month == '2022-01'].predicted_t)
    assert not before.availability_verified.any()


def test_only_past_reconciliation_conflicts_can_exclude_a_forecast():
    d, m, s = inputs()
    audit = reconcile_daily(d, m, s)
    audit.loc[audit.month == '2022-07', 'status'] = 'generation_disagreement'
    result, excluded = rolling_benchmark(m, d, audit, protocol(), s)
    assert result.month.eq('2022-01').any()
    assert not result.month.eq('2022-12').any()
    assert excluded.reason.str.contains('disagreement').any()


def test_same_month_cohort_for_all_models_and_selection_ignores_test_outcomes():
    d, m, s = inputs()
    preds, _ = rolling_benchmark(m, d, reconcile_daily(d, m, s), protocol(), s)
    counts = preds.groupby(['pollutant', 'month']).model.nunique()
    assert counts.eq(3).all()
    before = rolling_decisions(rolling_accuracy(preds), protocol())
    changed = preds.copy()
    changed.loc[changed.phase == 'retrospective_test', 'observed_t'] *= 10
    after = rolling_decisions(rolling_accuracy(changed), protocol())
    assert [x['selected_on_development'] for x in before] == [x['selected_on_development'] for x in after]
    assert all(not x['auto_promote'] and not x['policy_effect_validated'] for x in before)


def test_accuracy_denominators_and_percentage_are_not_one_minus_wape():
    x = pd.DataFrame(dict(plant_id=['a','a','b'], unit_id=['1','1','2'],
        month=['2020-01','2020-02','2020-01'], observed_t=[10.,20.,1.], predicted_t=[12.,15.,10.],
        model=['m']*3))
    row = accuracy_table(x, ['model']).iloc[0]
    assert row.macro_plant_mae_t == pytest.approx(((2+5)/2+9)/2)
    assert row.wape_pct == pytest.approx(100*16/31)
    assert row.within_20pct_rate == pytest.approx(100/3)
    assert row.month_count == 3 and row.unit_count == 2
    with pytest.raises(ValueError, match='Duplicate'):
        accuracy_table(pd.concat([x, x.iloc[[0]]]), ['model'])
    with pytest.raises(ValueError, match='positive'):
        accuracy_table(x.assign(observed_t=0), ['model'])


def test_protocol_does_not_silently_ignore_unsupported_design_changes():
    for field, value in [('candidate_models', ['invented']), ('daily_activity_window_days', 7),
                         ('test_year', 2021), ('mass_delay_months', [3,3]), ('auto_promote', True)]:
        with pytest.raises(ValueError):
            validate_protocol({**protocol(), field: value})


def prepare_suite(root):
    b, s, mb, ms = sources()
    reg = {'schema_version': 1, 'datasets': [ms], 'activity_datasets': [s],
           'activity_protocol_path': 'data/case_validation/activity_protocol.json', 'cases': []}
    p = root/reg['activity_protocol_path']
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(protocol()), encoding='utf-8')
    registry = root/'registry.json'
    registry.write_text(json.dumps(reg), encoding='utf-8')
    cache = root/'clicomap/data/raw/cache'
    save_blob(cache, b)
    save_blob(cache, mb)
    return registry, cache, p


def test_activity_is_included_in_automatic_suite_with_hashes_and_no_network(tmp_path):
    registry, cache, _ = prepare_suite(tmp_path)
    out, summary = run_suite(tmp_path, registry, tmp_path/'tmp/reports', cache, offline=True)
    assert summary['status'] == 'complete'
    assert summary['activity_evaluation']['daily_rows'] == 1461
    assert summary['activity_evaluation']['paired_month_scenarios'] > 0
    manifest = json.loads((out/'manifest.json').read_text())
    assert manifest['activity_protocol_sha256']
    for file in ['rolling_scores.csv', 'activity_reconciliation.csv', 'activity_protocol_snapshot.json']:
        assert digest((out/file).read_bytes()) == manifest['artifacts'][file]
    assert not summary['policy_effect_validated']
    html = (out/'report.html').read_text(encoding='utf-8')
    assert 'WAPE(%)' in html and '새 독립 검증' in html and '±20% 이내' in html
    assert '실제 공개 시점' in html


def test_protocol_changed_during_run_cannot_publish_success(tmp_path, monkeypatch):
    from clicomap.research_validation import suite
    registry, cache, p = prepare_suite(tmp_path)
    original = suite.rolling_benchmark
    def changed(*args):
        p.write_text(p.read_text()+' ', encoding='utf-8')
        return original(*args)
    monkeypatch.setattr(suite, 'rolling_benchmark', changed)
    with pytest.raises(RuntimeError, match='protocol changed'):
        run_suite(tmp_path, registry, tmp_path/'tmp/reports', cache, offline=True)
    assert not (tmp_path/'tmp/reports/latest_success.json').exists()
