"""No network/raw-data dependencies: leakage, scope, versioning and failure gates."""
import json

import numpy as np
import pandas as pd
import pytest

from clicomap.research_validation.benchmark import (
    ACTIVITY, BASE, REPLAY, activity_diagnostics, benchmark, forecast, score, select_candidates, summarize_scores)
from clicomap.research_validation.engine import replay_engine
from clicomap.research_validation.evidence import load_cases, screen_cases
from clicomap.research_validation.normalize import normalize_source
from clicomap.research_validation.report import render_report
from clicomap.research_validation.sources import digest, public_url, resolve_source, save_blob
from clicomap.research_validation.suite import run_suite


def western_body(start='2018-01', end='2022-12'):
    rows = []
    for date in pd.period_range(start, end, freq='M'):
        # A seasonal activity pattern, with no outcome-dependent choice.
        generation = date.days_in_month * (100 + date.month * 3)
        rows.append({'발전소': '태안', '호기': '1호기', '날짜': str(date), '발전용량(MW)': 500,
                     '발전량(MWh)': generation, 'SOx': generation * .001, 'NOx': generation * .002,
                     '먼지(TSP)': '', '비고': ''})
    return pd.DataFrame(rows).to_csv(index=False).encode('utf-8-sig')


def spec(body):
    try:
        decoded = body.decode('utf-8-sig')
    except UnicodeDecodeError:
        decoded = body.decode('cp949')
    return dict(id='west', adapter='west_monthly_t', sha256=digest(body), encoding='utf-8-sig',
        expected_rows=len(pd.read_csv(__import__('io').StringIO(decoded))), unit='t/month',
        source_page='https://www.data.go.kr/data/15099592/fileData.do',
        download_url='https://www.data.go.kr/example.csv')


def panel():
    body = western_body()
    return normalize_source(body, spec(body))


def test_forecast_rejects_future_inputs_and_does_not_use_test_generation():
    x = panel()
    history = x[(x.pollutant == 'NOx') & (x.month < '2022-01')]
    expected = forecast(history, 2022)
    with pytest.raises(ValueError, match='precede'):
        forecast(x[x.pollutant == 'NOx'], 2022)
    predictions, _, _ = benchmark(x)
    changed = x.copy()
    changed.loc[changed.month >= '2022-01', 'generation_mwh'] *= 2
    altered, _, _ = benchmark(changed)
    future = predictions[predictions.phase == 'final_holdout']
    after = altered[altered.phase == 'final_holdout']
    np.testing.assert_allclose(future[future.model != REPLAY].predicted_t,
                               after[after.model != REPLAY].predicted_t)
    np.testing.assert_allclose(future[future.model == REPLAY].predicted_t * 2,
                               after[after.model == REPLAY].predicted_t)
    np.testing.assert_allclose(forecast(history, 2022)[ACTIVITY], expected[ACTIVITY])


def test_holdout_outcomes_cannot_change_development_selected_model():
    x = panel()
    _, metrics, _ = benchmark(x)
    original = select_candidates(summarize_scores(metrics))
    x.loc[x.month >= '2022-01', 'emissions_t'] *= 30
    _, modified, _ = benchmark(x)
    changed = select_candidates(summarize_scores(modified))
    assert [d['selected_on_development'] for d in original] == [d['selected_on_development'] for d in changed]
    assert all(d['auto_promote'] is False and d['policy_effect_validated'] is False for d in changed)
    assert all('ex_post' not in d['cohort'] for d in changed)


def test_ex_post_activity_has_its_own_paired_baseline():
    x = panel()
    # Remove observed activity only for NOx, forcing distinct cohort coverage.
    x.loc[(x.pollutant == 'NOx') & (x.month == '2022-03'), 'activity_status'] = 'missing'
    _, metrics, _ = benchmark(x)
    diagnostics = activity_diagnostics(summarize_scores(metrics))
    assert [d['pollutant'] for d in diagnostics] == ['SOx']
    final = metrics[(metrics.cohort == 'ex_post_generation') & (metrics.phase == 'final_holdout')]
    assert set(final.model) == {BASE, REPLAY}
    assert set(final.pollutant) == {'SOx'}


