from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.dashboard.analysis_record_compare import _forecast_result_rows
from clicomap.dashboard.conversation_history import HistoryStore, new_id
from clicomap.reporting.forecast_record_audit import columns, compare, evidence_rows, setting_rows, summary


RESOURCES=dict(regions=[dict(code='31140',name='울산광역시 남구'),dict(code='26440',name='부산광역시 강서구')])
ORIGINAL='울산 남구 2025년 3월 PM2.5 35 초과를 점예측으로 경보하는 경우 미탐과 오탐을 보여줘.'
CHANGE='지역과 기간은 그대로 두고 경보 농도 기준은 50 초과로 바꿔줘.'
PREFIX='울산 남구입니다. 2025년 예보 검토 결과를 지난 분석에서 다시 보고 있습니다. '
OPEN=PREFIX+'이전 저장 분석과 새로 기준을 바꾼 분석을 같이 비교해 주세요.'
PRESERVE='이전 결과의 파일은 수정하지 말아주세요.'
THRESHOLD='지역과 날짜는 그대로 두고 기준 35 초과만 50 초과로 바꿨는지 확인하고 싶어요?'
STRICT='예보 공개 시점과 자료 버전이 같은 경우만 결과를 비교하고 싶어요.'
CONDITIONS='같은 지표라도 계산 조건이 다르면 표에 표시해주세요.'
FILES='파일 지문만 기준으로 비교해줘.'


def talk(*questions,state=None,**options):
    for question in questions:
        state=respond(state,question,RESOURCES,today='2026-11-19',**options)
    return state


@pytest.fixture(scope='module')
def records():
    base=talk(ORIGINAL)
    return base,talk(CHANGE,state=base)


def test_natural_followups_choose_history_without_changing_original_result(records):
    base,later=records
    before=deepcopy(later)
    ready=talk(OPEN,PRESERVE,THRESHOLD,CONDITIONS,state=later)
    assert ready['view_request']=='기록 비교'
    assert ready['history_compare']['thresholds']==[[35,'초과'],[50,'초과']]
    assert ready['history_compare']['year']==2025
    assert ready['result']==before['result'] and ready['history']==before['history'] and later==before
    assert talk(PREFIX+CONDITIONS)['view_request']=='기록 비교'
    strict=talk(STRICT,state=ready)
    assert strict['history_compare']['strict'] is True
    assert talk(FILES,state=strict)['history_compare']['strict'] is False
    fresh=talk('새 질문. 부산 강서구 2026년 3월 5일 대상일의 PM2.5 전망과 실제 관측을 보여줘.',state=strict)
    assert fresh['result']['kind']=='forecast' and 'history_compare' not in fresh


def test_archive_counts_do_not_infer_operational_matches(records):
    left,right=(state['result'] for state in records)
    args=talk(PREFIX+THRESHOLD)['history_compare']
    report=compare(left,right,args)
    assert report['shared']==report['common']==31
    assert report['matched_files']==report['files']==8
    assert report['changes']==['농도 기준'] and report['threshold_only'] and report['threshold_match']
    assert '요청한 농도 기준만 달라졌습니다' in summary(report)
    assert next(row for row in setting_rows(report) if row['조건']=='농도 기준')['대안']=='50 µg/m³ 초과'
    chosen=_forecast_result_rows(left,right,report)
    assert next(row for row in chosen if row['항목']=='조건 미탐')['변경']=='계산 조건 다름 · 각각의 저장값'
    strict=compare(left,right,{**args,'strict':True})
    assert strict['strict_matches']==0 and '점수 비교를 보류' in summary(strict)
    assert evidence_rows(strict)[3]['판정']=='미확인'
    assert columns(strict)[0][3].expression=='35 µg/m³ 초과 → 50 µg/m³ 초과'
    assert columns(strict)[1][-1].expression=='0 / 공통 지역·일 31개'
    other=deepcopy(right)
    other['document']['lineage']['source_hashes']['pm-daily.parquet']='f'*64
    assert compare(left,other)['matched_files']==7 and not compare(left,other)['comparable']
    assert not compare(left,right,dict(year=2026))['matches_request']


