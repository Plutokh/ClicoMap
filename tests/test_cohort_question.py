"""Question answers stay scoped to the selected cohort and historical record."""
from copy import deepcopy
from datetime import date
import csv,io,json
import pytest

from clicomap.data_access.road_activity import load_bundle
from clicomap.data_access.cohort_question import source_version
from clicomap.planning.cohort_question import answer_scope,preflight
from clicomap.planning.question_requirements import TARGETS
from clicomap.planning.vehicle_cohorts import evaluate_cohorts
from clicomap.planning.documents import dumps,fingerprint
from clicomap.reporting import vehicle_cohort_report as report
from planning_support import synthetic_question_history


@pytest.fixture
def calculation():
    factors,_,versions=load_bundle()
    c=dict(id='합성 경유버스',vehicle_type='bus_large',fuel='diesel',model_month='2015-01',ambient_temperature_c=None,
        reference_total_vkt_km=1000.,policy_total_vkt_km=2000.,
        reference_speed_bins=[dict(speed_kmh=30.,vkt_share=1.)],policy_speed_bins=[dict(speed_kmh=35.,vkt_share=1.)],
        device_reduction_fraction={'NOx':0.,'PM2.5':0.},device_basis='합성: 장치 없음',activity_basis='합성 주행',assumption_note='합성 정책')
    result=evaluate_cohorts([c],factors['factors'],inventory_year=2025,assumptions_confirmed=True)
    context=dict(label='<script>합성</script>',region='11680',start='2025-01-21',days=2,count=10,model='2015-01',policy_km=100.,km=50.,note='합성')
    return result,context,versions,factors['factors']


def freeze(calculation,history=None,targets=None):
    source=source_version();source.pop('overview',None)  # Continue testing the original coverage-only reader.
    return report.freeze(*calculation,requested_targets=list(TARGETS) if targets is None else targets,
        historical_context=history,answer_scope_source=source)


def rehash(doc):
    doc['content_hash']=fingerprint({k:v for k,v in doc.items() if k not in ('content_hash','schema_version','application')})


def test_signed_conditional_tailpipe_and_missing_cost_health_investment(calculation):
    result,context,*_=calculation;before=deepcopy(calculation)
    scope=answer_scope(result,context,list(TARGETS));rows={r['target']:r for r in scope['items']}
    assert rows['emissions']['status']=='conditional' and '음수 차이는 배출 증가' in rows['emissions']['boundary']
    assert result['totals']['PM2.5']['reduction_kg']<0 and 'PM2.5:' in rows['emissions']['finding']
    assert all(rows[k]['status']=='missing' for k in ('observations','ambient_pm25','public_cost','health','investment'))
    assert '미확보는 0' in rows['public_cost']['finding'] and 'µg/m³' in rows['ambient_pm25']['finding']
    assert scope['history_scope_match'] is None and scope['history_content_hash'] is None
    assert calculation==before


@pytest.mark.parametrize('valid,status',[(2,'available'),(1,'partial'),(0,'missing')])
def test_matching_history_reports_only_urban_background(calculation,valid,status):
    result,context,*_=calculation
    h=synthetic_question_history(start='2025-01-21',days=2,valid_days=valid)
    scope=answer_scope(result,context,['observations','health'],h)
    assert scope['items'][0]['status']==status and all(scope['history_scope_match'].values())
    assert '차량군의 배출' in scope['items'][0]['boundary'] and scope['items'][1]['status']=='missing'
    assert scope['history_content_hash']==h['content_hash']


@pytest.mark.parametrize('change',[dict(region='11110'),dict(start='2025-01-20'),dict(days=3)])
def test_each_scope_mismatch_is_separate_context(calculation,change):
    result,context,*_=calculation
    h=synthetic_question_history(**(dict(start='2025-01-21',days=2)|change))
    scope=answer_scope(result,context,['observations'],h)
    assert scope['items'][0]['status']=='context_only'
    assert list(scope['history_scope_match'].values()).count(False)==1
    assert '별도 참고 맥락' in scope['items'][0]['boundary']


