"""Analytic limits, evidence boundaries and the policy review user flow."""
from copy import deepcopy
from hashlib import sha256
import json
import math

import pytest

from clicomap.data_access.policy_methods import load_methods, BUNDLE, ROOT
from clicomap.data_access.policy_research import load_research
from clicomap.planning.policy_discovery import research_plan
from clicomap.planning.policy_workspace import (PATH_MODELS, parameter_rows, calculate, cashflow,
                                               readiness, assessment)
from clicomap.reporting.policy_workspace import html_report, csv_report


def inputs(model, **values):
    rows = parameter_rows(model, True)
    for row in rows:
        if row['parameter'] in values: row['value'] = values[row['parameter']]
    return rows


def result(model, **values):
    return calculate(model, inputs(model, **values), confirmed=True)['values']


def test_stack_is_mass_identity_and_accepts_emission_increases():
    r = result('stack')
    assert r['baseline_kg'] == 9.6 and r['policy_kg'] == 4.8
    assert result('stack', policy_conc=40)['reduction_kg'] == -9.6
    assert result('stack', policy_hours=0)['policy_kg'] == 0


def test_heat_uses_heat_weighted_reciprocal_cop_and_generation_boundary():
    r = result('heat')
    assert r['baseline_fuel_gj'] == 125
    expected = (50/2+50/4)/.0036/.95
    assert r['grid_generation_kwh'] == pytest.approx(expected)
    assert r['grid_generation_kwh'] != pytest.approx(100/3/.0036/.95)
    assert r['policy_onsite_kg'] == 0
    assert r['net_accounted_reduction_kg'] == pytest.approx(12.5-expected*.0001)
    assert result('heat', grid_factor=1)['net_accounted_reduction_kg'] < 0
    assert result('heat', retained_heat=0)['grid_generation_kwh'] == 0


def test_shore_power_keeps_mechanical_electric_and_grid_units_separate():
    r = result('shore')
    assert r['baseline_auxiliary_kg'] == 12
    assert r['policy_auxiliary_kg'] == pytest.approx(2.4)
    assert r['grid_generation_kwh'] == pytest.approx(1000*.5*48*.8*.95/.9)
    no_connection = result('shore', connected=0)
    assert no_connection['grid_generation_kwh'] == 0
    assert no_connection['net_accounted_reduction_kg'] == 0
    assert result('shore', grid_factor=1)['net_accounted_reduction_kg'] < 0


def test_room_no_loss_linear_ramp_and_tiny_loss_limit():
    changes = dict(initial=10, source=300, volume=150, deposition=0, base_air=0,
                   policy_air=0, base_cadr=0, policy_cadr=0)
    r = result('indoor', **changes)
    assert r['baseline_end_ug_m3'] == pytest.approx(26)
    assert r['baseline_mean_ug_m3'] == pytest.approx(18)
    assert r['exposure_reduction_ug_h_m3'] == 0
    tiny = result('indoor', **{**changes, 'deposition':1e-12})
    assert tiny['baseline_mean_ug_m3'] == pytest.approx(18)


def test_room_exponential_decay_and_integrated_exposure():
    r = result('indoor', initial=100, outside=0, source=0, deposition=0,
               base_air=0, base_cadr=0, policy_air=0, policy_cadr=150, volume=150)
    assert r['baseline_mean_ug_m3'] == 100
    assert r['policy_end_ug_m3'] == pytest.approx(100*math.exp(-8))
    assert r['policy_mean_ug_m3'] == pytest.approx(100*(1-math.exp(-8))/8)
    assert r['exposure_reduction_ug_h_m3'] == pytest.approx(800-100*(1-math.exp(-8)))
    # More ventilation can increase PM exposure when the outside is polluted.
    assert result('indoor', initial=0, outside=100, source=0, deposition=0,
                  base_air=0, base_cadr=0, policy_air=1, policy_cadr=0)['mean_reduction_ug_m3'] < 0


@pytest.mark.parametrize('bad',[None, float('nan'),float('inf'),-1,True,'3'])
def test_values_never_silently_convert_missing_invalid_or_strings(bad):
    with pytest.raises(ValueError): calculate('shore', inputs('shore', hours=bad), confirmed=True)


