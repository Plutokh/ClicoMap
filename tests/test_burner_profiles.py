from copy import deepcopy
import csv
from io import StringIO
import json
import pytest

from clicomap.data_access.burner_profiles import BUNDLE,load_burner_profiles
from clicomap.data_access.combustion import load_combustion
from clicomap.data_access.site_energy import load_site_energy
from clicomap.data_access.power_boundary import load_power_boundary
from clicomap.data_access.power_actuals import load_power_actuals
from clicomap.planning.burner_profiles import assess_heating,outlet_mass
from clicomap.planning.documents import fingerprint
from clicomap.reporting.burner_profiles import html_report,csv_report


@pytest.fixture
def data():return load_burner_profiles(),load_site_energy(),load_combustion(),load_power_boundary(),load_power_actuals()


def run(data,**kw):
    options=dict(efficiencies={'kim21_gb':.85,'kim21_cb':.923},heat_value_id='energy2017',energy_basis='gross',
        confirmed=True,source_transfer_confirmed=True,thermal_service_confirmed=True,
        boundary_proxy_confirmed=True,baseline_boiler_aux_kwh=0.)
    options.update(kw)
    return assess_heating(*data,['kim21_gb','kim21_cb'],['kei21_coal_0','kei21_lng_cc_6','komipo25_0'],**options)


def test_measured_outlets_are_pollutant_specific_and_not_current_field_observations(data):
    p={p['id']:p for p in data[0]['profiles']['profiles']}
    assert len(p)==4
    assert p['kim21_gb']['endpoints']['NOx']['kg_per_1000m3']==.810
    assert p['kim21_cb']['endpoints']['NOx']['kg_per_1000m3']==.243
    assert p['kim21_cb']['endpoints']['PM2.5']['kg_per_1000m3']==.000274
    assert 'LNB' in p['kim21_cb']['endpoints']['NOx']['apcd']
    assert '집진장치 없음' in p['kim21_cb']['endpoints']['PM2.5']['apcd']
    assert p['kim21_gt_filter']['endpoints']['NOx']['kg_per_1000m3'] is None
    assert all(p['measurement_year'] is None and not p['observed_site_match'] and not p['load_curve_available'] for p in p.values())
    assert data[0]['audit']['full_original_pages']==11
    assert data[0]['sources']['kim2021_lng_full.pdf']['sha256']=='aa7d46758c42ec2b8edac7423a0f1255c941214bdb6d345908e2d6ed3c90f65f'


def test_downstream_coefficient_disallows_another_control_efficiency(data):
    p={p['id']:p for p in data[0]['profiles']['profiles']}
    assert outlet_mass(p['kim21_cb'],'NOx',1,'1000m3')==.243
    assert outlet_mass(p['kim21_cb'],'PM2.5',1,'1000m3')==.000274
    assert outlet_mass(p['kim21_gt_filter'],'NOx',1,'1000m3') is None
    with pytest.raises(ValueError,match='추가'):
        outlet_mass(p['kim21_cb'],'NOx',1,'1000m3',additional_control_efficiency=0.)
    with pytest.raises(ValueError,match='단위'):outlet_mass(p['kim21_gb'],'NOx',1000,'m3')


def test_reference_type_efficiency_capacity_and_header_conflicts_preserved(data):
    c=data[0]['context']
    assert c['reference_efficiency']==.923 and '콘덴싱' in c['reference_boiler_type']
    assert c['product_efficiencies_percent']==[92.2,92.2,92.6,92.5]
    assert c['arithmetic_mean_percent']==92.375 and c['reported_mean_percent']==92.3
    assert c['capacity_verified'] is False and '100만kcal/h' in c['source_capacity_raw']
    assert any('가격(천원)' in n for n in c['conflicts'])


