"""Independent arithmetic and saved-input integrity for acute reference values."""
from copy import deepcopy
import math
import pytest
from clicomap.planning.acute_health import default_profile, evaluate, validate_profile, from_calculation, validate_saved
from clicomap.planning.documents import fingerprint


def test_one_day_uses_two_half_exposures_and_year_boundary():
    p = default_profile()
    r = evaluate(['2023-12-31'], {'A': [2.]}, p)
    row = r['plans'][0]
    fraction = 1 - 1.0033 ** (-1 / 10)
    expected = 644.3 * fraction * (1/365 + 1/366)
    assert row['avoided_cases']['central'] == pytest.approx(expected)
    assert row['benefit_million_krw']['central'] == pytest.approx(expected * p['vsl_million_krw'])
    assert r['followup_end'] == '2024-01-01'
    assert [d['lagged_reduction'] for d in row['daily']] == [1., 1.]
    assert row['daily'][-1]['followup']


def test_zero_population_missing_and_negative_changes():
    p = default_profile()
    assert evaluate(['2026-10-08'], {'A': [0.]}, p)['plans'][0]['avoided_cases']['central'] == 0
    p['population'] = 0.
    assert evaluate(['2026-10-08'], {'A': [3.]}, p)['plans'][0]['avoided_cases']['central'] == 0
    assert evaluate(['2026-10-08'], {'A': [None]}, p)['plans'][0]['status'] == 'missing'
    assert evaluate(['2026-10-08'], {'A': [-3.]}, default_profile())['plans'][0]['avoided_cases']['central'] < 0


def test_population_and_seven_day_arithmetic_not_annual_risk():
    p = default_profile(200000)
    r = evaluate([f'2026-10-{d:02}' for d in range(1, 8)], {'A': [2.] * 7, 'B': [1.] * 7}, p)
    a, b = r['plans']
    expected = 2 * 644.3 / 365 * (2 * (1 - 1.0033 ** (-1/10)) + 6 * (1 - 1.0033 ** (-2/10)))
    assert a['avoided_cases']['central'] == pytest.approx(expected)
    assert a['avoided_cases']['low'] < a['avoided_cases']['central'] < a['avoided_cases']['high']
    assert a['avoided_cases']['central'] > b['avoided_cases']['central']


@pytest.mark.parametrize('key,value', [('population', True), ('rr_high', float('nan')), ('pm25_per_1000_tpy', -1), ('rr_low', 1.01), ('note', '')])
def test_invalid_profile_rejected(key, value):
    p = default_profile()
    p[key] = value
    with pytest.raises(ValueError):
        validate_profile(p)


@pytest.mark.parametrize('dates,changes', [([], []), (['2026-10-01', '2026-10-03'], [1., 1.]),
    (['2026-10-01'], []), (['2026-10-01'], [math.inf]), (['2026-10-01'], [True])])
def test_invalid_series_rejected(dates, changes):
    with pytest.raises(ValueError):
        evaluate(dates, {'A': changes}, default_profile())


def test_saved_result_recomputed_from_daily_ledger_even_if_hash_rewritten():
    c = {'input': dict(acute_health=default_profile(), region='11110', start='2026-10-08', end='2026-10-08', b_enabled=False),
         'series': [dict(plan='A', region='11110', period='2026-10-08', delta_emission_tonnes=-1000./365)]}
    c['acute_health_result'] = from_calculation(c)
    c['acute_health_hash'] = fingerprint(c['acute_health_result'])
    validate_saved(c)
    mutated = deepcopy(c)
    mutated['acute_health_result']['plans'][0]['benefit_million_krw']['central'] *= 2
    mutated['acute_health_hash'] = fingerprint(mutated['acute_health_result'])
    with pytest.raises(ValueError, match='일별 배출'):
        validate_saved(mutated)
    c['series'][0]['delta_emission_tonnes'] = None
    assert from_calculation(c)['plans'][0]['status'] == 'missing'