@pytest.mark.parametrize('model',['stack','heat','shore','indoor'])
def test_each_model_requires_source_classification_and_boundary_confirmation(model):
    rows = parameter_rows(model)
    assert all(r['value'] is None and r['evidence']=='미확보' for r in rows)
    with pytest.raises(ValueError): calculate(model, rows, confirmed=True)
    with pytest.raises(ValueError): calculate(model, parameter_rows(model,True))
    rows = parameter_rows(model,True)
    rows[0]['source']=''
    with pytest.raises(ValueError): calculate(model, rows, confirmed=True)
    rows[0]['source']='근거'; rows[0]['unit']='임의 단위'
    with pytest.raises(ValueError): calculate(model, rows, confirmed=True)


@pytest.mark.parametrize('field',['delivery','generator_eff'])
def test_efficiency_must_be_positive_and_bounded(field):
    for bad in (0,1.01):
        with pytest.raises(ValueError): calculate('shore', inputs('shore', **{field:bad}), confirmed=True)


def flows():
    return [dict(year=i,cost_krw=c,receipts_krw=r,evidence='가정',source='가격연도·수량·단가 가정')
            for i,(c,r) in enumerate([(100,0),(20,30),(0,70)])]


def test_finance_immediate_cost_discounted_future_receipts_and_negative_npv():
    r = cashflow(flows(),.1,2026,'민간 사업')
    assert r['pv_cost_krw'] == pytest.approx(100+20/1.1)
    assert r['net_present_cashflow_krw'] == pytest.approx(-100+10/1.1+70/1.1**2)
    assert r['net_present_cashflow_krw'] < 0 and r['social_benefit_cost_ratio'] is None
    assert cashflow(flows(),0,2026,'공공 예산')['net_present_cashflow_krw'] == -20
    f=flows();f[0]['cost_krw']=None
    with pytest.raises(ValueError): cashflow(f,.1,2026,'공공 예산')
    f=flows();f[1]['year']=2
    with pytest.raises(ValueError): cashflow(f,.1,2026,'공공 예산')
    with pytest.raises(ValueError): cashflow(flows(),None,2026,'공공 예산')


def document(all_paths=False):
    c = load_research()['catalog']
    entries = c['entries'] if all_paths else [e for e in c['entries'] if e['id']=='indoor_filtration']
    plan = research_plan('실내 공기청정 검토 <script>unsafe()</script>', entries,c)
    effect = None if all_paths else dict(calculate('indoor',parameter_rows('indoor',True),confirmed=True),
                    pathway_id=entries[0]['id'],pathway_name=entries[0]['name'])
    return assessment(plan,readiness(entries),region='서울',period='8시간',pollutant='PM2.5',boundary='단일 실',
                      effect=effect,finance=cashflow(flows(),.1,2026,'민간 사업'),method_sources=load_methods()['sources'])


def test_all_47_are_reviewable_but_only_nine_have_new_mechanism_branches():
    doc = document(True)
    assert len(doc['research']['pathways'])==47 and len(PATH_MODELS)==9
    assert all(r['status']=='미확보' for r in doc['local_data'])
    assert doc['conditional_effect'] is None and doc['actual_policy_effect_verified'] is False
    html=html_report(doc)
    assert '농업기계' in html and '미확보' in html and '건강편익' in html
    assert '<script>unsafe()' not in html and '&lt;script&gt;' in html


def test_report_separates_obtained_methods_user_assumptions_and_exposure():
    doc = document()
    html = html_report(doc)
    assert '농도×체류시간 감소' in html and '실측 정책효과 미검증' in html
    assert '국내 대상 사업장·실내·항만의 관측값이나 사업 단가가 아닙니다' in html
    doc['local_data'][0]['reference']='  =HYPERLINK("bad")'
    data=csv_report(doc).decode('utf-8-sig')
    assert "'  =HYPERLINK" in data
    json.dumps(doc,allow_nan=False)
    restored=json.loads(json.dumps(doc,ensure_ascii=False,sort_keys=True))
    assert html_report(doc)==html_report(restored)
    assert csv_report(doc)==csv_report(restored)


