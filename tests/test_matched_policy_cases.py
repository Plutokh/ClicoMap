"""Boundary matching, dimension checks, cost scope and honest partial results."""
from copy import deepcopy
from hashlib import sha256
import json
import math

import pytest

from clicomap.data_access.matched_cases import load_cases,BUNDLE,ROOT
from clicomap.planning.matched_cases import observed,conditional,report
from clicomap.reporting.matched_cases import html_report,csv_report


@pytest.fixture(scope='module')
def data():return load_cases()


def test_primary_hashes_and_time_series_grain(data):
    assert data['audit']['new_documents']==11
    assert data['audit']['same_target_complete_cost_ledgers']==0
    for r in data['sources'].values():
        p=ROOT/r['path']
        if p.exists():assert sha256(p.read_bytes()).hexdigest()==r['sha256']
    industry,heat,shore,farm=data['cases']
    assert len(heat['records'])==len({r['date'] for r in heat['records']})==43
    assert len(shore['records'])==len({r['year'] for r in shore['records']})==5
    assert len(industry['records'])==3
    assert sum(r['power_kwh'] for r in heat['records'])==5852
    assert sum(r['diesel_l'] for r in heat['records'])==pytest.approx(4782.9)
    assert all(math.isclose(r['power_kwh']*860,r['electric_equivalent_kcal']) for r in heat['records'])
    assert all(math.isclose(r['diesel_l']*8300,r['boiler_input_kcal']) for r in heat['records'])
    assert len(data['manifest']['unavailable'])==3


def test_company_boundary_is_not_replacement_esp_cost_or_positive_dust_effect(data):
    c=data['cases'][0];r=observed(c)
    assert [x['value'] for x in r['rows'][:3]]==[1194,1038,-889]
    assert r['rows'][3]['value']==417400000
    assert r['rows'][4]['value']==79500000
    assert c['records'][0]['government_capex_krw'] is None
    assert [r['value'] for r in c['costs']]==[520400000,983900000,470000000,1044200000]
    assert any('상위' in s and '더하지' in s for s in c['limitations'])
    s=conditional(c,confirmed=True)
    assert not s['rows'] and s['npv_krw'] is None
    assert r['cost_per_reduced_kg_krw'] is None


def test_heat_checks_service_before_proxy_emissions_and_keeps_grid_missing(data):
    c=data['cases'][1]
    with pytest.raises(ValueError):conditional(c)
    assert conditional(c,confirmed=True)['status']=='not_calculated_service_unconfirmed'
    s=conditional(c,confirmed=True,service_equivalent=True)
    lookup={r['label']:r for r in s['rows']}
    assert lookup['HP 구역군 전력량 요금 추정']['value']==pytest.approx(5852*39.2)
    assert lookup['경유 구역군 에너지비 추정']['value']==pytest.approx(4782.9*1309)
    assert lookup['조건부 온사이트 NOx 대체량']['value']==pytest.approx(4782.9/1000*5.46)
    assert lookup['전력 상류 포함 NOx 순대체량']['value'] is None
    assert lookup['전력 상류 포함 PM2.5 순대체량']['value'] is None
    assert observed(c)['rows'][2]['value']==0
    assert observed(c)['rows'][4]['value']==5
    assert c['costs'][0]['status']=='현장 관련 개략비'
    assert s['npv_krw'] is None
    supplied=conditional(c,confirmed=True,service_equivalent=True,overrides={'grid_nox':.001,'grid_pm25':.00001})
    row=next(r for r in supplied['rows'] if r['label']=='전력 상류 포함 NOx 순대체량')
    assert row['value']==pytest.approx(4782.9/1000*5.46-5852*.001)
    assert next(r for r in supplied['parameters'] if r['key']=='grid_nox')['status']=='사용자 가정'
    assert supplied['npv_krw'] is None


def test_shore_electric_kwh_not_shaft_and_measured_fuel_not_efficiency_twice(data):
    c=data['cases'][2];r=observed(c)
    assert r['rows'][4]['value']==pytest.approx(68406000/462204)
    s=conditional(c,confirmed=True);rows={r['label']:r for r in s['rows']}
    assert rows['2023 저부하 일정 운전 반사실 연료량']['value']==pytest.approx(462204/130*80)
    assert rows['2023 정격SFOC 전용 반사실 연료량']['value']==pytest.approx(462204/.9*.186/.8504)
    assert rows['2023 기술파일 전용 온사이트 NOx 대체량']['value']==pytest.approx(462204/.9*.00814)
    assert rows['2023 전력 상류 포함 NOx 순대체량']['value'] is None
    half=conditional(c,confirmed=True,overrides={'generator_efficiency':.45,'grid_nox':.01})
    changed={r['label']:r for r in half['rows']}
    assert changed['2023 저부하 일정 운전 반사실 연료량']['value']==rows['2023 저부하 일정 운전 반사실 연료량']['value']
    assert changed['2023 정격SFOC 전용 반사실 연료량']['value']==pytest.approx(2*rows['2023 정격SFOC 전용 반사실 연료량']['value'])
    assert changed['2023 전력 상류 포함 NOx 순대체량']['value']==pytest.approx(462204/.45*.00814-462204*.01)
    assert c['costs'][1]['value'] is None and c['costs'][2]['value'] is None
    assert s['npv_krw'] is None


