"""Independent energy/price-boundary checks, not a claim of field validation."""
from copy import deepcopy
import csv
import io
import json
import math

import pytest

from clicomap.data_access.shore_power import load_shore_power
from clicomap.planning.documents import fingerprint
from clicomap.planning.shore_power import assess, validate
from clicomap.reporting.shore_power import summary, comparison_rows, html_report, csv_report


@pytest.fixture
def evidence():
    return load_shore_power()


def request(**changes):
    r = dict(question='나라호 2023년 육상전력 비교', profile_use='published_case',
        site_note='나라호 한 선박의 공개 연간 기록 검토', year=2023,
        electricity_kwh=None, period_hours=None, fuel_method='none',
        generator_efficiency=None, fuel_density_kg_l=None, price_basis='none',
        fuel_price_krw_l=None, price_year=None, price_note='', shore_cost_krw=None,
        shore_price_year=None, shore_cost_note='', rated_shaft_kw=None,
        load_segments=[], grid_nox_kg_kwh=None, grid_note='', confirmed=True, proxy_confirmed=False)
    r.update(changes)
    return r


def conditional(**changes):
    r = request(fuel_method='low_load_test', generator_efficiency=.9,
                fuel_density_kg_l=.8504, proxy_confirmed=True)
    r.update(changes)
    return r


def test_published_records_are_not_counterfactuals(evidence):
    for year, kwh, bill in [(2019, 370128, 48116000), (2023, 462204, 68406000)]:
        doc = assess(evidence, request(year=year))
        assert doc['electricity_kwh'] == kwh
        assert doc['results']['shore_cost_krw'] == bill
        assert doc['results']['fuel_l'] is None
        assert doc['results']['onsite_nox_kg'] is None
        assert doc['results']['energy_cost_difference_krw'] is None
        assert doc['causal_effect_verified'] is False
        assert validate(doc) == doc
    assert assess(evidence, request(year=2020))['period_hours'] == 8784


def test_low_load_uses_electric_point_once_and_missing_endpoints(evidence):
    doc = assess(evidence, conditional(price_basis='published_mgo_average'))
    x = doc['results']
    litres = 462204 / 130 * 80
    assert x['fuel_l'] == pytest.approx(litres)
    assert x['hours'] == pytest.approx(462204/130)
    assert x['fuel_cost_krw'] == pytest.approx(litres*1558)
    assert x['energy_cost_difference_krw'] == pytest.approx(litres*1558-68406000)
    assert x['onsite_nox_kg'] == pytest.approx(462204/.9*8.14/1000)
    for key in ('net_nox_kg', 'pm25_kg', 'health_benefit_krw', 'capex_krw', 'full_opex_krw', 'npv_krw', 'cost_per_kg_krw'):
        assert x[key] is None
    missing_price = assess(evidence, conditional())['results']
    assert missing_price['fuel_l'] > 0 and missing_price['fuel_cost_krw'] is None


def test_rated_sfoc_is_separate_and_negative_zero_are_preserved(evidence):
    x = assess(evidence, conditional(fuel_method='rated_sfoc', price_basis='user',
        fuel_price_krw_l=0., price_year=2023, price_note='설명용 무상 연료 가정',
        grid_nox_kg_kwh=.02, grid_note='2023 소비단 설명용 가정'))['results']
    assert x['fuel_l'] == pytest.approx(462204/.9*.186/.8504)
    assert x['hours'] is None
    assert x['fuel_cost_krw'] == 0
    assert x['energy_cost_difference_krw'] == -68406000
    assert x['net_nox_kg'] < 0
    zero = assess(evidence, conditional(grid_nox_kg_kwh=0., grid_note='소비단 0 계수 가정'))['results']
    assert zero['grid_nox_kg'] == 0 and zero['net_nox_kg'] == zero['onsite_nox_kg']


def test_other_site_does_not_borrow_annual_bill_or_period(evidence):
    r = conditional(profile_use='other_site_proxy', site_note='인천의 별도 선박2일 가정',
        electricity_kwh=260., period_hours=48.)
    doc = assess(evidence, r)
    assert doc['results']['fuel_l'] == 160
    assert doc['results']['shore_cost_krw'] is None
    assert doc['results']['energy_cost_difference_krw'] is None
    assert doc['reference_record']['shore_kwh'] == 462204
    r.update(price_basis='published_mgo_average', shore_cost_krw=10000.,
        shore_price_year=2024, shore_cost_note='다른 현장의2024전기비 가정')
    doc = assess(evidence, r)
    assert doc['results']['fuel_cost_krw'] > 0
    assert doc['results']['energy_cost_difference_krw'] is None
    assert any('가격연도' in x for x in doc['missing_inputs'])
    r['shore_price_year'] = 2023
    assert assess(evidence, r)['results']['energy_cost_difference_krw'] == 160*1558-10000