def test_independent_service_fuel_and_mass_arithmetic(data):
    d=run(data);a={a['profile_id']:a for a in d['activities']}
    assert a['kim21_cb']['gas_mj']==pytest.approx(1320772)
    assert a['kim21_gb']['gas_mj']==pytest.approx(1434203.0070588235)
    assert a['kim21_gb']['gas_mj']*.85==pytest.approx(a['kim21_cb']['gas_mj']*.923)
    assert d['service']['additional_electric_kwh']==86693
    r=next(r for r in d['rows'] if r['boiler_profile_id']=='kim21_cb' and r['grid_id']=='kei21_coal_0' and r['pollutant']=='NOx')
    # Independent dimensions: MJ / (MJ/Nm³) /1000 * kg/(1000Nm³), then kWh*kg/MWh.
    assert r['onsite_outlet_replaced_kg']==pytest.approx(1320772/43.1/1000*.243)
    assert r['upstream_change_kg']==pytest.approx(86693*.462/1000/.94)
    assert r['conditional_net_replaced_kg']==pytest.approx(1320772/43.1/1000*.243-86693*.462/1000/.94)
    assert a['kim21_cb']['historical_gas_charge_krw']==pytest.approx(1320772*15.5704)
    assert d['inventory_reference_snapshot']['nox']==3.7
    assert d['cost_context']['reported_geo_capex_krw']==2178500000
    assert d['cost_per_kg_krw'] is None and d['observed_npv_krw'] is None


def test_unknown_efficiency_only_blocks_that_cohort_and_auxiliary_is_not_zero(data):
    d=run(data,efficiencies={'kim21_gb':None,'kim21_cb':.923})
    assert all(r['gas_mj'] is None and r['conditional_net_replaced_kg'] is None for r in d['rows'] if r['boiler_profile_id']=='kim21_gb')
    assert any(r['conditional_net_replaced_kg'] is not None for r in d['rows'] if r['boiler_profile_id']=='kim21_cb')
    d=run(data,baseline_boiler_aux_kwh=None)
    assert all(r['onsite_outlet_replaced_kg'] is not None and r['conditional_net_replaced_kg'] is None for r in d['rows'])
    assert d['service']['additional_electric_kwh'] is None


@pytest.mark.parametrize('flag',['source_transfer_confirmed','thermal_service_confirmed','boundary_proxy_confirmed'])
def test_unconfirmed_scopes_cannot_produce_site_mass(data,flag):
    d=run(data,**{flag:False})
    assert all(r['onsite_outlet_replaced_kg'] is None and r['conditional_net_replaced_kg'] is None for r in d['rows'])


def test_endpoint_missingness_rounding_negative_net_and_negative_electric_change(data):
    d=run(data)
    cb=[r for r in d['rows'] if r['boiler_profile_id']=='kim21_cb']
    assert all(r['conditional_net_replaced_kg']<0 for r in cb if r['grid_id'].startswith('kei21'))
    assert all(r['conditional_net_replaced_kg'] is None for r in cb if r['grid_id']=='komipo25_0' and r['pollutant']=='PM2.5')
    d=run(data,baseline_boiler_aux_kwh=100000.)
    assert d['service']['additional_electric_kwh']==-13307
    r=next(r for r in d['rows'] if r['grid_id']=='komipo25_0' and r['pollutant']=='NOx')
    assert r['upstream_change_kg']<0
    assert r['conditional_net_replaced_kg']>r['onsite_outlet_replaced_kg']
    low,high=r['source_rounding_only_net_bounds_kg']
    assert low<r['conditional_net_replaced_kg']<high


def test_alternate_heat_basis_and_condensing_efficiency_bounds(data):
    gross=run(data);net=run(data,energy_basis='net',efficiencies={'kim21_gb':.85,'kim21_cb':1.02})
    assert net['activities'][1]['gas_mj']<gross['activities'][1]['gas_mj']
    assert net['inputs']['energy_basis']=='net'
    newer=run(data,heat_value_id='energy2022')
    assert newer['activities'][1]['gas_nm3']>gross['activities'][1]['gas_nm3']
    with pytest.raises(ValueError):run(data,efficiencies={'kim21_gb':.85,'kim21_cb':1.02})


