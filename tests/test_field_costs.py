from copy import deepcopy
import csv
from io import StringIO
import json
import pytest

from clicomap.data_access.field_costs import BUNDLE,load_field_costs
from clicomap.planning.field_costs import assess,capital_recovery_factor,control_upgrade,trends
from clicomap.planning.documents import fingerprint
from clicomap.reporting.field_costs import html_report,csv_report

@pytest.fixture
def data():return load_field_costs()

def run(data,**kw):
    args=dict(confirmed=True,forecast_confirmed=True,cost_timing_confirmed=True)
    args.update(kw)
    return assess(data,['yongin2019','yongin2020'],**args)

def test_same_site_project_grain_dedup_and_nominal_amounts(data):
    assert [r['nox_t'] for r in data['site']['annual']]==[40.066,11.778,3.214,7.942,12.055]
    ps=data['projects']['projects']
    assert len(ps)==2 and sum(p['reported_total_investment_krw'] for p in ps)==2276504000
    assert set(ps[0]['equipment']).isdisjoint(ps[1]['equipment'])
    assert data['audit']['profile']['duplicate_section_entries_excluded']==2
    assert [r['investment_table_status'] for r in data['site']['annual']]==[
        '공란·0 아님','사업별 총투자비 보고','사업별 총투자비 보고','공란·0 아님','공란·0 아님']
    assert all(p['paid_installation_krw'] is None and p['actual_annual_om_krw'] is None for p in ps)

def test_storage_unit_break_and_floor_preserved(data):
    a=data['site']['annual']
    assert [r['energy_native_unit'] for r in a]==['TOE','TOE','TOE','TJ','TJ']
    assert a[2]['energy_tj']==pytest.approx(12608.726271*.0418605)
    assert a[2]['energy_display_tj']=='527.807'
    assert a[4]['energy_native_value']=='971.514977610358' and a[4]['energy_display_tj']=='971.514'
    assert a[3]['energy_tj']==pytest.approx(697.3457678512215)

def test_annual_difference_is_not_permit_forecast_or_causal_policy_reduction(data):
    d=run(data)
    nox,sox,pm,total=d['trend']['rows']
    assert nox['reported_difference_t']==pytest.approx(8.564)
    assert nox['reported_reduction_fraction']==pytest.approx(8.564/11.778)
    assert total['reported_reduction_fraction']==pytest.approx(17.2/20.414)
    assert total['reported_reduction_fraction']!=nox['reported_reduction_fraction']
    assert d['totals']['permit_forecast_kg_year']==86700
    assert 64.7>data['site']['annual'][0]['nox_t']
    assert all(r['causal_reduction_kg'] is None for r in d['trend']['rows'])
    assert not d['causal_effect_verified'] and d['pm25_reduction_kg'] is None

def test_zero_reported_unresolved_pm_is_not_zero_pm25(data):
    d=run(data,before_year=2020,after_year=2021)
    assert all(r['pm25_t'] is None for r in d['trend']['series'])
    assert d['trend']['rows'][1]['before_t']==0
    assert d['trend']['rows'][1]['reported_reduction_fraction'] is None
    assert d['trend']['rows'][0]['reported_difference_t']<0
    assert d['health_benefit_krw'] is None

def test_control_upgrade_requires_correct_mass_boundary_and_preserves_negative():
    o=control_upgrade(.6892,.81,1000,mass_basis='baseline_outlet',confirmed=True)
    i=control_upgrade(.6892,.81,1000,mass_basis='uncontrolled_inlet',confirmed=True)
    assert o['conditional_reduction_kg']==pytest.approx(388.6743886743888)
    assert i['conditional_reduction_kg']==pytest.approx(120.8)
    assert o['conditional_post_outlet_kg']==pytest.approx(611.3256113256112)
    assert o['observed_reduction_kg'] is None
    assert control_upgrade(.81,.5,100,confirmed=True)['conditional_reduction_kg']<0
    assert control_upgrade(1,.8)['relative_baseline_outlet_reduction'] is None
    with pytest.raises(ValueError):control_upgrade(1,.8,0,confirmed=True)
    assert control_upgrade(1,.8,100,mass_basis='uncontrolled_inlet',confirmed=True)['conditional_reduction_kg']==pytest.approx(-20)

def test_annualization_and_permit_only_denominator(data):
    d=run(data)
    independent=(.045*(1.045**10))/((1.045**10)-1)
    assert d['capital_recovery_factor']==pytest.approx(independent)
    assert d['totals']['assumed_annualized_capex_krw']==pytest.approx(2276504000*independent)
    assert d['totals']['forecast_capex_only_krw_per_kg']==pytest.approx(2276504000*independent/86700)
    assert d['totals']['conditional_annual_cost_krw'] is None
    assert d['totals']['forecast_scenario_cost_krw_per_kg'] is None
    assert d['actual_cost_per_kg_krw'] is None and d['observed_npv_krw'] is None
    assert capital_recovery_factor(10,0)==.1
    assert capital_recovery_factor(10,1e-12)==pytest.approx(.1)

def test_unconfirmed_cost_and_forecast_scopes_cannot_fill_cost_per_kg(data):
    d=run(data,forecast_confirmed=False)
    assert d['totals']['assumed_annualized_capex_krw'] is not None
    assert d['totals']['forecast_capex_only_krw_per_kg'] is None
    assert d['totals']['permit_forecast_kg_year'] is None
    d=run(data,cost_timing_confirmed=False)
    assert d['totals']['assumed_annualized_capex_krw'] is None
    assert d['totals']['reported_distinct_capex_krw']==2276504000

