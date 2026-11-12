from copy import deepcopy
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path

import pytest

from clicomap.data_access.site_energy import BUNDLE, load_site_energy
from clicomap.planning.documents import dumps, fingerprint
from clicomap.planning.site_energy import assess, measurements, review_investments
from clicomap.reporting.site_energy import html_report, csv_report

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def data():
    return load_site_energy()


def test_primary_source_hashes_and_reporting_boundaries(data):
    assert len(data['sources']) == 8
    for source in data['sources'].values():
        path = ROOT/source['path']
        if path.exists():
            assert sha256(path.read_bytes()).hexdigest() == source['sha256']
    case = data['case']
    assert case['reported_project_capex_krw'] == 2178500000
    assert sum(r['installation_krw'] for r in case['project_capex_components']) == 2178500000
    assert sum(r['installation_krw'] for r in case['baseline_capex_components']) == 1521308000
    assert case['annual_om_assumption']['project_krw'] == 23300000
    assert '선행연구2019' in case['annual_om_assumption']['status']
    assert case['actual_annual_om_krw'] is None and case['actual_energy_bill_krw'] is None
    assert not case['verified_installation_payment_available']
    assert data['audit']['verified_complete_site_cost_ledgers'] == 0


def test_weighted_monthly_measurements_are_not_pump_only_or_arithmetic_mean(data):
    d = measurements(data['case'])
    assert d['totals'] == dict(produced_thermal_kwh=1292092,system_electric_kwh=408620,
                             heat_pump_electric_kwh=304296,auxiliary_electric_kwh=104324)
    assert set(d['reported_total_differences'].values()) == {0}
    assert d['annual_system_cop'] == pytest.approx(1292092/408620)
    assert d['annual_system_cop'] == pytest.approx(3.162087024619451)
    assert d['arithmetic_mean_monthly_system_cop'] == pytest.approx(3.2535848240359466)
    assert d['annual_heat_pump_cop'] == pytest.approx(4.2461682046428475)
    assert d['heat_pump_only_electricity_undercount_fraction'] == pytest.approx(104324/408620)
    assert not d['calendar_complete'] and '리셋' in d['excluded_intervals']


def test_estimation_differences_are_not_silently_repaired_or_merged(data):
    d = assess(data,confirmed=True)
    assert d['household_estimation']['reported_totals']['geo_electric_kwh'] == 179265
    assert d['household_estimation']['monthly_minus_reported_total'] == {
        'load_mwh':.1,'geo_energy_cost_krw':1000,'geo_electric_kwh':0}
    sep = d['household_estimation']['rows'][8]
    assert sep['modeled_day_kwh']+sep['modeled_night_kwh'] == 6647
    assert sep['modeled_geo_electric_kwh'] == 6646
    assert d['household_estimation']['rows'][2]['modeled_day_kwh'] is None
    assert all(d[k] is None for k in ('actual_annual_om_krw','observed_npv_krw','net_nox_kg',
                                      'net_pm25_kg','health_benefit_krw','cost_per_kg_krw','social_bcr'))
    assert not d['verified_policy_causal_effect']


def test_constant_price_costs_match_independent_lifetime_arithmetic(data):
    d = assess(data,confirmed=True,discount_rate=0.,escalation_rate=0.)
    p = d['projection']
    # Initial construction, 30 annual costs, two replacements at10/20 years.
    assert p['project']['total_cost_pv_krw'] == 4868750000
    assert p['baseline']['total_cost_pv_krw'] == 5363004000
    assert p['cost_benefit_pv_krw'] == 494254000
    assert p['project']['rows'][30]['replacement_krw'] == 0
    assert p['project']['rows'][10]['replacement_krw'] == 747000000
    assert p['baseline']['rows'][10]['replacement_krw'] == 1060808000
    assert p['comparison'][0]['cumulative_benefit_pv_krw'] == -657192000


def test_discounting_lifetime_conflict_and_endpoint_are_explicit(data):
    normal = assess(data,confirmed=True)['projection']
    ten = assess(data,confirmed=True,indoor_ten_years=True)['projection']
    delta = 50000000*sum((1.0157/1.045)**y for y in (10,20))
    assert ten['project']['total_cost_pv_krw']-normal['project']['total_cost_pv_krw'] == pytest.approx(delta)
    for i in (10,20):
        assert any(r['item']=='실내 기계실 장비' for r in ten['project']['rows'][i]['replacement_items'])
    horizon10 = assess(data,confirmed=True,years=10)['projection']
    horizon11 = assess(data,confirmed=True,years=11)['projection']
    assert horizon10['project']['rows'][10]['replacement_krw'] == 0
    assert horizon11['project']['rows'][10]['replacement_krw'] > 0
    assert '잔존가치' in horizon10['endpoint_convention']


