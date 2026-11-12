from copy import deepcopy
import csv
from io import StringIO
import json

import pytest

from clicomap.data_access.combustion import BUNDLE,load_combustion
from clicomap.data_access.power_actuals import load_power_actuals
from clicomap.data_access.power_boundary import load_power_boundary
from clicomap.data_access.site_energy import load_site_energy
from clicomap.planning.combustion import assess,inventory_mass,grid_catalog
from clicomap.planning.documents import fingerprint
from clicomap.reporting.combustion import html_report,csv_report


@pytest.fixture
def data():
    return load_combustion(),load_site_energy(),load_power_boundary(),load_power_actuals()


def run(data,cid='sejin_ir_drying',**kw):
    options=dict(confirmed=True,classification_confirmed=True,volume_basis_confirmed=True,
        grid_transfer_confirmed=True,control_efficiencies={'NOx':0.,'PM2.5':0.})
    options.update(kw)
    return assess(cid,*data,['kei21_coal_0','kei21_lng_cc_6','komipo25_0'],**options)


def test_factors_are_edition_not_field_measurements(data):
    f={r['id']:r for r in data[0]['catalog']['factors']}
    assert len(f)==8
    assert f['industrial_lng_boiler']['nox']==3.7
    assert f['industrial_lng_turbine']['nox']==6.04
    assert f['industrial_lpg_boiler']['nox']==2.28
    assert f['residential_lpg_boiler']['nox']==2.18
    assert f['industrial_lpg_boiler']['coefficient_unit']=='kg/kL'
    assert all(r['edition_year']==2025 and r['field_measurement_year'] is None for r in f.values())
    assert data[0]['catalog']['boiler_program_reference']['nox_kg_per_boiler_year']==3.6
    s=data[0]['sources']['capss_manual_vii.pdf']
    assert s['reused'] and s['sha256']=='fd84b21d6b0e54408e376ca027948a0355c65546d50a15b46ee0da1e08b7ed37'


def test_missing_control_is_not_zero_and_controlled_factor_never_double_counts(data):
    f={r['id']:r for r in data[0]['catalog']['factors']}
    assert inventory_mass(f['industrial_lng_boiler'],1,'1000m3','NOx')==dict(potential_kg=3.7,outlet_kg=None)
    assert inventory_mass(f['industrial_lng_boiler'],1,'1000m3','NOx',control_efficiency=0)['outlet_kg']==3.7
    assert inventory_mass(f['industrial_bfg_boiler'],1,'1000m3','NOx')==dict(potential_kg=None,outlet_kg=.2001)
    assert inventory_mass(f['industrial_cog_boiler'],1,'1000m3','PM2.5')==dict(potential_kg=None,outlet_kg=None)
    with pytest.raises(ValueError,match='이중'):
        inventory_mass(f['industrial_bfg_boiler'],1,'1000m3','NOx',control_efficiency=0)
    with pytest.raises(ValueError,match='단위'):
        inventory_mass(f['industrial_lpg_boiler'],1,'1000m3','NOx')


def test_independent_industrial_arithmetic_and_same_case_costs(data):
    cp=run(data,'cp_heat_recovery',cp_auxiliary_delta_kwh=0.)
    assert cp['activity']['gas_nm3']==pytest.approx(70694.8)
    assert cp['rows'][0]['conditional_net_replaced_kg']==pytest.approx(261.57076)
    assert cp['rows'][3]['conditional_net_replaced_kg']==pytest.approx(2.120844)
    assert cp['activity']['investment_review']['investment_krw']==20900000
    assert cp['activity']['investment_review']['formula_energy_saving_krw_year']==60797528
    d=run(data)
    nox=next(r for r in d['rows'] if r['profile_id']=='kei21_coal_0' and r['pollutant']=='NOx')
    assert nox['uncontrolled_potential_replaced_kg']==pytest.approx(275.1986)
    assert nox['additional_electric_kwh']==132000
    assert nox['upstream_change_kg']==pytest.approx(64.87659574468085)
    assert nox['conditional_net_replaced_kg']==pytest.approx(210.32200425531913)
    assert nox['consumption_kg_kwh']==pytest.approx(.462/1000/.94)
    cost=d['activity']['investment_review']
    assert cost['formula_energy_saving_krw_year']==57769682 and cost['investment_krw']==291000000
    assert cost['reported_material_saving_krw_year']==123814000
    assert d['actual_annual_om_krw'] is None and d['cost_per_kg_krw'] is None


@pytest.mark.parametrize('option',[{'classification_confirmed':False},{'volume_basis_confirmed':False}])
def test_unmatched_class_or_volume_blocks_mass(data,option):
    d=run(data,**option)
    assert all(r['conditional_net_replaced_kg'] is None and r['uncontrolled_potential_replaced_kg'] is None for r in d['rows'])


def test_endpoint_missingness_and_unknown_auxiliary(data):
    d=run(data,control_efficiencies={})
    assert d['rows'][0]['uncontrolled_potential_replaced_kg'] is not None
    assert all(r['conditional_outlet_replaced_kg'] is None for r in d['rows'])
    d=run(data,'cp_heat_recovery')
    assert d['rows'][0]['conditional_outlet_replaced_kg']==pytest.approx(261.57076)
    assert all(r['upstream_change_kg'] is None and r['conditional_net_replaced_kg'] is None for r in d['rows'])
    d=run(data)
    assert next(r for r in d['rows'] if r['profile_id']=='komipo25_0' and r['pollutant']=='NOx')['conditional_net_replaced_kg'] is not None
    assert next(r for r in d['rows'] if r['profile_id']=='komipo25_0' and r['pollutant']=='PM2.5')['conditional_net_replaced_kg'] is None