def test_holdout_is_provider_wide_not_each_units_last_available_year():
    x = panel()
    shorter = x[x.month < '2021-01'].copy()
    shorter['unit_id'] = '2호기'
    _, metrics, exclusions = benchmark(pd.concat([x, shorter]))
    assert set(metrics[metrics.phase == 'final_holdout'].year) == {2022}
    assert set(metrics[metrics.unit_id == '2호기'].phase) == {'development'}
    assert not exclusions[(exclusions.unit_id == '2호기') & (exclusions.year == 2022)].empty


def test_missing_zero_dust_duplicates_and_calendar_capacity_are_not_silently_fixed():
    raw = pd.read_csv(__import__('io').BytesIO(western_body()))
    raw.loc[0, 'SOx'] = np.nan
    raw.loc[1, 'SOx'] = 0
    raw.loc[2, '발전량(MWh)'] = 1e12
    body = raw.to_csv(index=False).encode('utf-8-sig')
    x = normalize_source(body, spec(body))
    sox = x[x.pollutant == 'SOx'].sort_values('month')
    assert pd.isna(sox.iloc[0].emissions_t)
    assert sox.iloc[1].mass_status == 'zero_cause_unconfirmed'
    assert not sox.iloc[1].benchmark_eligible
    assert sox.iloc[2].activity_status == 'above_calendar_capacity'
    assert sox.iloc[2].generation_mwh == 1e12
    assert not x[x.pollutant == 'total_dust'].benchmark_eligible.any()
    body2 = pd.concat([raw, raw.iloc[[0]]]).to_csv(index=False).encode('utf-8-sig')
    with pytest.raises(ValueError, match='duplicate'):
        normalize_source(body2, spec(body2))


def test_kg_conversion_respects_existing_measurement_scope_audit():
    raw = pd.DataFrame([
        ['한국남부발전㈜하동빛드림본부', '1', '2020-01', 1000, 2000, 10],
        ['한국남부발전㈜신인천빛드림본부', '1', '2020-01', 0, 3000, 0],
        ['한국남부발전㈜남제주빛드림본부(복합)', '1', '2020-01', 200, 4000, 2],
    ], columns=['사업장명', '호기', '년월', '황산화물 배출량', '질소산화물 배출량', '총먼지 배출량'])
    body = raw.to_csv(index=False).encode('cp949')
    s = {**spec(body), 'adapter': 'kospo_monthly_kg', 'encoding': 'cp949', 'id': 'kospo', 'unit': 'kg/month'}
    x = normalize_source(body, s)
    assert x[(x.plant_id == 'hadong') & (x.pollutant == 'NOx')].emissions_t.iloc[0] == 2
    assert not x[(x.plant_id == 'sinincheon') & (x.pollutant == 'SOx')].benchmark_eligible.any()
    assert not x[(x.plant_id == 'namjeju_cc') & (x.pollutant == 'SOx')].benchmark_eligible.any()


def test_leap_year_uniform_baseline_conserves_prior_annual_mass():
    x = panel()
    history = x[(x.pollutant == 'NOx') & (x.month < '2020-01')]
    prediction = forecast(history, 2020)[BASE]
    total = history[history.month.str.startswith('2019')].emissions_t.sum()
    assert prediction.sum() == pytest.approx(total)
    assert prediction[1] == pytest.approx(total * 29 / 366)


def test_missing_prior_month_excludes_fold_and_records_reason():
    x = panel()
    x = x[~x.month.eq('2021-05')]
    _, metrics, exclusions = benchmark(x)
    assert not metrics.phase.eq('final_holdout').any()
    assert exclusions.year.eq(2022).any()