def test_preflight_zero_inputs_are_not_missing_and_does_not_claim_factor_support(calculation):
    _,context,*_=calculation;context.update(km=0.,policy_km=0.)
    scope=preflight(context,['emissions','public_cost'])
    assert scope['items'][0]['status']=='needs_inputs' and '아직 결과가 산출된 상태가 아닙니다' in scope['items'][0]['finding']
    assert scope['items'][1]['status']=='missing'
    context['start']=None;context['model']=''
    assert '시행 시작일, 제작연월' in preflight(context,['emissions'])['items'][0]['finding']
    context.update(basis='도로 관측자료로 조건부 환산',policy_total=0.,count=None,policy_km=None)
    finding=preflight(context,['emissions'])['items'][0]['finding']
    assert '차량군 대수' not in finding and '정책 총 VKT' not in finding


def test_portable_report_full_history_escaping_and_csv_columns(calculation):
    h=synthetic_question_history(start='2025-01-21',days=2)
    doc=freeze(calculation,h);before=deepcopy((calculation,h))
    portable=json.loads(dumps(doc));report.checked(portable)
    assert doc['answer_scope']==portable['answer_scope'] and portable['historical_context']==h
    html=report.report_html(doc);assert html==report.report_html(portable)
    assert '<script>합성</script>' not in html and '&lt;script&gt;합성&lt;/script&gt;' in html
    assert '선택한 과거 관측·시계열 원장' in html and '지역·기간이 일치' in html
    assert '2025-01-21' in html and h['content_hash'] in html
    rows=list(csv.reader(io.StringIO(report.results_csv(doc).decode('utf-8-sig'))))
    assert len({len(row) for row in rows})==1 and len(rows)==1+2+len(TARGETS)
    assert rows[0][-7:]==['행유형','요청항목','현재상태','확인내용','적용범위','더필요한자료','관측기록해시']
    assert all(row[-1]==h['content_hash'] for row in rows[3:])
    assert '비용 · 미산출' in report.summary(doc)
    assert (calculation,h)==before


@pytest.mark.parametrize('fault',['coverage','missing_scope','history','totals','source'])
def test_rehashed_inconsistent_record_still_rejected(calculation,fault):
    doc=freeze(calculation,synthetic_question_history(start='2025-01-21',days=2))
    if fault=='coverage':doc['answer_scope']['items'][-1]['status']='conditional'
    elif fault=='missing_scope':doc.pop('answer_scope')
    elif fault=='history':doc['historical_context']['daily'][0]['pm25']=999.
    elif fault=='source':doc['answer_scope_source']['code_sha256'].pop(next(iter(doc['answer_scope_source']['code_sha256'])))
    else:
        doc['result']['totals']['NOx']['reference_kg']+=1
        doc['answer_scope']=answer_scope(doc['result'],doc['context'],list(TARGETS),doc['historical_context'])
    rehash(doc)
    with pytest.raises(ValueError):report.checked(doc)


def test_legacy_records_keep_old_shape_and_no_coverage_inference(calculation):
    doc=report.freeze(*calculation)
    assert set(doc)=={'schema_version','application','content_hash','result','context','versions','factors'}
    assert '요청한 결과와 현재 답변 범위' not in report.report_html(doc)
    assert '행유형' not in report.results_csv(doc).decode('utf-8-sig')
    with pytest.raises(ValueError):report.freeze(*calculation,historical_context=synthetic_question_history())


@pytest.mark.parametrize('bad',[[],['health','health'],['unknown']])
def test_bad_targets_rejected(calculation,bad):
    with pytest.raises(ValueError):freeze(calculation,targets=bad)