def test_price_sensitivity_preserves_negative_cost_effects_and_snapshots(data):
    original = deepcopy(data)
    d = assess(data,confirmed=True,project_energy_multiplier=10.,baseline_energy_multiplier=0.)
    assert d['projection']['cost_benefit_pv_krw'] < 0
    assert d['projection']['first_nonnegative_cumulative_year'] is None
    assert data == original
    d['case_snapshot']['measurements'][0]['produced_thermal_kwh'] = 0
    d['investment_snapshot']['esco'][0]['investment_krw'] = 0
    assert data == original


@pytest.mark.parametrize('options',[
    dict(confirmed=False),dict(years=0),dict(years=31),dict(years=True),dict(years=1.5),
    dict(discount_rate=float('nan')),dict(escalation_rate=float('inf')),
    dict(project_energy_multiplier=-1),dict(baseline_energy_multiplier=True),dict(indoor_ten_years='yes')])
def test_invalid_or_unconfirmed_scenarios_rejected(data,options):
    args = dict(confirmed=True);args.update(options)
    with pytest.raises(ValueError):
        assess(data,**args)


def test_investment_package_arithmetic_keeps_discrepancies_and_materials_separate(data):
    rows = {r['id']:r for r in review_investments(data['review'])}
    assert len(rows) == 10
    food = rows['esco_food_compressor']
    assert food['reported_saved_toe_year'] == 397.75
    assert food['subtracted_saved_toe_year'] == 396.75
    assert food['saved_toe_discrepancy'] == 1.
    assert food['saved_kwh_year'] is None
    ir = rows['sejin_ir_drying']
    assert ir['additional_electric_kwh_year'] == 132000
    assert ir['formula_energy_saving_krw_year'] == 57769682
    assert ir['energy_cost_discrepancy_krw'] == 682
    assert ir['subtracted_saved_toe_year'] == 45.53
    assert ir['reported_saved_toe_year'] == 45.56
    assert ir['energy_only_simple_ratio_years'] > 5.
    assert ir['energy_and_reported_material_simple_ratio_years'] < 1.61
    assert rows['cp_heat_recovery']['formula_saved_nm3_year'] == pytest.approx(70694.8)
    assert rows['cp_heat_recovery']['raw_conflicting_price_unit'] == '860.00원/kWh'
    assert sum(r['intervention_count'] for r in rows.values() if 'intervention_count' in r) == 17
    assert sum(r['investment_krw'] for r in rows.values() if 'intervention_count' in r) == 157000000
    assert all(r['net_nox_kg'] is None and r['net_pm25_kg'] is None for r in rows.values())


def test_corrupted_bundle_is_rejected(tmp_path):
    for name in ('audit.json','geothermal.json','investment_review.json','source_manifest.json'):
        (tmp_path/name).write_bytes((BUNDLE/name).read_bytes())
    (tmp_path/'geothermal.json').write_text('{}',encoding='utf-8')
    with pytest.raises(ValueError,match='해시'):
        load_site_energy(tmp_path)


def test_report_escaping_and_csv_full_replay(data):
    d = assess(data,confirmed=True)
    d['title'] = '<script>unsafe</script>'
    html = html_report(d,data['sources'])
    assert '<script>' not in html and '&lt;script&gt;' in html
    assert '408,620' in html and '실현 NPV' in html and '신축' in html
    rows = list(csv.DictReader(StringIO(csv_report(d).lstrip('\ufeff'))))
    assert json.loads(next(r['value_json'] for r in rows if r['section']=='document')) == d
    assert len([r for r in rows if r['section']=='measurement']) == 12


def test_widget_confirmation_and_result_invalidation():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_string('from clicomap.dashboard.site_energy import render\nrender()', default_timeout=30).run()
    assert not app.exception
    assert not [b for b in app.get('download_button') if b.key=='se_json']
    app.checkbox(key='se_confirm').check().run()
    assert not app.exception
    assert [b for b in app.get('download_button') if b.key=='se_json']
    original = next(x.value for x in app.caption if x.value.startswith('입력·결과 지문:'))
    assert original == '입력·결과 지문: '+fingerprint(assess(load_site_energy(),confirmed=True))
    app.checkbox(key='se_indoor').check().run()
    assert next(x.value for x in app.caption if x.value.startswith('입력·결과 지문:')) != original
    app.checkbox(key='se_confirm').uncheck().run()
    assert not [b for b in app.get('download_button') if b.key=='se_json']


def test_saved_report_replays_inputs_versions_and_bytes(data):
    expected = assess(data,confirmed=True)
    saved = json.loads((BUNDLE/'site-energy-review.json').read_text(encoding='utf-8'))
    assert saved == expected
    assert (BUNDLE/'site-energy-review.html').read_text(encoding='utf-8') == html_report(expected,data['sources'])
    note = json.loads((BUNDLE/'review.ipynb').read_text(encoding='utf-8'))
    assert note['metadata']['execution']['executed_cells'] == 3
    assert all(c['execution_count'] and c['outputs'] for c in note['cells'] if c['cell_type']=='code')