def test_current_shutdown_engine_is_checked_but_not_counted_as_causal_validation():
    x = panel()
    _, metrics, _ = benchmark(x)
    replay = replay_engine(x, metrics)
    assert replay.engine_contract_passed.all()
    assert not replay.policy_effect_validated.any()
    assert replay.scenario_tpy.eq(0).all()
    row = replay.iloc[0]
    days = 366 if row.year == 2020 else 365
    assert row.thirty_day_conditional_avoided_t == pytest.approx(row.annual_source_t * 30 / days)


def test_version_change_is_quarantined_and_existing_input_is_preserved(tmp_path):
    body = western_body()
    s = spec(body)
    cache = tmp_path / 'cache'
    save_blob(cache, body)
    other = b'changed remote bytes'
    restored, receipt = resolve_source(s, tmp_path, cache, refresh=True, fetcher=lambda url: other)
    assert restored == body
    assert receipt['remote_status'] == 'changed_needs_review'
    assert (cache / (digest(other) + '.blob')).read_bytes() == other
    assert (cache / (digest(body) + '.blob')).read_bytes() == body
    (cache / (digest(body) + '.blob')).write_bytes(b'corruption')
    restored, receipt = resolve_source(s, tmp_path, cache, offline=True)
    assert restored is None and receipt['status'] == 'local_hash_mismatch'


def test_offline_does_not_fetch_and_credentials_are_rejected(tmp_path):
    def never(url):
        pytest.fail('Offline must not fetch')
    result, _ = resolve_source(spec(western_body()), tmp_path, tmp_path/'cache', offline=True, fetcher=never)
    assert result is None
    for url in ['http://example.com/a', 'https://example.com/a?serviceKey=SECRET', 'https://u:p@example.com/a']:
        with pytest.raises(ValueError):
            public_url(url)


def test_unknown_adapter_and_wrong_unit_cannot_enter_mass_benchmark():
    body = western_body()
    with pytest.raises(ValueError, match='Unsupported adapter'):
        normalize_source(body, {**spec(body), 'adapter': 'concentration_ppm'})
    with pytest.raises(ValueError, match='mass unit'):
        normalize_source(body, {**spec(body), 'unit': 'ppm'})
    with pytest.raises(ValueError, match='Unreviewed'):
        normalize_source(body + b'\n', spec(body))
    with pytest.raises(ValueError, match='period differs'):
        normalize_source(body, {**spec(body), 'actual_period': '2018-01/2025-12'})


def test_policy_screen_never_fills_post_retirement_blanks():
    x = panel()
    case = dict(case_id='retirement', name='<script>test</script>', policy_family='plant_retirement',
        dependency_group='one', period='2023-01', start='2023-01-01', end='2023-01-31',
        source_link=dict(dataset_id='west', plant_id='taean', unit_id='1호기', pollutant='NOx'), sources=[])
    result = screen_cases([case], x).iloc[0]
    assert 'missing_or_unresolved_intervention_observations' in result.gaps
    assert not result.policy_effect_validated


def test_source_error_still_produces_partial_report_and_no_success_pointer(tmp_path):
    registry = {'schema_version': 1, 'datasets': [spec(western_body())], 'cases': []}
    path = tmp_path/'registry.json'
    path.write_text(json.dumps(registry), encoding='utf-8')
    output, summary = run_suite(tmp_path, path, tmp_path/'tmp/reports', tmp_path/'clicomap/data/raw/cache', offline=True)
    assert summary['status'] == 'partial'
    assert (output/'report.html').exists()
    assert not (tmp_path/'tmp/reports/latest_success.json').exists()


def test_successful_repeat_has_identical_metrics_and_manifest_hashes(tmp_path):
    body = western_body()
    registry = {'schema_version': 1, 'datasets': [spec(body)], 'cases': []}
    path = tmp_path/'registry.json'
    path.write_text(json.dumps(registry), encoding='utf-8')
    cache = tmp_path/'clicomap/data/raw/cache'
    save_blob(cache, body)
    first, a = run_suite(tmp_path, path, tmp_path/'tmp/reports', cache, offline=True)
    second, b = run_suite(tmp_path, path, tmp_path/'tmp/reports', cache, offline=True)
    assert a['status'] == b['status'] == 'complete'
    for name in ['predictions.csv', 'fold_metrics.csv', 'engine_replay.csv', 'scores.csv']:
        assert (first/name).read_bytes() == (second/name).read_bytes()
    manifest = json.loads((second/'manifest.json').read_text())
    assert all(digest((second/name).read_bytes()) == value for name, value in manifest['artifacts'].items())


