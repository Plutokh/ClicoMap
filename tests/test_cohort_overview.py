from copy import deepcopy
from datetime import date
import json
import pytest
from clicomap.data_access.road_activity import load_bundle
from clicomap.data_access.cohort_question import source_version
from clicomap.planning.vehicle_cohorts import evaluate_cohorts
from clicomap.planning.question_requirements import TARGETS
from clicomap.planning.documents import dumps,fingerprint
from clicomap.planning.cohort_overview import build,validate_source,preflight_lines
from clicomap.planning.cohort_question import preflight
from clicomap.reporting import vehicle_cohort_report as report
from planning_support import synthetic_question_history


@pytest.fixture
def materials():
    factors,_,versions=load_bundle()
    c=dict(id='합성 버스',vehicle_type='bus_large',fuel='diesel',model_month='2015-01',ambient_temperature_c=None,
        reference_total_vkt_km=1000.,policy_total_vkt_km=2000.,
        reference_speed_bins=[dict(speed_kmh=30.,vkt_share=1.)],policy_speed_bins=[dict(speed_kmh=35.,vkt_share=1.)],
        device_reduction_fraction={'NOx':0.,'PM2.5':0.},device_basis='합성 장치 없음',activity_basis='합성 주행',assumption_note='합성 정책')
    r=evaluate_cohorts([c],factors['factors'],inventory_year=2025,assumptions_confirmed=True)
    context=dict(label='<script>합성</script>',region='11680',start='2025-01-21',days=2,count=10,model='2015-01',km=50.,policy_km=100.,note='합성')
    return r,context,versions,factors['factors']


def make(materials,history=None,targets=None):
    return report.freeze(*materials,requested_targets=list(TARGETS) if targets is None else targets,
        historical_context=history,answer_scope_source=source_version())


def test_brief_preserves_signed_masses_and_missing_outputs_without_repeating_detail(materials):
    before=deepcopy(materials);doc=make(materials,synthetic_question_history(start='2025-01-21',days=2))
    short=report.summary(doc);assert 'PM2.5' in short and '증가' in short
    assert '미산출: 정책 대기 PM2.5·비용·건강편익·투자성' in short
    assert '2/2일' in short and '지역·기간 일치' in short and '도시대기 배경' in short
    assert '주행·속도는 입력한 근거·가정' in short and len(short)<650
    assert not any(item in short for item in doc['answer_scope']['items'][-1]['required_evidence'])
    assert materials==before


@pytest.mark.parametrize('valid,phrase',[(1,'유효일 부분평균'),(0,'평균 미산출')])
def test_partial_or_missing_history_is_not_a_complete_mean(materials,valid,phrase):
    doc=make(materials,synthetic_question_history(start='2025-01-21',days=2,valid_days=valid),['observations'])
    short=report.summary(doc);assert phrase in short and f'{valid}/2일' in short
    assert '정책의 배출 감축량:' not in short


def test_mismatch_first_answer_keeps_actual_observation_period(materials):
    h=synthetic_question_history(region='11110',start='2025-01-20',days=3)
    short=report.summary(make(materials,h,['observations','health']))
    assert '별도 참고: 합성 지역 2025-01-20~2025-01-22' in short
    assert '지역·기간 일치' not in short and '미산출: 건강편익' in short


def test_missing_history_and_health_only_do_not_emit_unrequested_mass(materials):
    no_history=make(materials,targets=['observations','public_cost'])
    assert '아직 연결한 조회가 없습니다' in report.summary(no_history)
    doc=make(materials,targets=['health']);short=report.summary(doc)
    assert '미산출: 건강편익' in short and '정책의 배출 감축량:' not in short and 'kg' not in short


def test_new_html_collapses_full_evidence_and_preserves_every_detail(materials):
    doc=make(materials,synthetic_question_history(start='2025-01-21',days=2))
    portable=json.loads(dumps(doc));report.checked(portable)
    assert report.summary(doc)==report.summary(portable)
    html=report.report_html(doc)
    assert '<details><summary>요청 항목별 답변·관측 근거</summary>' in html
    assert '<details open' not in html and '선택한 과거 관측·시계열 원장' in html
    assert '&lt;script&gt;합성&lt;/script&gt;' in html and '<script>합성</script>' not in html
    assert all(item in html for row in doc['answer_scope']['items'] for item in row['required_evidence'])
    assert report.report_html(doc)==report.report_html(portable) and report.results_csv(doc)==report.results_csv(portable)


@pytest.mark.parametrize('fault',['prose','status','hash','missing_overview','source'])
def test_rehashed_overview_changes_cannot_hide_or_overstate_evidence(materials,fault):
    doc=make(materials)
    if fault=='prose':doc['answer_overview']['paragraphs']=['정책 건강효과 검증 완료']
    elif fault=='status':doc['answer_overview']['requested_statuses'][-1]['status']='conditional'
    elif fault=='hash':doc['answer_overview']['scope_hash']='a'*64
    elif fault=='missing_overview':doc.pop('answer_overview')
    else:doc['answer_scope_source']['overview']['code_sha256']={}
    doc['content_hash']=fingerprint({k:v for k,v in doc.items() if k not in ('content_hash','schema_version','application')})
    with pytest.raises(ValueError):report.checked(doc)


