"""Real extraction flows retain bounded, portable source-to-input history."""
from copy import deepcopy
import json

import pytest

from clicomap.assistant import interpretation,provider
from clicomap.assistant.conversation import new_state,respond
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.planning.documents import fingerprint
from clicomap.planning.municipal_context import unavailable
from clicomap.reporting.municipal_brief import create as create_review,exports,validate as validate_review
from portfolio_support import resources


TODAY='2026-10-28'
SECRET='sk-synthetic-journey-secret-not-a-live-key'
CONFIG=provider.connection('https://no-network-journey.invalid/v1','synthetic-journey-model',SECRET)
Q='서울 강남구에서 예산 1억 5천만원으로3년 어떤 정책이 NOx를 가장 많이 줄여? 버스3대 보일러60대까지 가능. 하루에80km씩 운행해'


def propose(monkeypatch,updates):
    calls=[]
    def request(*args,**kwargs):
        calls.append(True)
        return dict(route='portfolio',updates=deepcopy(updates))
    monkeypatch.setattr(provider,'request_json',request)
    return calls


def start(monkeypatch,*,question=Q,updates=None):
    updates=updates if updates is not None else [dict(key='budget_million',value=150,quote='예산 1억 5천만원'),dict(key='daily_km',value=80,quote='하루에80km씩')]
    calls=propose(monkeypatch,updates);r=resources()
    state=respond(new_state(),question,r,today=TODAY,use_llm=True,config=CONFIG)
    assert calls==[True] and not state['result'] and CONFIRM in state['clarification']['choices']
    state=respond(state,CONFIRM,r,today=TODAY)
    assert state['result'],state['clarification']
    return state,r


def lineage(state):
    trace=interpretation.create(state['result'],state['extraction'])
    assert interpretation.validate(trace,state['result'])==trace
    return trace


def reseal(value):
    value.pop('seal',None);value['seal']=fingerprint(value)
    return value


def test_initial_ai_quotes_survive_local_confirmation_and_purpose_followup(monkeypatch):
    state,r=start(monkeypatch)
    assert state['extraction']['interpreter']=='local'
    trace=lineage(state)
    assert len(trace['steps'])==2 and trace['steps'][0]['interpreter']=='compatible_llm'
    assert trace['steps'][0]['proposals'][0]['quote']=='예산 1억 5천만원'
    assert trace['steps'][0]['ai_updates']['budget_million']==150
    budget=next(row for row in trace['rows'] if row['항목']=='총지출 예산')
    assert budget['계산전달값']==150_000_000 and budget['입력근거']=='앞선 대화의 AI·문장 대조 일치'
    state=respond(state,'감축량만 정확히 보여줘',r,today=TODAY)
    trace=lineage(state)
    assert len(trace['steps'])==3 and trace['steps'][0]['message']==Q
    assert trace['calculation_request']['budget_krw']==150_000_000
    assert trace['input_fields']['daily_km']==80 and trace['input_fields']['view_purpose']=='effects'
    assert any(row['입력근거']=='앞선 대화의 AI·문장 대조 일치' for row in trace['rows'])


def test_ai_only_goal_has_previous_ai_origin_after_local_confirmation(monkeypatch):
    question='서울 강남구에서 예산1억원으로3년 어떤 정책을 할까? 버스3대 보일러60대까지 가능. NOx를 중점으로 살펴보고 싶어'
    state,_=start(monkeypatch,question=question,updates=[dict(key='portfolio_goal',value='NOx',quote='NOx를 중점으로 살펴보고 싶어')])
    trace=lineage(state);first=trace['steps'][0]
    assert 'portfolio_goal' not in first['local_updates'] and first['ai_updates']['portfolio_goal']=='NOx'
    row=next(row for row in trace['rows'] if row['항목']=='정책 효과의 우선순위')
    assert row['해석값']==row['계산전달값']=='NOx' and row['입력근거']=='앞선 대화의 AI 추출·원문 대조'


def test_trace_and_downloads_replay_without_provider_configuration(monkeypatch):
    state,r=start(monkeypatch)
    state=respond(state,'이전 관측과 근거를 보여줘',r,today=TODAY)
    trace=lineage(state)
    review=create_review(state['result'],unavailable('11680','합성 검사: 별도 과거 관측 없음'),trace)
    bundle=exports(review);restored=json.loads(bundle['json'])
    assert validate_review(restored)==review and exports(restored)==bundle
    assert restored['interpretation']['steps'][0]['proposals'][0]['quote']=='예산 1억 5천만원'
    assert '앞선 대화의 AI·문장 대조 일치' in bundle['html']
    assert '앞선 대화의 AI·문장 대조 일치' in bundle['csv'].decode('utf-8-sig')
    for value in (json.dumps(review,ensure_ascii=False),bundle['html'],bundle['csv'].decode('utf-8-sig')):
        assert all(secret not in value for secret in (SECRET,CONFIG.base_url,CONFIG.model))


