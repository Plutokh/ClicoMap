"""Public observations, mismatched costs, native units and case switching."""
from copy import deepcopy
from hashlib import sha256
import json
import math

import pytest

from clicomap.data_access.domestic_cases import load_cases,BUNDLE,ROOT
from clicomap.planning.domestic_cases import observed,heating_bins,conditional,report
from clicomap.reporting.domestic_cases import html_report,csv_report


@pytest.fixture(scope='module')
def material(): return load_cases()


def test_four_cases_preserve_primary_and_reused_hashes(material):
    assert len(material['cases'])==4
    assert material['audit']['new_documents']==10 and material['audit']['reused_sources']==5
    assert material['audit']['same_target_complete_cost_ledgers']==0
    for r in material['sources'].values():
        path=ROOT/r['path'] if r.get('path') else ROOT/'clicomap/data/raw/domestic_policy_cases_2026-10-23'/r['name']
        if path.exists(): assert sha256(path.read_bytes()).hexdigest()==r['sha256']
    excluded=material['manifest']['exclusions']
    assert excluded[0]['source']=='heat_geumcheon_contract.html'
    assert len(material['manifest']['unavailable'])==2


def test_industry_observed_change_does_not_invent_stack_flow_or_pm25(material):
    c=material['cases'][0];r=observed(c)
    assert r['values'][0]['value']==20437
    assert r['values'][2]['value']==36007
    assert r['values'][4]['value']==-31
    assert r['values'][1]['value']==pytest.approx(7.005825398)
    assert r['actual_policy_effect_verified'] is False
    blocked=conditional(c,confirmed=True)
    assert blocked['status']=='not_calculated_missing_inputs' and len(blocked['missing'])==6
    assert all(v['value'] is None for v in c['scenario_parameters'])


def test_heat_month_sums_and_harmonic_bins_preserve_non_linear_demand(material):
    c=material['cases'][1];o=observed(c)['values']
    assert [r['value'] for r in o[:3]]==pytest.approx([5498.04,1621.61,3880])
    assert o[3]['value']==pytest.approx(7119.65/3880)
    bins=heating_bins(c)
    estimated=bins['heat']/.0036*(bins['cold_share']/bins['cold_cop']+(1-bins['cold_share'])/bins['warm_cop'])
    assert estimated==pytest.approx(o[4]['value'])
    assert estimated!=pytest.approx(5498.04/(bins['cold_share']*bins['cold_cop']+(1-bins['cold_share'])*bins['warm_cop']))
    assert o[5]['value']==pytest.approx(618.35)
    assert 3880*.4781!=pytest.approx(1532)
    blocked=conditional(c,confirmed=True)
    assert len(blocked['missing'])==3
    assert 'NOx' in ' '.join(c['gaps'])
    assert any('1532' in s for s in c['caveats']) and any('7119.65' in s for s in c['caveats'])


def test_shore_metered_mwh_is_not_engine_kwh_or_pm_benefit(material):
    c=material['cases'][2];r=observed(c)
    assert r['values'][0]['value']==885000
    assert r['values'][1]['value']==pytest.approx(411790.5)
    assert r['values'][1]['unit']=='kgCO2eq'
    assert any('대산항' in s for s in c['caveats'])
    assert any('2020.9' in s for s in c['caveats'])
    assert conditional(c,confirmed=True)['status']=='not_calculated_missing_inputs'


def test_indoor_real_classroom_not_soil_testbed_and_assumptions_need_confirmation(material):
    c=material['cases'][3];r=observed(c)
    assert c['id']=='daejeon_kindergarten_2023'
    assert [v['value'] for v in r['values']]==pytest.approx([57.42,16,254,162,207/16])
    with pytest.raises(ValueError):conditional(c)
    scenario=conditional(c,confirmed=True)
    assert scenario['values']['baseline_mean_ug_m3']>scenario['values']['policy_mean_ug_m3']
    assert scenario['status']=='conditional_user_inputs_not_observed_effect'
    volume=next(r for r in c['scenario_parameters'] if r['parameter']=='volume')
    assert volume['status']=='가정' and '높이2.6' in volume['note']
    bad=deepcopy(c);bad['scenario_parameters'][0]['unit']='L'
    with pytest.raises(ValueError):conditional(bad,confirmed=True)