def test_grid_temporal_transfer_and_rounding_only_bounds(data):
    d=run(data,grid_transfer_confirmed=False)
    assert all(r['upstream_change_kg'] is None for r in d['rows'])
    d=run(data)
    r=next(r for r in d['rows'] if r['profile_id']=='komipo25_0' and r['pollutant']=='NOx')
    assert r['source_rounding_only_net_bounds_kg']==pytest.approx([275.1986-132000*.0545/1000/.94,275.1986-132000*.0535/1000/.94])
    assert not any(p['id']=='komipo25_1' and p['nox'] is not None for p in grid_catalog(data[2],data[3]).values())


def test_nonlinear_claims_not_used_and_negative_net_retained(data):
    d=run(data,control_efficiencies={'NOx':.99,'PM2.5':.99})
    assert all(r['conditional_net_replaced_kg']<0 for r in d['rows'] if r['conditional_net_replaced_kg'] is not None)
    assert '선형' in ' '.join(d['limitations'])


def test_heating_scopes_basis_vintage_and_service(data):
    d=run(data,'gamjeon_geothermal_2021',service_equivalent=True)
    assert all(r['uncontrolled_potential_replaced_kg'] is None for r in d['rows'])
    kwargs=dict(service_equivalent=True,heat_value_id='energy2017',gas_energy_basis='gross')
    d=run(data,'gamjeon_geothermal_2021',**kwargs)
    assert d['activity']['additional_electric_kwh']==86693
    assert d['activity']['gas_nm3']==pytest.approx(30644.361948955917)
    assert d['rows'][0]['uncontrolled_potential_replaced_kg']==pytest.approx(113.3841392111369)
    d2=run(data,'gamjeon_geothermal_2021',**dict(kwargs,gas_energy_basis='net'))
    d3=run(data,'gamjeon_geothermal_2021',**dict(kwargs,heat_value_id='energy2022'))
    assert d2['activity']['gas_nm3']>d3['activity']['gas_nm3']>d['activity']['gas_nm3']
    assert all(r['conditional_net_replaced_kg'] is None for r in run(data,'gamjeon_geothermal_2021',**dict(kwargs,service_equivalent=False))['rows'])


@pytest.mark.parametrize('kw',[{'confirmed':False},{'delivery_ratio':0},{'delivery_ratio':float('nan')},
    {'delivery_ratio':float('inf')},{'delivery_ratio':True},{'control_efficiencies':{'NOx':1.01}},
    {'control_efficiencies':{'NOx':-.1}},{'control_efficiencies':{'NOx':True}},
    {'control_efficiencies':{'SOx':0}},{'heat_value_id':'absent'},
    {'cp_auxiliary_delta_kwh':float('inf')}])
def test_invalid_inputs(data,kw):
    with pytest.raises(ValueError):run(data,'cp_heat_recovery',**kw)


def test_purity_snapshot_reports_and_corruption(data,tmp_path):
    before=deepcopy(data);d=run(data)
    assert data==before
    assert d['source_versions']==data[0]['versions']
    d['title']='<script>unsafe</script>'
    html=html_report(d,data[0]['sources'])
    assert '<script>' not in html and '&lt;script&gt;' in html
    assert '3.7' in html and 'O&amp;M' in html
    rows=list(csv.DictReader(StringIO(csv_report(d).lstrip('\ufeff'))))
    assert json.loads(rows[0]['value_json'])==d
    for name in ('audit.json','source_manifest.json','factors.json'):
        (tmp_path/name).write_bytes((BUNDLE/name).read_bytes())
    (tmp_path/'factors.json').write_text('{}',encoding='utf-8')
    with pytest.raises(ValueError,match='해시'):load_combustion(tmp_path)


def test_examples_replay_all_inputs_and_code_versions(data):
    for cid in ('cp_heat_recovery','sejin_ir_drying','gamjeon_geothermal_2021'):
        d=json.loads((BUNDLE/(cid+'.json')).read_text(encoding='utf-8'))
        kw=deepcopy(d['inputs']);kw.pop('case_id');ids=kw.pop('profile_ids')
        expected=assess(cid,*data,ids,**kw)
        assert d==expected
        sources={**data[0]['sources'],**data[1]['sources'],**data[2]['sources'],**data[3]['sources']}
        assert (BUNDLE/(cid+'.html')).read_text(encoding='utf-8')==html_report(expected,sources)
    n=json.loads((BUNDLE/'review.ipynb').read_text(encoding='utf-8'))
    assert n['metadata']['execution']['executed_cells']==3


def test_widget_requires_confirmation_and_invalidates_results():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string('from clicomap.dashboard.combustion import render\nrender()', default_timeout=15).run()
    assert not app.exception
    assert not [b for b in app.get('download_button') if b.key=='cb_json']
    app.checkbox(key='cb_class').check()
    app.checkbox(key='cb_volume').check()
    app.checkbox(key='cb_confirm').check().run()
    assert not app.exception
    assert [b for b in app.get('download_button') if b.key=='cb_json']
    original=next(x.value for x in app.caption if x.value.startswith('입력·결과 지문:'))
    app.checkbox(key='cb_nox_enabled').check().run()
    assert next(x.value for x in app.caption if x.value.startswith('입력·결과 지문:'))!=original
    app.selectbox(key='cb_case').select('gamjeon_geothermal_2021').run()
    assert not app.exception
    app.selectbox(key='cb_hv').select('energy2017').run()
    app.checkbox(key='cb_service').check().run()
    assert not app.exception
    app.checkbox(key='cb_confirm').uncheck().run()
    assert not [b for b in app.get('download_button') if b.key=='cb_json']
