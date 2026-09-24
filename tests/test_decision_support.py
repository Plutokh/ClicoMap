"""Decision evidence is dated, coverage-aware, and independent of causal claims."""
from copy import deepcopy

import numpy as np
import pandas as pd
import pytest

from clicomap.data_access.decision_context import observed_patterns, weather_associations
from clicomap.planning.drafts import new_draft
from clicomap.planning.economics import empty_economics, compare_costs, validate_support
from clicomap.planning.documents import make_document, dumps, parse_document, fingerprint, is_stale
from clicomap.planning.state import copy_alternative


def cost_draft(kind='long_term'):
    draft = new_draft('emissions', '11110', 2023, kind)
    draft.update(year=2024, end_year=2026, start='2024-01-01', end='2024-01-07', b_enabled=True)
    config = empty_economics()
    config.update(enabled=True, discount_pct=10.)
    config['plans']['A'] = dict(investment=100., operating=20., savings=50., disruption=5.)
    config['plans']['B'] = dict(investment=10., operating=40., savings=5., disruption=3.)
    draft['decision_support'] = dict(version=1, economics=config)
    return draft


def test_long_term_incremental_costs_use_start_investment_and_year_end_discount():
    draft = cost_draft()
    untouched = deepcopy(draft)
    a, b = compare_costs(draft)
    assert a['net_cost'] == 25.  # 100 + 3*(20+5-50)
    assert a['total_savings'] == 150. and a['total_cost'] == 175.
    assert a['present_cost'] == pytest.approx(100 - 25 / 1.1 - 25 / 1.1**2 - 25 / 1.1**3)
    assert b['net_cost'] == 124.
    assert [r['period'] for r in a['cashflows']] == ['초기', '2024', '2025', '2026']
    assert draft == untouched


def test_short_term_inputs_are_window_totals_no_daily_multiplier_or_discount():
    draft = cost_draft('short_term')
    a, _ = compare_costs(draft)
    assert a['net_cost'] == a['present_cost'] == 75.
    draft['end'] = '2024-01-28'
    assert compare_costs(draft)[0]['net_cost'] == 75.
    draft['b_enabled'] = False
    assert len(compare_costs(draft)) == 1


def test_missing_cost_is_not_zero_and_negative_net_cost_means_saving():
    draft = cost_draft()
    draft['decision_support']['economics']['plans']['A']['investment'] = None
    missing, _ = compare_costs(draft)
    assert not missing['complete'] and missing['missing'] == ['investment']
    draft['decision_support']['economics']['plans']['A']['investment'] = 0.
    assert compare_costs(draft)[0]['net_cost'] == -75.
    draft['decision_support']['economics']['enabled'] = False
    assert compare_costs(draft) == []


@pytest.mark.parametrize('bad', [-1, float('nan'), float('inf'), True, '100'])
def test_invalid_money_cannot_enter_snapshot(bad):
    support = cost_draft()['decision_support']
    support['economics']['plans']['A']['investment'] = bad
    with pytest.raises(ValueError):
        validate_support(support)


def test_optional_metadata_roundtrip_and_staleness_keep_old_shape():
    draft = cost_draft()
    draft['decision_support']['baseline'] = {'pm25': 45., 'date': '2024-01-01', 'source': '관측 지점 · 일평균', 'region': '11110'}
    document = make_document(draft)
    parsed, _ = parse_document(dumps(document), ['11110'], [])
    assert parsed == document
    calculation = dict(input_hash=fingerprint(draft), versions={})
    draft['decision_support']['economics']['plans']['B']['operating'] += 1
    assert is_stale(calculation, draft, {})
    copied = copy_alternative(draft, 'A', 'B')
    assert copied['decision_support'] == draft['decision_support']
    old = new_draft('emissions', '11110', 2023, 'long_term')
    old_doc, _ = parse_document(dumps(make_document(old)), ['11110'], [])
    assert 'decision_support' not in old_doc['draft']


def observed(years=3):
    days = pd.date_range('2020-01-01', f'{2019+years}-12-31')
    return pd.DataFrame({'date': days, 'sgg_code': '11110', 'pm25': np.where(days.month == 3, 40., 10.)})


def test_cycles_require_three_covered_years_per_month_and_never_fill_missing():
    daily = observed()
    pattern = observed_patterns(daily, '11110')
    assert pattern['peak_month'] == 3
    assert pattern['annual'].coverage.eq(1).all()
    assert pattern['annual'].expected_days.tolist() == [366, 365, 365]
    assert observed_patterns(observed(2), '11110')['peak_month'] is None
    gaps = daily[~((daily.date.dt.year == 2022) & (daily.date.dt.month == 3))]
    partial = observed_patterns(gaps, '11110')
    assert partial['peak_month'] is None
    assert np.isnan(partial['seasonal'].loc[partial['seasonal'].month.eq(3), 'pm25'].iloc[0])
    assert partial['annual'].iloc[-1].valid_days == 334


def test_observed_missing_negative_infinite_duplicates_and_no_region():
    daily = observed()
    daily.loc[:2, 'pm25'] = [np.nan, -1, np.inf]
    assert observed_patterns(daily, '11110')['annual'].iloc[0].valid_days == 363
    assert observed_patterns(daily, '99999')['daily'].empty
    with pytest.raises(ValueError, match='중복'):
        observed_patterns(pd.concat([daily, daily.iloc[:1]]), '11110')


def test_weather_association_uses_paired_days_and_missing_is_not_zero():
    daily = observed().iloc[:50].copy()
    daily['pm25'] = range(50)
    weather = daily.drop(columns='pm25').assign(wind_speed_mean_ms=list(reversed(range(50))), pblh_m=10.)
    result = weather_associations(daily, weather, '11110')
    assert result.iloc[0]['순위상관'] == pytest.approx(-1.)
    assert pd.isna(result.iloc[1]['순위상관'])  # constant feature cannot be explained
    assert weather_associations(daily.iloc[:10], weather, '11110')['순위상관'].isna().all()


def test_report_costs_are_saved_inputs_and_escape_notes():
    from clicomap.reporting.decision_support import support_html
    draft = cost_draft()
    draft['decision_support']['economics']['note'] = '<script>unsafe</script>'
    html = support_html(draft)
    assert '25.00' in html and '124.00' in html and '&lt;script&gt;' in html
    assert '<script>' not in html
    assert support_html(new_draft('emissions', '11110')) == ''