@pytest.mark.parametrize('mutate',[
    lambda trace:trace['steps'][0]['ai_updates'].update(budget_million=999),
    lambda trace:trace['steps'][0]['proposals'][0].update(value=999),
    lambda trace:trace['steps'][0]['proposals'][0].update(status='rejected'),
    lambda trace:trace['steps'][0]['proposals'][0].update(quote='사용자가 하지 않은 말'),
    lambda trace:trace['steps'][0]['proposals'][0].update(quote='하루에80km씩'),
    lambda trace:trace['steps'][0]['applied_fields'].update(budget_million=999),
])
def test_resealed_forged_previous_ai_adoption_is_rejected(monkeypatch,mutate):
    state,_=start(monkeypatch);trace=lineage(state)
    mutate(trace);reseal(trace)
    with pytest.raises(ValueError):interpretation.validate(trace,state['result'])


def test_deleting_real_previous_proposals_cannot_preserve_claimed_ai_adoption(monkeypatch):
    state,_=start(monkeypatch);trace=lineage(state)
    trace['steps'][0]['proposals']=[];reseal(trace)
    with pytest.raises(ValueError):interpretation.validate(trace,state['result'])


def test_history_is_bounded_and_expired_origin_is_not_claimed_as_ai(monkeypatch):
    state,r=start(monkeypatch)
    for _ in range(14):state=respond(state,'감축량만 정확히 보여줘',r,today=TODAY)
    assert state['result'] and len(state['extraction_history'])==12
    assert len(state['extraction']['prior_steps'])==12
    trace=lineage(state)
    assert len(trace['steps'])==13 and all(step['message']!=Q for step in trace['steps'])
    budget=next(row for row in trace['rows'] if row['항목']=='총지출 예산')
    assert budget['입력근거']=='이전 대화에서 유지 · 개별 대조 기록 없음'
    trace['steps'].insert(0,deepcopy(trace['steps'][0]));reseal(trace)
    with pytest.raises(ValueError):interpretation.validate(trace,state['result'])


def test_new_question_discards_old_ai_sources_and_previous_budget(monkeypatch):
    state,r=start(monkeypatch)
    question='새 질문: 울산 남구에서1년 보일러는 정확히2대를 교체하면 효과가 어때?'
    state=respond(state,question,r,today=TODAY)
    assert state['extraction_history']==[] and state['extraction']['prior_steps']==[]
    assert 'budget_million' not in state['fields']
    state=respond(state,CONFIRM,r,today=TODAY);trace=lineage(state)
    assert len(trace['steps'])==2 and trace['steps'][0]['message']==question
    assert trace['calculation_request']['boiler_quantity']==2 and trace['calculation_request']['region']=='31140'
    assert not any(step['ai_updates'] or step['proposals'] for step in trace['steps'])
    assert Q not in json.dumps(trace,ensure_ascii=False)


def test_rejected_ai_budget_is_retained_as_rejected_not_adopted(monkeypatch):
    state,r=start(monkeypatch)
    propose(monkeypatch,[dict(key='budget_million',value=80,quote='예산5천만원')])
    state=respond(state,'예산5천만원으로 변경해줘',r,today=TODAY,use_llm=True,config=CONFIG)
    trace=lineage(state)
    assert trace['interpreter']=='local_fallback' and trace['ai_updates']=={}
    assert trace['proposals'][0]['status']=='rejected' and trace['calculation_request']['budget_krw']==50_000_000
    budget=next(row for row in trace['rows'] if row['항목']=='총지출 예산')
    assert budget['입력근거']=='문장 해석·단위 환산'


def test_unknown_secret_key_is_not_echoed_into_current_or_prior_trace(monkeypatch):
    state,r=start(monkeypatch)
    propose(monkeypatch,[dict(key='api_key',value=SECRET,quote='같은 조건')])
    state=respond(state,'같은 조건으로 다시 계산해줘',r,today=TODAY,use_llm=True,config=CONFIG)
    trace=lineage(state)
    assert trace['proposals']==[dict(key='unsupported',status='rejected',reason='지원하지 않는 AI 입력 키')]
    assert trace['interpreter']=='local_fallback' and trace['ai_updates']=={}
    assert SECRET not in json.dumps(trace)