def test_ui_target_history_and_producer_changes_hide_previous_downloads(monkeypatch):
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string('''import streamlit as st
import pandas as pd
from planning_support import synthetic_question_history
from clicomap.dashboard.vehicle_cohorts import render
from clicomap.dashboard.question_requirements import select_targets
q='과거 관측과 배출·비용·건강·투자 검토'
targets=select_targets(q,'vehicle_cohort_scenario')
if 'selected_history' not in st.session_state:
    st.session_state['selected_history']=synthetic_question_history(start='2025-01-21',days=2)
geo=pd.DataFrame(dict(sgg_code=['11680'],sido_name=['서울특별시'],sgg_short_name=['강남구']))
if targets:render({'text':q,'fields':{'region':'11680','start':'2025-01-21','days':2}},geo,
    requested_targets=targets,historical_context=st.session_state['selected_history'])
''',default_timeout=30).run()
    assert not app.exception
    app.selectbox(key='vc_profile').set_value(('bus_large','diesel')).run()
    app.number_input(key='vc_count').set_value(10);app.text_input(key='vc_model').set_value('2015-01')
    for k,v in [('km',50.),('policy_km',100.),('ref_speed1',30.),('ref_share',100.),('pol_speed1',35.),('pol_share',100.)]:app.number_input(key='vc_'+k).set_value(v)
    app.text_input(key='vc_device_note').set_value('합성 장치 없음');app.text_area(key='vc_note').set_value('합성 조건')
    app.checkbox(key='vc_confirmed').check()
    next(b for b in app.button if b.label=='차량군 주행·배출계수로 계산').click().run()
    assert not app.exception and not app.error
    saved=deepcopy(app.session_state['vc_record'])
    assert all(saved['answer_scope']['history_scope_match'].values()) and saved['historical_context']['request']['days']==2
    assert {'vc_html','vc_csv','vc_json'}<={b.key for b in app.get('download_button')}
    app.multiselect[0].set_value(['health']).run()
    assert 'vc_json' not in {b.key for b in app.get('download_button')}
    app.multiselect[0].set_value(saved['answer_scope']['requested_targets']).run()
    assert 'vc_json' in {b.key for b in app.get('download_button')}
    app.session_state['selected_history']=synthetic_question_history(start='2025-01-20',days=2)
    app.run();assert 'vc_json' not in {b.key for b in app.get('download_button')}
    next(b for b in app.button if b.label=='차량군 주행·배출계수로 계산').click().run()
    assert not app.exception and app.session_state['vc_record']['answer_scope']['items'][0]['status']=='context_only'
    import clicomap.data_access.cohort_question as producer
    changed=producer.source_version();changed['code_sha256'][next(iter(changed['code_sha256']))]='f'*64
    monkeypatch.setattr(producer,'source_version',lambda:deepcopy(changed))
    app.run();assert not app.exception and 'vc_json' not in {b.key for b in app.get('download_button')}
    app.multiselect[0].set_value([]).run()
    assert not app.get('download_button')


def test_history_is_validated_even_if_not_requested_and_source_version_is_strict(calculation):
    h=synthetic_question_history();h['daily'][0]['pm25']=999.
    with pytest.raises(ValueError):answer_scope(calculation[0],calculation[1],['health'],h)
    from clicomap.planning.cohort_question import validate_source,CODE
    source=source_version();assert set(source['code_sha256'])==set(CODE)
    source['contract_version']=True
    with pytest.raises(ValueError):validate_source(source)


def test_no_history_report_is_portable_and_never_implies_zero_cost(calculation):
    doc=freeze(calculation,targets=['public_cost','health'])
    assert 'historical_context' not in doc
    assert report.checked(json.loads(dumps(doc)))==doc['result']
    assert '비용 · 미산출' in report.summary(doc) and '미확보는 0이 아닙니다' in report.report_html(doc)
    assert len(list(csv.reader(io.StringIO(report.results_csv(doc).decode('utf-8-sig')))))==5


def test_real_2025_transfer_remains_explicit_at_front_of_new_question_summary(calculation):
    from clicomap.data_access.vehicle_activity import load_activity
    from clicomap.planning.vehicle_activity import reference
    _,context,versions,factors=calculation
    ref=reference(load_activity('11680'),region='11680',vehicle_type='bus_large',fuel='diesel',use='사업용',
        count=10,evaluation_start=context['start'],evaluation_days=2,confirmed=True)
    c=deepcopy(calculation[0]['cohorts'][0]);c['reference_total_vkt_km']=ref['reference_total_vkt_km']
    c['activity_reference_provenance']=ref['provenance'];c['activity_basis']=ref['basis']
    result=evaluate_cohorts([c],factors,inventory_year=2025,assumptions_confirmed=True)
    doc=freeze((result,context,versions,factors),targets=['emissions','public_cost'])
    text=report.summary(doc)
    assert '2025년 시도 측정치 요약' in text and '연식별 현장 관측이 아닙니다' in text
    assert text.index('2025년 시도')<text.index('정책의 배출 감축량')
    rows=list(csv.reader(io.StringIO(report.results_csv(doc).decode('utf-8-sig'))))
    assert len({len(r) for r in rows})==1 and rows[0][-8]=='원문 연간총량 제공'
    report.checked(json.loads(dumps(doc)))