def test_cost_contract_and_paid_are_separate_from_site_finance(material):
    costs=material['cases'][3]['costs']
    assert costs[0]['value_krw']==1004400
    assert costs[1]['value_krw']==9*83700==753300
    assert costs[0]['value_krw']-costs[1]['value_krw']==251100
    for c in material['cases']:
        assert all(r['target_match'] is False for r in c['costs'])
        assert observed(c)['cost_npv'] is None
    assert material['cases'][1]['costs'][1]['kind']=='지원사업 기준 상한'
    assert material['cases'][0]['costs'][0]['value_krw']==108426*1e6
    assert material['cases'][2]['costs'][0]['value_krw']==210*1e8


def test_reports_escape_preserve_gaps_and_replay_after_json_roundtrip(material):
    c=deepcopy(material['cases'][3]);c['name']='<script>bad()</script>'
    doc=report(c,material['versions'],include_scenario=True,confirmed=True)
    html=html_report(doc,material['sources'])
    assert '<script>bad()' not in html and '&lt;script&gt;' in html
    assert '천장 높이' in html and 'NPV' in html and '실제 지급 내역' in html
    again=json.loads(json.dumps(doc,ensure_ascii=False,sort_keys=True))
    assert html_report(again,material['sources'])==html
    assert csv_report(again)==csv_report(doc)
    c['gaps'][0]='  =HYPERLINK("bad")'
    assert "'  =HYPERLINK" in csv_report(report(c,material['versions'])).decode('utf-8-sig')


def test_frozen_exports_and_source_bytes_are_portable(material):
    for name,digest in material['audit']['exports'].items():
        assert sha256((BUNDLE/name).read_bytes()).hexdigest()==digest
        assert b'\r\n' not in (BUNDLE/name).read_bytes()
    docs=json.loads((BUNDLE/'domestic-cases.json').read_text(encoding='utf-8'))
    assert all(d['source_versions']==material['versions'] for d in docs)
    assert (BUNDLE/'domestic-cases.html').read_text(encoding='utf-8')==html_report(docs,material['sources'])+'\n'
    assert (BUNDLE/'domestic-cases.csv').read_bytes()==csv_report(docs)


def test_executed_companion_retains_real_outputs(material):
    payload=(BUNDLE/'review.ipynb').read_bytes()
    assert sha256(payload).hexdigest()==material['audit']['notebook_sha256']
    notebook=json.loads(payload)
    cells=[c for c in notebook['cells'] if c['cell_type']=='code']
    assert notebook['nbformat']==4 and [c['execution_count'] for c in cells]==[1,2,3]
    assert all(c['outputs'] and all(o['output_type']!='error' for o in c['outputs']) for c in cells)
    assert '885,000' in ''.join(cells[1]['outputs'][0]['text'])
    assert '현장별' in ''.join(notebook['cells'][0]['source'])


def test_corrupt_case_bundle_is_not_silently_used(tmp_path,material):
    for n in ('audit.json','cases.json','extracted.json','source_manifest.json'):
        (tmp_path/n).write_bytes((BUNDLE/n).read_bytes())
    (tmp_path/'cases.json').write_bytes(b'{}')
    with pytest.raises(ValueError,match='해시'):load_cases(tmp_path)


def test_ui_case_switching_and_conditional_gate():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string('from clicomap.dashboard.domestic_cases import render\nrender()',default_timeout=30).run()
    app.selectbox(key='domestic_case_select').set_value('daejeon_kindergarten_2023').run()
    assert not app.exception and not app.metric
    assert {'dc_html','dc_csv','dc_json'} <= {r.key for r in app.get('download_button')}
    app.checkbox(key='dc_scenario_daejeon_kindergarten_2023').check().run()
    assert not app.metric
    app.checkbox(key='dc_confirmed_daejeon_kindergarten_2023').check().run()
    assert not app.exception and len(app.metric)==6
    app.selectbox(key='domestic_case_select').set_value('gongju_house_2023_2024').run()
    assert not app.exception and not app.metric
    app.checkbox(key='dc_scenario_gongju_house_2023_2024').check().run()
    app.checkbox(key='dc_confirmed_gongju_house_2023_2024').check().run()
    assert not app.exception and not app.metric
    assert any('미확보 입력' in r.value for r in app.warning)