def test_curve_same_service_and_independent_fuel_check(evidence):
    r = conditional(profile_use='other_site_proxy', site_note='설명용800kW축 기기 48시간',
        electricity_kwh=1000., period_hours=48., fuel_method='part_load_curve',
        rated_shaft_kw=800., load_segments=[dict(load_fraction=.25, energy_share=.4),
                                         dict(load_fraction=.625, energy_share=.6)])
    doc = assess(evidence, r)
    sfoc_mid = (204.4 + 190.5) / 2
    reopened = json.loads(json.dumps(doc, sort_keys=True))
    assert html_report(reopened) == html_report(doc)
    assert csv_report(reopened) == csv_report(doc)
    expected = 1000/.9*(.4*236.4+.6*sfoc_mid)/1000
    assert doc['results']['fuel_kg'] == pytest.approx(expected)
    assert sum(x['electric_kwh'] for x in doc['segments']) == pytest.approx(1000)
    assert doc['results']['hours'] == pytest.approx(400/(800*.25*.9)+600/(800*.625*.9))
    # Fuel rate at 25% vs50% is not simply half: the measured table's SFOC differs.
    assert 800*.25*236.4 != .5*800*.5*204.4
    a = assess(evidence, r)
    r['load_segments'] = [dict(load_fraction=1., energy_share=1.)]
    b = assess(evidence, r)
    assert a['results']['fuel_l'] > b['results']['fuel_l']
    assert a['results']['onsite_nox_kg'] == b['results']['onsite_nox_kg']


@pytest.mark.parametrize('changes', [
    {'confirmed': False}, {'year': True}, {'year': 2024}, {'profile_use': None},
    {'electricity_kwh': 10.}, {'site_note': ''}, {'fuel_method': 'magic'},
])
def test_invalid_record_inputs(evidence, changes):
    with pytest.raises(ValueError):
        assess(evidence, request(**changes))


@pytest.mark.parametrize('value', [None, True, 0, -1, math.inf, math.nan, 10**400])
def test_invalid_efficiency(evidence, value):
    with pytest.raises(ValueError):
        assess(evidence, conditional(generator_efficiency=value))


@pytest.mark.parametrize('changes', [
    {'proxy_confirmed': False}, {'price_basis': 'user', 'fuel_price_krw_l': 1., 'price_year': 2023},
    {'grid_nox_kg_kwh': .01}, {'rated_shaft_kw': 800.},
    {'profile_use': 'other_site_proxy', 'electricity_kwh': 1300., 'period_hours': 1.},
])
def test_missing_or_inconsistent_scenario_inputs(evidence, changes):
    with pytest.raises(ValueError):
        assess(evidence, conditional(**changes))


@pytest.mark.parametrize('load,share,power,hours', [(.24, 1., 800., 48.), (1.1, 1., 800., 48.),
    (.5, .9, 800., 48.), (.5, 0., 800., 48.), (.5, 1., 800., .01), (.25, 1., 5e-324, 48.)])
def test_curve_rejects_extrapolation_shares_capacity_and_underflow(evidence, load, share, power, hours):
    with pytest.raises(ValueError):
        assess(evidence, conditional(profile_use='other_site_proxy', electricity_kwh=1000., period_hours=hours,
            fuel_method='part_load_curve', rated_shaft_kw=power,
            load_segments=[dict(load_fraction=load, energy_share=share)]))


def test_frozen_export_replays_and_rejects_resealed_promotions(evidence):
    doc = assess(evidence, conditional())
    text = html_report(doc)
    evidence['case']['records'][0]['shore_kwh'] = 123
    assert html_report(doc) == text
    cloned = json.loads(json.dumps(doc))
    assert validate(cloned) == doc
    sorted_clone = json.loads(json.dumps(doc, sort_keys=True))
    assert html_report(sorted_clone) == text
    assert csv_report(sorted_clone) == csv_report(doc)
    for mutate in [lambda d: d['results'].update(health_benefit_krw=123),
                   lambda d: d['results'].update(net_nox_kg=123),
                   lambda d: d.update(causal_effect_verified=True),
                   lambda d: d.update(model_version='unknown')]:
        bad = deepcopy(doc)
        mutate(bad)
        bad['seal'] = fingerprint({k: v for k, v in bad.items() if k != 'seal'})
        for export in (validate, summary, comparison_rows, html_report, csv_report):
            with pytest.raises(ValueError):
                export(bad)


def test_escaping_and_csv_snapshot_identity(evidence):
    doc = assess(evidence, request(question='<script>alert(1)</script>', site_note='=HYPERLINK("evil")'))
    html = html_report(doc)
    assert '<script>' not in html and '&lt;script&gt;' in html
    rows = list(csv.DictReader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
    assert json.loads(rows[0]['value_json']) == doc
    assert all(not cell.startswith(('=', '+', '-', '@', '\t', '\r')) for row in rows for cell in row.values())
    assert len(load_shore_power()['sources']) == 3