def test_invalid_output_cannot_overwrite_data_or_harness(tmp_path):
    with pytest.raises(ValueError, match='Reports'):
        run_suite(tmp_path, tmp_path/'missing.json', tmp_path/'data', tmp_path/'clicomap/data/raw/cache')


def test_mae_handles_zero_without_mape_and_rejects_unaligned_observations():
    assert score([0, 1], [1, 1])['mae_t'] == .5
    with pytest.raises(ValueError):
        score([1], [1, 2])


def test_single_plant_improvement_is_not_presented_as_broad_validation():
    rows = pd.DataFrame([
        dict(dataset_id='x', cohort='emissions_only', pollutant='NOx', phase=phase,
             model=model, macro_plant_mae_t=error, plant_count=1)
        for phase in ['development', 'final_holdout'] for model, error in [(BASE, 2), ('recent_three_months', 1)]])
    decision = select_candidates(rows)[0]
    assert decision['status'] == 'improvement_limited_to_one_plant'
    assert not decision['auto_promote']


def test_optional_catalog_changes_and_duplicates_do_not_silently_pass(tmp_path):
    path = tmp_path/'catalog.json'
    body = b'{"sources": [], "cases": [], "effects": []}'
    path.write_bytes(body)
    registry = {'cases': [], 'legacy_catalogs': [{'path': 'catalog.json', 'sha256': digest(body)}]}
    _, receipts = load_cases(registry, tmp_path)
    assert receipts[0]['status'] == 'verified'
    path.write_bytes(body + b' ')
    _, receipts = load_cases(registry, tmp_path)
    assert receipts[0]['status'] == 'catalog_changed_needs_review'
    with pytest.raises(ValueError, match='Duplicate policy case'):
        load_cases({'cases': [{'case_id': 'same'}, {'case_id': 'same'}]}, tmp_path)


def test_report_escapes_source_text_and_marks_scope():
    summary = {'counts': dict.fromkeys(['policy_cases', 'dependency_groups', 'datasets', 'plants', 'reported_units',
        'measurement_cells', 'benchmark_folds', 'holdout_folds', 'development_folds', 'engine_replays'], 0),
        'run_id': '<script>bad()</script>', 'status': 'partial', 'failures': [], 'decisions': [],
        'holdout_years': {}, 'source_receipts': [], 'screened_sources': []}
    tables = {name: pd.DataFrame() for name in ['case_eligibility', 'scores', 'coverage']}
    _, html = render_report(summary, tables)
    assert '<script>' not in html
    assert '&lt;script&gt;' in html
    assert '정책 계수 자동 승인 0건' in html


def test_code_changed_during_run_cannot_publish_success(tmp_path, monkeypatch):
    from clicomap.research_validation import suite
    body = western_body()
    path = tmp_path/'registry.json'
    path.write_text(json.dumps({'schema_version': 1, 'datasets': [spec(body)], 'cases': []}), encoding='utf-8')
    source = tmp_path/'clicomap/research_validation/source.py'
    source.parent.mkdir(parents=True)
    source.write_text('# before', encoding='utf-8')
    cache = tmp_path/'clicomap/data/raw/cache'
    save_blob(cache, body)
    original = suite.benchmark
    def changed(panel):
        source.write_text('# after', encoding='utf-8')
        return original(panel)
    monkeypatch.setattr(suite, 'benchmark', changed)
    with pytest.raises(RuntimeError, match='changed during'):
        run_suite(tmp_path, path, tmp_path/'tmp/reports', cache, offline=True)
    attempt = json.loads((tmp_path/'tmp/reports/latest_attempt.json').read_text())
    assert attempt['status'] == 'failed'
    assert not (tmp_path/'tmp/reports/latest_success.json').exists()