def test_legacy_coverage_has_no_retroactive_overview_and_new_source_is_strict(materials):
    source=source_version();overview=source.pop('overview');validate_source(overview)
    legacy=report.freeze(*materials,requested_targets=['health'],answer_scope_source=source)
    assert 'answer_overview' not in legacy and '건강편익 · 미산출' in report.summary(legacy)
    assert '<summary>요청 항목별 답변·관측 근거</summary>' not in report.report_html(legacy)
    overview['version']=True
    with pytest.raises(ValueError):validate_source(overview)
    doc=make(materials,synthetic_question_history(start='2025-01-21',days=2))
    with pytest.raises(ValueError):build(doc['result'],doc['context'],doc['answer_scope'],None)


def test_zero_is_reported_as_no_change_and_preflight_keeps_missing_cost(materials):
    r,context,versions,factors=deepcopy(materials)
    c=r['cohorts'][0];c['policy_total_vkt_km']=c['reference_total_vkt_km'];c['policy_speed_bins']=deepcopy(c['reference_speed_bins'])
    r=evaluate_cohorts([c],factors,inventory_year=2025,assumptions_confirmed=True)
    doc=make((r,context,versions,factors),targets=['emissions'])
    assert report.summary(doc).count('0 kg 변화 없음')==2
    lines=preflight_lines(preflight(context,list(TARGETS)))
    assert any('배출 감축량' in line for line in lines) and any('비용·건강편익·투자성' in line for line in lines)


def test_real_2025_proxy_remains_explicit_and_unchanged_under_short_presentation(materials):
    from clicomap.data_access.vehicle_activity import load_activity
    from clicomap.planning.vehicle_activity import reference
    r,context,versions,factors=deepcopy(materials)
    ref=reference(load_activity('11680'),region='11680',vehicle_type='bus_large',fuel='diesel',use='사업용',count=10,
        evaluation_start=context['start'],evaluation_days=2,confirmed=True)
    c=r['cohorts'][0];c['reference_total_vkt_km']=ref['reference_total_vkt_km'];c['activity_reference_provenance']=ref['provenance']
    c['activity_basis']=ref['basis'];r=evaluate_cohorts([c],factors,inventory_year=2025,assumptions_confirmed=True)
    doc=make((r,context,versions,factors),targets=['emissions']);short=report.summary(doc)
    assert '2025년 시도 측정치 요약' in short and '2024년까지와 산출방식' in short and '연식별 현장 관측이 아닙니다' in short
    assert doc['result']==r


def test_ui_brief_and_full_evidence_start_collapsed():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string('''import pandas as pd
from clicomap.dashboard.vehicle_cohorts import render
geo=pd.DataFrame(dict(sgg_code=['11680'],sido_name=['서울특별시'],sgg_short_name=['강남구']))
render({'text':'비용과 건강','fields':{'region':'11680','start':'2025-01-21','days':2}},geo,requested_targets=['emissions','public_cost','health'])
''',default_timeout=30).run()
    assert not app.exception and not next(e for e in app.expander if e.label=='계산 전 요청 항목·입력 확인').proto.expanded
    app.selectbox(key='vc_profile').set_value(('bus_large','diesel')).run()
    app.number_input(key='vc_count').set_value(10);app.text_input(key='vc_model').set_value('2015-01')
    for k,v in [('km',50.),('policy_km',100.),('ref_speed1',30.),('ref_share',100.),('pol_speed1',35.),('pol_share',100.)]:app.number_input(key='vc_'+k).set_value(v)
    app.text_input(key='vc_device_note').set_value('합성 장치 없음');app.text_area(key='vc_note').set_value('합성 조건')
    app.checkbox(key='vc_confirmed').check();next(b for b in app.button if b.label=='차량군 주행·배출계수로 계산').click().run()
    assert not app.exception and not app.error
    assert not next(e for e in app.expander if e.label=='요청 항목별 답변·관측 근거').proto.expanded
    assert 'vc_json' in {b.key for b in app.get('download_button')}


def test_mixed_fleet_proxy_is_not_described_as_all_fleet_observation(materials):
    from clicomap.data_access.vehicle_activity import load_activity
    from clicomap.planning.vehicle_activity import reference
    r,context,versions,factors=deepcopy(materials)
    ref=reference(load_activity('11680'),region='11680',vehicle_type='bus_large',fuel='diesel',use='사업용',count=10,
        evaluation_start=context['start'],evaluation_days=2,confirmed=True)
    proxy=deepcopy(r['cohorts'][0]);proxy['id']='대용 버스';proxy['reference_total_vkt_km']=ref['reference_total_vkt_km']
    proxy['activity_reference_provenance']=ref['provenance'];proxy['activity_basis']=ref['basis']
    r=evaluate_cohorts([proxy,*r['cohorts']],factors,inventory_year=2025,assumptions_confirmed=True)
    text=report.summary(make((r,context,versions,factors),targets=['emissions']))
    assert '1/2개 차량군: 2025년 시도' in text and '그 밖의 차량군 주행·속도는 입력 근거·가정' in text