def test_assessment_rejects_forged_calculation_and_readiness():
    doc=document()
    kwargs=dict(region='서울',period='8시간',pollutant='PM2.5',boundary='단일 실')
    effect=deepcopy(doc['conditional_effect']);effect['values']['policy_mean_ug_m3']=0
    with pytest.raises(ValueError): assessment(doc['research'],doc['local_data'],effect=effect,**kwargs)
    checks=deepcopy(doc['local_data']);checks[0]['status']='사용자 제공 관측(미검증)'
    with pytest.raises(ValueError): assessment(doc['research'],checks,**kwargs)


def test_method_manifest_lf_and_original_hashes_when_locally_available():
    m=load_methods()
    assert len(m['sources'])==5
    for name in ('source_manifest.json','audit.json'):
        assert b'\r\n' not in (BUNDLE/name).read_bytes()
    for r in m['sources']:
        p=ROOT/'clicomap/data/raw/policy_methods_2026-10-23'/r['name']
        if p.exists():
            assert p.read_bytes().startswith(b'%PDF')
            assert sha256(p.read_bytes()).hexdigest()==r['sha256']


def test_full_review_exports_match_portable_hashes_and_replay():
    audit=json.loads((BUNDLE/'audit.json').read_text(encoding='utf-8'))
    for name,expected in audit['exports'].items():
        payload=(BUNDLE/name).read_bytes()
        assert b'\r\n' not in payload
        assert sha256(payload).hexdigest()==expected
    doc=json.loads((BUNDLE/'policy-review-47.json').read_text(encoding='utf-8'))
    assert len(doc['research']['pathways'])==47 and doc['conditional_effect'] is None
    assert (BUNDLE/'policy-review-47.html').read_text(encoding='utf-8')==html_report(doc)+'\n'
    assert (BUNDLE/'policy-review-47.csv').read_bytes()==csv_report(doc)
    assert doc['source_versions']==load_methods()['versions']


def test_workspace_flow_blocks_missing_effect_and_invalidates_after_edit():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string("""
from clicomap.dashboard.policy_discovery import render
render('실내 공기청정기를 검토')
""",default_timeout=30).run()
    assert not app.exception
    for label,value in [('평가 지역·시설·실','서울 가상 교실'),('평가 시작·종료 및 시간 범위','8시간')]:
        next(x for x in app.text_input if x.label==label).set_value(value)
    next(x for x in app.text_area if x.label=='사업 대상·기준선·정책 후 조건').set_value('완전 혼합 단일 실의 같은 8시간')
    next(x for x in app.button if x.label=='자료·조건을 검토하고 보고서 만들기').click().run()
    assert not app.exception and any('정량 효과 미산출' in x.value for x in app.info)
    next(x for x in app.checkbox if x.label=='설명용 가상 예제로 입력값 채우기').check().run()
    next(x for x in app.checkbox if x.label.startswith('같은 오염물질')).check()
    next(x for x in app.button if x.label=='자료·조건을 검토하고 보고서 만들기').click().run()
    assert not app.exception and len(app.metric)==6
    assert '정책 검토 보고서 HTML' in [b.label for b in app.get('download_button')]
    next(x for x in app.checkbox if x.label.startswith('같은 오염물질')).uncheck().run()
    assert not app.metric
    assert '정책 검토 보고서 HTML' not in [b.label for b in app.get('download_button')]


def test_unsupported_path_keeps_finance_and_all_47_export_available():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string("""
from clicomap.dashboard.policy_discovery import render
render('축분 처리 사업')
""",default_timeout=30).run()
    next(x for x in app.checkbox if x.label=='이 분야의 모든 경로 검토').check().run()
    assert not app.exception and len(app.expander)>=47
    assert '정책 자료·모델 검토표 CSV' in [b.label for b in app.get('download_button')]
    assert any(x.label=='이 사업의 현금흐름도 검토' for x in app.checkbox)
    next(x for x in app.checkbox if x.label=='이 사업의 현금흐름도 검토').check().run()
    assert not app.exception
    assert any(x.label=='실질 연 할인율 (%)' and x.value is None for x in app.number_input)
