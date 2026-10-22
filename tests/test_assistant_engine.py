from copy import deepcopy
import math
import pandas as pd
import pytest

from assistant_support import spec, inputs
from clicomap.assistant.engine import evaluate_request, build_request
from clicomap.planning.documents import make_document, parse_document, dumps


def test_daily_mass_public_cost_and_no_implicit_health():
    request, material = spec(), inputs()
    before = deepcopy(request)
    frame = material.capss.copy(deep=True)
    result = evaluate_request(request, material)
    metrics = {m['key']: m for m in result['metrics']}
    assert metrics['emission_reduction']['value'] == pytest.approx(.8)
    assert metrics['public_cost']['value'] == pytest.approx(1.4)
    assert metrics['road_inventory']['status'] == 'data'
    assert metrics['emission_reduction']['status'] == 'conditional'
    assert metrics['avoided_cases']['value'] is None
    assert metrics['avoided_cases']['status'] == 'missing'
    assert request == before
    pd.testing.assert_frame_equal(material.capss, frame)
    saved = make_document(result['calculation']['input'], result['calculation'])
    assert dumps(parse_document(dumps(saved), material.codes, [])[0]['calculation']) == dumps(result['calculation'])


def test_target_share_not_applied_twice_and_period_change():
    request = spec() | {'target_share': 50.}
    result = evaluate_request(request, inputs())
    metric = next(m for m in result['metrics'] if m['key'] == 'emission_reduction')
    assert metric['value'] == pytest.approx(.4)
    longer = evaluate_request(request | {'days': 4}, inputs())
    assert next(m for m in longer['metrics'] if m['key'] == 'emission_reduction')['value'] == pytest.approx(.8)


def test_missing_cost_and_explicit_zero_differ():
    missing = evaluate_request(spec() | {'cost_daily': None}, inputs())
    assert next(m for m in missing['metrics'] if m['key'] == 'public_cost')['value'] is None
    zero = evaluate_request(spec() | {'cost_daily': 0., 'cost_fixed': 0., 'cost_source': '기존 인력 활용 추가 지출 제외 가정'}, inputs())
    assert next(m for m in zero['metrics'] if m['key'] == 'public_cost')['value'] == 0.


def test_health_exponential_lag_and_conditional_scope():
    result = evaluate_request(spec() | {'health_mode': 'illustrative'}, inputs())
    acute = result['calculation']['acute_health_result']
    profile = acute['profile']
    daily_reduction = .4 * 365 / 1000
    baseline = 100000 / 100000 * 644.3 / 365
    beta = math.log(1.0033) / 10
    expected = sum(baseline * -math.expm1(-beta * c) for c in [daily_reduction/2, daily_reduction, daily_reduction/2])
    assert acute['plans'][0]['avoided_cases']['central'] == pytest.approx(expected)
    assert acute['followup_end'] == '2026-11-04'
    assert next(m for m in result['metrics'] if m['key'] == 'avoided_cases')['status'] == 'conditional'
    absent = evaluate_request(spec() | {'health_mode': 'illustrative', 'population': None, 'population_source': ''}, inputs())
    assert 'acute_health_result' not in absent['calculation']


def test_leap_year_daily_inventory_mass():
    result = evaluate_request(spec() | {'start': '2024-02-28'}, inputs())
    assert next(m for m in result['metrics'] if m['key'] == 'emission_reduction')['value'] == pytest.approx(365/366*.8)


@pytest.mark.parametrize('patch', [{'days': 31}, {'days': True}, {'compliance': float('nan')},
    {'start': None}, {'start': '2026-02-30'}, {'region': '99999'}, {'target_group': ''},
    {'target_share': -1}, {'source_note': ''}, {'cost_source': ''}, {'assumptions_confirmed': False},
    {'daily_start_hour': 23, 'daily_end_hour': 6}, {'start': '2030-01-01'}])
def test_invalid_conditions_do_not_calculate(patch):
    with pytest.raises(ValueError):
        evaluate_request(spec() | patch, inputs())