def test_unknown_zero_and_negative_om_kept_distinct(data):
    d=run(data,annual_incremental_om={'yongin2019':0.,'yongin2020':0.})
    assert d['totals']['forecast_scenario_cost_krw_per_kg']==d['totals']['forecast_capex_only_krw_per_kg']
    assert d['actual_annual_om_krw'] is None
    partial=run(data,annual_incremental_om={'yongin2019':0.,'yongin2020':None})
    assert partial['totals']['conditional_annual_cost_krw'] is None
    negative=run(data,annual_incremental_om={'yongin2019':-1e9,'yongin2020':-1e9})
    assert negative['totals']['forecast_scenario_cost_krw_per_kg']<0

def test_public_unit_award_is_not_annual_paid_om(data):
    c=data['contracts']['contracts'][0]
    assert c['award_amount_raw']=='1,822,160' and c['estimated_price_raw']=='2,069,314.32'
    assert c['estimated_total_including_vat_krw']==24121350
    assert c['preliminary_base_including_vat_krw']==2067340
    assert c['contract_end']=='2023-03-31'
    assert c['annual_cost_krw'] is None and c['actual_paid_krw'] is None
    assert not c['matched_to_burner_increment']
    assert len(data['manifest']['sources'])==24
    assert data['sources']['kdhc_yongin_measurement_2022_bidview.json']['request_method']=='POST'

def test_custom_control_never_uses_whole_site_annual_mass_by_default(data):
    d=run(data)
    assert d['custom_control'] is None
    assert all(c['conditional_reduction_kg'] is None for c in d['controls'])
    option=dict(group_id='yongin_3',mass_basis='baseline_outlet',mass_kg=1000.,confirmed=True)
    d=run(data,control_scenario=option)
    assert d['custom_control']['conditional_reduction_kg']==pytest.approx(388.674388674)
    assert d['trend']['rows'][0]['reported_difference_t']==pytest.approx(8.564)
    with pytest.raises(ValueError):run(data,control_scenario={**option,'confirmed':False})
    with pytest.raises(ValueError):run(data,control_scenario={**option,'group_id':'elsewhere'})

@pytest.mark.parametrize('kw',[{'confirmed':False},{'before_year':2020,'after_year':2019},{'before_year':2000},
    {'before_year':2019.0},
    {'years':0},{'years':True},{'years':1.5},{'years':51},{'discount_rate':float('nan')},{'discount_rate':True},
    {'discount_rate':-1.},{'annual_incremental_om':{'yongin2019':0.}},
    {'annual_incremental_om':{'yongin2019':float('inf'),'yongin2020':0.}}])
def test_invalid_inputs_rejected(data,kw):
    with pytest.raises(ValueError):run(data,**kw)

@pytest.mark.parametrize('b,a,m,basis,confirm',[(1.1,.8,None,'baseline_outlet',False),
    (.2,float('nan'),None,'baseline_outlet',False),(.2,.8,-1,'baseline_outlet',True),
    (.2,.8,100,'baseline_outlet',False),(.2,.8,100,'kWh',True)])
def test_control_invalid_inputs(b,a,m,basis,confirm):
    with pytest.raises(ValueError):control_upgrade(b,a,m,mass_basis=basis,confirmed=confirm)

def test_duplicate_project_and_hash_corruption_rejected(data,tmp_path):
    with pytest.raises(ValueError):assess(data,['yongin2019','yongin2019'],confirmed=True)
    for name in ['audit.json',*data['audit']['outputs']]:
        (tmp_path/name).write_bytes((BUNDLE/name).read_bytes())
    (tmp_path/'projects.json').write_text('{}',encoding='utf-8')
    with pytest.raises(ValueError,match='해시'):load_field_costs(tmp_path)

def test_purity_html_escaping_and_typed_csv(data):
    before=deepcopy(data);d=run(data);assert before==data
    d['title']='<script>alert(1)</script>'
    html=html_report(d,data['sources']);assert '<script>' not in html and '&lt;script&gt;' in html
    assert '단가계약' in html and '2023-03-31' in html and '허가' in html
    records=list(csv.DictReader(StringIO(csv_report(d).lstrip('\ufeff'))))
    assert json.loads(records[0]['value_json'])==d
    assert len([r for r in records if r['section']=='annual'])==5

def test_saved_example_and_executed_notebook(data):
    d=run(data)
    saved=json.loads((BUNDLE/'field-costs-review.json').read_text(encoding='utf-8'))
    assert d==saved
    assert (BUNDLE/'field-costs-review.html').read_text(encoding='utf-8')==html_report(d,data['sources'])
    note=json.loads((BUNDLE/'review.ipynb').read_text(encoding='utf-8'))
    assert note['metadata']['execution']['executed_cells']==3
    assert all(c['outputs'] for c in note['cells'] if c['cell_type']=='code')

def test_dashboard_gates_missing_om_invalidation_and_download_hiding():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string('from clicomap.dashboard.field_costs import render\nrender()').run()
    assert not app.exception
    assert not [b for b in app.get('download_button') if b.key=='fc_json']
    for key in ['fc_timing','fc_forecast','fc_confirm']:app.checkbox(key=key).check()
    app.run();assert not app.exception
    assert any('증분 O&M 가정 미입력' in c.value for c in app.caption)
    original=next(c.value for c in app.caption if c.value.startswith('입력·결과 지문:'))
    assert original=='입력·결과 지문: '+fingerprint(run(load_field_costs()))
    app.number_input(key='fc_rate').set_value(5.).run()
    assert next(c.value for c in app.caption if c.value.startswith('입력·결과 지문:'))!=original
    app.checkbox(key='fc_confirm').uncheck().run()
    assert not [b for b in app.get('download_button') if b.key=='fc_json']