@pytest.mark.parametrize('override',[{'generator_efficiency':0},{'generator_efficiency':1.1},{'fuel_density':0},{'berth_power':0},{'grid_nox':float('nan')},{'fuel_rate':-1},{'sfoc':True},{'unknown':1}])
def test_invalid_physical_values_rejected(data,override):
    with pytest.raises(ValueError):conditional(data['cases'][2],confirmed=True,overrides=override)


def test_farm_cost_reduction_is_not_fuel_mass_or_annual_payback(data):
    c=data['cases'][3]
    assert observed(c)['rows'][1]['value']==40
    assert all(r['value'] is None for r in c['parameters'])
    s=conditional(c,confirmed=True)
    assert all(r['value'] is None for r in s['rows'])
    supplied=conditional(c,confirmed=True,overrides={'baseline_l':1000,'policy_l':1100,'fuel_nox':2.4,'fuel_pm25':.1})
    assert supplied['rows'][0]['value']==pytest.approx(-.24)
    assert supplied['npv_krw'] is None
    assert all(r['source_id'] is None and r['status']=='사용자 가정' for r in supplied['parameters'])


def test_reports_replay_frozen_exports_and_keep_escaped_costs_and_gaps(data):
    for name,digest in data['audit']['exports'].items():assert sha256((BUNDLE/name).read_bytes()).hexdigest()==digest
    docs=json.loads((BUNDLE/'matched-cases.json').read_text(encoding='utf-8'))
    assert all(d['source_versions']==data['versions'] for d in docs)
    assert html_report(docs,data['sources'])+'\n'==(BUNDLE/'matched-cases.html').read_text(encoding='utf-8')
    assert csv_report(docs)==(BUNDLE/'matched-cases.csv').read_bytes()
    c=deepcopy(data['cases'][2]);c['name']='<script>bad</script>';c['gaps'][0]=' =HYPERLINK("bad")'
    d=report(c,data['versions'],include_scenario=True,confirmed=True)
    h=html_report(d,data['sources'])
    assert '<script>bad' not in h and '&lt;script&gt;' in h and '미확보' in h and 'NPV' in h
    assert "' =HYPERLINK" in csv_report(d).decode('utf-8-sig')
    assert html_report(json.loads(json.dumps(d)),data['sources'])==h


def test_companion_has_executed_checks_and_real_partial_outputs(data):
    notebook=json.loads((BUNDLE/'review.ipynb').read_text(encoding='utf-8'))
    code=[c for c in notebook['cells'] if c['cell_type']=='code']
    assert [c['execution_count'] for c in code]==[1,2,3]
    assert all(c['outputs'][0]['output_type']=='stream' for c in code)
    assert '-889' in ''.join(code[1]['outputs'][0]['text'])
    assert 'None' in ''.join(code[1]['outputs'][0]['text'])


def test_corrupt_bundle_does_not_silently_become_assumptions(tmp_path,data):
    for name in ('audit.json','cases.json','source_manifest.json','factors.json'):(tmp_path/name).write_bytes((BUNDLE/name).read_bytes())
    (tmp_path/'cases.json').write_text('{}',encoding='utf-8')
    with pytest.raises(ValueError,match='해시'):load_cases(tmp_path)


def test_ui_confirmation_service_gate_and_switch_dont_leak_assumptions():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string('from clicomap.dashboard.matched_cases import render\nrender()',default_timeout=30).run()
    app.selectbox(key='matched_case_select').set_value('nara_2019_2023').run()
    assert not app.exception and {'mc_html','mc_csv','mc_json'} <= {r.key for r in app.get('download_button')}
    app.checkbox(key='mc_scenario_nara_2019_2023').check().run()
    assert not app.exception and any('확인 전' in r.value for r in app.info)
    app.checkbox(key='mc_confirmed_nara_2019_2023').check().run()
    assert not app.exception and any('조건부 반사실' in r.value for r in app.warning)
    app.selectbox(key='matched_case_select').set_value('gangneung_2017').run()
    assert not app.exception and not any('조건부 반사실' in r.value for r in app.warning)
    app.checkbox(key='mc_scenario_gangneung_2017').check().run()
    app.checkbox(key='mc_confirmed_gangneung_2017').check().run()
    assert not app.exception and any('동일 유효' in r.value for r in app.info)
    app.checkbox(key='mc_service_gangneung_2017').check().run()
    assert not app.exception and any('조건부 반사실' in r.value for r in app.warning)