def test_strict_count_distinguishes_calendar_dates_from_region_days(records):
    base,alternative=(deepcopy(state['result']) for state in records)
    for result in (base,alternative):
        doc=result['document']
        doc['region']='SIX_CASES';doc['region_name']='검토 지역 합계'
        doc['daily'].append(dict(doc['daily'][0],region='26440'))
    report=compare(base,alternative,dict(strict=True))
    assert report['common_dates']==31 and report['common']==32
    assert '31일(32개 지역·일)' in summary(report)


def test_old_frozen_record_loads_for_comparison_after_archive_revision(records,monkeypatch):
    from clicomap.assistant import conversation_models

    base,_=records
    store=HistoryStore()
    owner,thread=new_id(),new_id()
    store.save(owner,thread,base,{},base['messages'])
    metadata=store.analyses(owner)[0]
    def missing_archive(result):
        raise ValueError('이전 원자료가 교체됐습니다')
    monkeypatch.setattr(conversation_models,'validate_result',missing_archive)
    with pytest.raises(ValueError,match='교체'):
        store.load(owner,metadata['id'],analysis=True)
    assert store.load_saved_result(owner,metadata['id'])==base['result']
    with pytest.raises(ValueError):
        store.load_saved_result(new_id(),metadata['id'])


def test_groq_only_sees_current_record_selection_inputs(records,monkeypatch):
    from clicomap.assistant import source_selection

    inspected=[]
    def approve(text,items,instructions,config):
        assert all(item['quote'] in text for item in items)
        assert all('document' not in item and 'seal' not in item for item in items)
        inspected.append([item['key'] for item in items])
        return items
    monkeypatch.setattr(source_selection,'select',approve)
    state=talk(OPEN,THRESHOLD,STRICT,state=records[1],use_llm=True,config=object())
    assert inspected==[['region','year'],['thresholds'],['strict']]
    assert applied_ai_inputs(state)==1 and state['result']==records[1]['result']


def test_selected_forecast_records_have_a_read_only_model_proof(records,monkeypatch):
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(RESOURCES,[]))
    monkeypatch.setattr(ui,'browser_profile',lambda:None)
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=40).run()
    store=app.session_state['cw_history_store']
    owner=app.session_state['cw_history_owner']
    store.save(owner,new_id(),records[1],{},records[1]['messages'])
    saved=store.analyses(owner)
    first=next(row for row in saved if row['revision']==records[0]['revision'])
    second=next(row for row in saved if row['revision']==records[1]['revision'])

    app.chat_input(key='cw_message').set_value(PREFIX+THRESHOLD).run()
    app.selectbox(key='cw_compare_base').select(first['id']).run()
    app.selectbox(key='cw_compare_alternative').select(second['id']).run()
    app.chat_input(key='cw_message').set_value(STRICT).run()
    assert not app.exception and app.session_state['cw_view']=='기록 비교'
    assert app.selectbox(key='cw_compare_base').value==first['id']
    assert app.selectbox(key='cw_compare_alternative').value==second['id']
    assert [tab.label for tab in app.tabs]==['자료 일치','계산 조건','저장 결과','파일 지문']
    assert any('점수 비교를 보류' in element.value for element in app.caption)
    assert not any('조건 미탐' in str(frame.value) for frame in app.dataframe)
    app.button(key='cw_compare_proof').click().run()
    assert app.session_state['cw_view']=='모형 구현'
    proof=next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert '0 / 공통 지역·일 31개' in proof and '8 ÷ 8개' in proof
    app.button(key='cw_audit_return').click().run()
    assert app.selectbox(key='cw_compare_base').value==first['id']
    assert store.analyses(owner)==saved