@pytest.mark.parametrize('kw',[{'confirmed':False},{'efficiencies':{'kim21_gb':0.,'kim21_cb':.923}},
    {'efficiencies':{'kim21_gb':float('nan'),'kim21_cb':.923}},
    {'efficiencies':{'kim21_gb':True,'kim21_cb':.923}},
    {'efficiencies':{'kim21_gb':1e-308,'kim21_cb':.923}},
    {'efficiencies':{'kim21_cb':.923}}, {'delivery_ratio':0.}, {'delivery_ratio':float('inf')},
    {'baseline_boiler_aux_kwh':-1.},{'baseline_boiler_aux_kwh':float('nan')},
    {'energy_basis':'unknown'},{'heat_value_id':'unknown'}])
def test_invalid_inputs(data,kw):
    with pytest.raises(ValueError):run(data,**kw)


def test_incompatible_turbine_rejected_for_household_model(data):
    with pytest.raises(ValueError,match='가스터빈'):
        assess_heating(*data,['kim21_gt'],['kei21_coal_0'],efficiencies={'kim21_gt':.9},
            heat_value_id='energy2017',energy_basis='gross',confirmed=True)


def test_condensables_not_added_or_interpreted_as_total_fine_pm(data):
    d=run(data);audit=d['particle_audit']
    assert not audit['coefficient_adopted'] and not audit['ready_for_mass_calculation']
    assert audit['observations'][2]['cpm_mg_sm3']==.5
    assert d['complete_primary_pm25_net_kg'] is None and d['secondary_pm25_kg'] is None
    assert d['health_benefit_krw'] is None
    assert all('여과성' in r['particle_scope'] for r in d['rows'] if r['pollutant']=='PM2.5')


def test_purity_reports_replay_and_bundle_tamper_rejected(data,tmp_path):
    before=deepcopy(data);d=run(data);assert data==before
    d['title']='<script>alert(1)</script>'
    html=html_report(d,data[0]['sources'])
    assert '<script>' not in html and '&lt;script&gt;' in html
    assert '100만kcal/h' in html and '응축성' in html
    records=list(csv.DictReader(StringIO(csv_report(d).lstrip('\ufeff'))))
    assert json.loads(records[0]['value_json'])==d
    assert len([r for r in records if r['section']=='rows'])==12
    for name in ['audit.json',*data[0]['audit']['outputs']]:
        (tmp_path/name).write_bytes((BUNDLE/name).read_bytes())
    (tmp_path/'profiles.json').write_text('{}',encoding='utf-8')
    with pytest.raises(ValueError,match='해시'):load_burner_profiles(tmp_path)


def test_saved_report_and_notebook(data):
    d=run(data)
    saved=json.loads((BUNDLE/'burner-review.json').read_text(encoding='utf-8'))
    assert saved==d
    sources={s['id']:s for part in data for s in part['sources'].values()}
    assert (BUNDLE/'burner-review.html').read_text(encoding='utf-8')==html_report(d,sources)
    n=json.loads((BUNDLE/'review.ipynb').read_text(encoding='utf-8'))
    assert n['metadata']['execution']['executed_cells']==3
    assert all(c['outputs'] for c in n['cells'] if c['cell_type']=='code')


def test_browser_adapter_confirmation_auxiliary_and_invalidation():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string('from clicomap.dashboard.burner_profiles import render\nrender()').run()
    assert not app.exception
    assert not [b for b in app.get('download_button') if b.key=='bh_json']
    for key in ['bh_service','bh_source','bh_boundary','bh_confirm']:
        app.checkbox(key=key).check()
    app.run();assert not app.exception
    assert [b for b in app.get('download_button') if b.key=='bh_json']
    assert any('보조전력 미확보' in c.value for c in app.caption)
    app.checkbox(key='bh_aux_enabled').check().run()
    assert not app.exception
    original=next(c.value for c in app.caption if c.value.startswith('입력·결과 지문:'))
    assert original=='입력·결과 지문: '+fingerprint(run((load_burner_profiles(),load_site_energy(),load_combustion(),load_power_boundary(),load_power_actuals())))
    app.number_input(key='bh_eta_kim21_gb').set_value(80.).run()
    assert next(c.value for c in app.caption if c.value.startswith('입력·결과 지문:'))!=original
    app.checkbox(key='bh_confirm').uncheck().run()
    assert not [b for b in app.get('download_button') if b.key=='bh_json']
