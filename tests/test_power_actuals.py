"""Published annual data, endpoint gaps, precision and cross-year transfer."""
from copy import deepcopy
import csv
from hashlib import sha256
from io import StringIO
import json

import pytest

from clicomap.data_access.matched_cases import load_cases
from clicomap.data_access.power_actuals import BUNDLE,ROOT,load_power_actuals
from clicomap.planning.documents import dumps
from clicomap.planning.power_actuals import assess,precision_bounds
from clicomap.reporting.power_actuals import html_report,csv_report


@pytest.fixture(scope='module')
def data():return load_power_actuals()


@pytest.fixture(scope='module')
def cases():return load_cases()


def scenario(data,cases,case_id='nara_2019_2023',plants=None,**kwargs):
    case=next(c for c in cases['cases'] if c['id']==case_id)
    options=dict(case_versions=cases['versions'],delivery_ratio=.94,confirmed=True,
                 year_transfer_confirmed=True,service_equivalent=case_id=='gangneung_2017')
    options.update(kwargs)
    return assess(case,data,plants or ['komipo25_0','komipo25_6'],**options)


def test_native_units_cells_totals_and_raw_sources(data):
    assert data['audit']['new_documents']==5
    records=data['plants']['records'];plants=records[:-1]
    assert len(plants)==10 and records[-1]['scope']=='전사 합계'
    assert sum(r['NOx']['intensity_tonnes_gwh']['value'] is not None for r in plants)==9
    assert sum(r['NOx']['mass_tonnes']['value'] for r in plants)==2027
    assert sum(r['TSP']['mass_tonnes']['value'] for r in plants if r['TSP']['mass_tonnes']['value'] is not None)==143
    assert records[-1]['NOx']['intensity_tonnes_gwh']['value']==.053
    assert all(r['pm25_kg_mwh'] is None and r['generation_mwh'] is None for r in records)
    cc=next(r for r in plants if r['name']=='보령복합')
    assert cc['NOx']['mass_tonnes']['value']==124
    assert cc['NOx']['intensity_tonnes_gwh']['raw']==''
    assert cc['NOx']['intensity_tonnes_gwh']['value'] is None
    assert cc['TSP']['mass_tonnes']['raw']=='-'
    assert cc['TSP']['mass_tonnes']['source_cell']['column_span']==2
    assert any('mg/Sm²' in s for s in data['plants']['limitations'])
    assert any('141.9' in s for s in data['plants']['limitations'])
    for r in data['sources'].values():
        path=ROOT/r['path']
        if path.exists():assert sha256(path.read_bytes()).hexdigest()==r['sha256']


def test_cost_plan_not_a_ledger_and_inconsistencies_preserved(data):
    plan=data['costs']['records'][0]
    assert plan['evidence_type']=='사업계획·예상효과'
    assert plan['planned_total_krw']==1397894000
    assert plan['planned_government_krw']+plan['planned_private_krw']-plan['planned_total_krw']==-1000
    assert plan['expected_maintenance_saving_table_krw_year']==347000000
    assert plan['expected_maintenance_saving_text_krw_year']==340000000
    assert plan['facility_id'] is None and plan['vat_included'] is None
    assert not plan['paid_receipt_available']
    assert data['costs']['complete_site_cost_ledgers']==0
    assert all(plan[k] is None for k in ('actual_installation_krw','actual_operating_krw_year','actual_dust_reduction_kg'))


def test_damaged_bundle_refused(tmp_path):
    for p in BUNDLE.iterdir():
        if p.is_file():(tmp_path/p.name).write_bytes(p.read_bytes())
    (tmp_path/'plant_records.json').write_text('{}',encoding='utf-8')
    with pytest.raises(ValueError,match='해시'):load_power_actuals(tmp_path)


def test_year_and_service_confirmations_are_separate(data,cases):
    with pytest.raises(ValueError,match='가정'):scenario(data,cases,confirmed=False)
    with pytest.raises(ValueError,match='다른 연도'):scenario(data,cases,year_transfer_confirmed=False)
    with pytest.raises(ValueError,match='동일 유효서비스'):
        scenario(data,cases,case_id='gangneung_2017',service_equivalent=False)
    assert scenario(data,cases,case_id='gangneung_2017')['activity']['year']==2017
    assert all(r['temporal_transfer_assumed'] for r in scenario(data,cases)['rows'])


