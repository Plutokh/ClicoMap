from copy import deepcopy
import json

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.assurance import status
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_parse import llm_patch
from clicomap.assistant.extraction_grounding import capture_audit
from clicomap.assistant.forecast_conversation import RESUME
from portfolio_support import resources


@pytest.mark.parametrize('text,key,value,quote',[
    ('서울 강남구 이틀 차량 규제 비용을 비교해줘','start','2099-01-01','이틀'),
    ('서울 강남구 예산 5억원으로 정책을 검토해줘','objective','min_cost','예산 5억원'),
    ('서울 강남구 예산 5억원으로 정책을 검토해줘','group','long','예산 5억원'),
])
def test_literal_quote_does_not_prove_an_unrelated_date_or_category(monkeypatch,text,key,value,quote):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',lambda *a,**k:dict(route='comparison',updates=[dict(key=key,value=value,quote=quote)]))
    with capture_audit() as audit:
        with pytest.raises(ValueError,match='날짜·범주'):llm_patch(text,{},resources()['regions'],object())
    assert audit[-1]['status']=='rejected'


def test_unconfirmed_ai_date_cannot_reach_calculation(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',lambda *a,**k:dict(route='portfolio',updates=[dict(key='start',value='2099-01-01',quote='3년간')]))
    s=respond(None,'서울 강남구 예산 5억원으로 3년간 NOx 감축 정책 조합을 비교해줘',resources(),today='2026-11-04',use_llm=True,config=object())
    assert not s['result'] and s['pending_recheck']['keys']==['start']
    assert s['fields'].get('start')!='2099-01-01'
    assert s['extraction']['proposals'][-1]['status']=='rejected'


def test_grounded_dates_and_objectives_still_admitted(monkeypatch):
    text='2027-01-01부터 최소 비용으로 정책을 비교해줘'
    monkeypatch.setattr('clicomap.assistant.provider.request_json',lambda *a,**k:dict(route='comparison',updates=[
        dict(key='start',value='2027-01-01',quote='2027-01-01'),dict(key='objective',value='min_cost',quote='최소 비용')]))
    _,fields=llm_patch(text,{},resources()['regions'],object())
    assert fields==dict(start='2027-01-01',objective='min_cost')


def test_status_replays_actual_result_and_rejects_tampering_without_echoing_secrets():
    s=respond(None,'서울 강남구 2026-04-30 PM2.5 예상 범위는?',resources(),today='2026-11-04')
    s['api_key']='do-not-echo';s['extraction']={'api_key':'do-not-echo'}
    facts=status(s)
    assert facts['결과검증']=='현재 기록의 재현 검사 통과'
    assert facts['수치계산모델']=='기존 중심 예측 + Timestral 결합 범위 · 과거 재현'
    assert len(facts['재현입력식별'])==16 and facts['계산기록식별']==s['result']['seal'][:16]
    assert 'do-not-echo' not in json.dumps(facts)
    broken=deepcopy(s);broken['result']['metrics'][0]['value']+=1
    rejected=status(broken)
    assert rejected['결과검증']=='결과 재현 확인 실패 · 사용 보류'
    assert rejected['수치계산모델']=='검증 보류' and rejected['계산기록식별']=='없음'


def test_forecast_status_does_not_claim_previous_policy_ai_proposals_were_this_turn():
    s=respond(None,'서울 강남구 예산 5억원으로 3년간 NOx 정책 조합을 비교해줘',resources(),today='2026-11-04')
    original=dict(interpreter='compatible_llm',proposals=[dict(status='accepted',key='years',value=3)],conflicts=[])
    s['extraction']=deepcopy(original)
    s=respond(s,'그럼 내일 초미세먼지 농도는?',resources(),today='2026-11-04')
    assert status(s)['AI제안검증통과']==0
    s=respond(s,RESUME,resources(),today='2026-11-04')
    assert s['extraction']==original and status(s)['AI제안검증통과']==1


def test_assurance_workspace_discloses_scope_and_current_check(monkeypatch):
    from clicomap.dashboard import conversation_workspace as ui
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()').run(timeout=30)
    app.segmented_control(key='cw_view').set_value('모형 검증').run(timeout=30)
    assert not app.exception and len(app.chat_input)==1
    assert any('보장은 하지 않습니다' in w.value for w in app.warning)
    assert any('실행 코드·도구 호출' in m.value for m in app.markdown)
    workflow=next(tab for tab in app.tabs if tab.label=='작동 흐름')
    assert len(workflow.dataframe[0].value)==4
    assert app.tabs[0].label=='채택 모형'
    assert app.tabs[0].metric[1].value=='85.3%'
    cases=next(tab for tab in app.tabs if tab.label=='공개 사례')
    assert cases.selectbox[0].value['id']=='seoul_green_zone'
    research=next(tab for tab in app.tabs if tab.label=='연구 비교')
    assert not research.dataframe