def test_mass_intensity_unit_and_rounding_direction(data,cases):
    d=scenario(data,cases,plants=['komipo25_0']);r=d['rows'][0]
    assert r['activity_year']==2023 and r['factor_year']==2025
    assert r['generation_kg_mwh']==.054
    assert r['upstream_kg']==pytest.approx(462204*.054/1000/.94)
    assert r['onsite_replaced_kg']==pytest.approx(462204/.9*.00814)
    assert r['source_rounding_net_bounds_kg']==pytest.approx([
        462204/.9*.00814-462204*.0545/1000/.94,
        462204/.9*.00814-462204*.0535/1000/.94])
    assert r['source_rounding_net_bounds_kg'][0]<r['net_replaced_kg']<r['source_rounding_net_bounds_kg'][1]
    assert all(d[k] is None for k in ('npv_krw','cost_per_kg_krw','health_benefit_krw'))
    assert not d['causal_effect_verified']


def test_endpoint_missingness_does_not_become_zero_or_block_nox(data,cases):
    d=scenario(data,cases,case_id='gangneung_2017',plants=['komipo25_3'])
    nox,pm=d['rows']
    assert nox['net_replaced_kg'] is not None
    assert pm['onsite_replaced_kg']==pytest.approx(4782.9/1000*.072)
    assert pm['net_replaced_kg'] is None and pm['upstream_kg'] is None
    assert pm['source_rounding_net_bounds_kg'] is None
    assert d['selected_plants'][0]['TSP']['intensity_tonnes_gwh']['raw']=='0.000'
    blank=scenario(data,cases,plants=['komipo25_1'])
    assert blank['rows'][0]['net_replaced_kg'] is None
    assert blank['rows'][0]['missing']==['원문 NOx 원단위 공란']
    assert blank['rows'][0]['onsite_replaced_kg'] is not None


def test_old_inputs_unmodified_efficiency_only_on_shaft_and_signed_results(data,cases):
    original=deepcopy(cases)
    normal=scenario(data,cases,plants=['komipo25_0'])['rows'][0]
    half=scenario(data,cases,plants=['komipo25_0'],generator_efficiency=.45)['rows'][0]
    assert half['onsite_replaced_kg']==2*normal['onsite_replaced_kg']
    assert half['upstream_kg']==normal['upstream_kg']
    signed=scenario(data,cases,plants=['komipo25_5'],delivery_ratio=.1)['rows'][0]
    assert signed['net_replaced_kg']<0
    assert cases==original


@pytest.mark.parametrize('plant',['komipo25_total','komipo25_8','komipo25_9','missing'])
def test_company_and_unreviewed_boundaries_refused(data,cases,plant):
    with pytest.raises(ValueError):scenario(data,cases,plants=[plant])


@pytest.mark.parametrize('value',[0,1.01,float('inf'),float('nan'),True,None])
def test_supply_ratio_invalid(data,cases,value):
    with pytest.raises(ValueError):scenario(data,cases,delivery_ratio=value)


def test_precision_is_source_step_not_number_of_displayed_decimals():
    assert precision_bounds(.06)==(.0595,.0605)
    assert precision_bounds(0)==(0,.0005)


def test_html_escaping_and_csv_json_replay(data,cases):
    d=scenario(data,cases);d['case_name']='<script>bad</script>'
    html=html_report(d,{**cases['sources'],**data['sources']})
    assert '<script>' not in html and '&lt;script&gt;' in html
    assert '활동연도' in html and '계수연도' in html and '미산출' in html and '통계 신뢰구간' in html
    rows=list(csv.DictReader(StringIO(csv_report(d).lstrip('\ufeff'))))
    restored={k:json.loads(next(r['value_json'] for r in rows if r['field']==k)) for k in d if k!='rows'}
    restored['rows']=[json.loads(r['value_json']) for r in rows if r['record_type']=='result']
    assert dumps(restored)==dumps(d)


def test_widget_flow_refuses_cross_year_without_confirmation(caplog):
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string('from clicomap.dashboard.power_actuals import render\nrender()').run()
    assert not app.exception
    app.selectbox(key='pa_case').select('nara_2019_2023').run()
    app.checkbox(key='pa_confirm_nara_2019_2023').check().run()
    assert not [b for b in app.get('download_button') if b.key=='pa_json']
    assert any('다른 연도' in x.value for x in app.info)
    app.checkbox(key='pa_transfer_nara_2019_2023').check().run()
    assert not app.exception
    assert [b for b in app.get('download_button') if b.key=='pa_json']
    assert any('PM2.5' in x.value and '미산출' in x.value for x in app.warning)
    assert 'Serialization of dataframe to Arrow table was unsuccessful' not in caplog.text


def test_saved_examples_replay_all_inputs_results_and_versions(data,cases):
    sources={**cases['sources'],**data['sources']}
    for cid,name in [('gangneung_2017','gangneung-2025-proxy'),('nara_2019_2023','nara-2025-proxy')]:
        expected=scenario(data,cases,case_id=cid)
        saved=json.loads((BUNDLE/(name+'.json')).read_text(encoding='utf-8'))
        assert saved==expected
        assert (BUNDLE/(name+'.html')).read_text(encoding='utf-8')==html_report(expected,sources)
