import pytest

from pathway_support import policy, request
from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.grounded_reply import PROVIDER_RETRY_ACTION, provider_retry
from clicomap.assistant.pathway_conversation import calculate
from clicomap.reporting.calculation_record import build


def _plan(*, multiple=False):
    duty=[.60,.75,.80,1.]+[.8]*32
    boiler=policy(36,id='boiler',name='보일러',pool='설비',duty=duty,participation=[.7]*36)
    bus=policy(36,id='bus',name='버스',pool='차량',duty=[.55]*36,participation=[.85]*36)
    return request(36,policies=[boiler,bus] if multiple else [boiler])


def _turn(state,text,**kwargs):
    return respond(state,text,{},today='2026-12-03',**kwargs)


def _select(_prompt,payload,_schema,**_kwargs):
    return {'input_ids':[row['id'] for row in payload['source_inputs']]}


@pytest.mark.parametrize('wording,field,index,value,formula',[
    ('내년 2월 보일러 가동률을 10%p 높여줘.','duty',1,.85,'75% + 10%p = 85%'),
    ('2027년 2월 보일러 가동률을 10% 더 높여줘.','duty',1,.825,'75% × (1 + 10/100) = 82.5%'),
    ('다음 달 보일러 참여율을 10퍼센트포인트 내려줘.','participation',0,.6,'70% − 10%p = 60%'),
    ('내년 2월 참여율을 기존 참여율의 90%로 조정해줘.','participation',1,.63,'70% × (90/100) = 63%'),
    ('내년 3월 보일러 가동률을 절반으로 낮춰줘.','duty',2,.4,'80% × 0.5 = 40%'),
    ('내년 3월 가동률을 −5%p 조정해줘.','duty',2,.75,'80% − 5%p = 75%'),
    ('2027년 2월 보일러 가동률을 10% 낮춰줘.','duty',1,.675,'75% × (1 − 10/100) = 67.5%'),
])
def test_monthly_relative_rate_operations_are_distinct(wording,field,index,value,formula):
    plan=_plan()
    state=_turn(calculate(new_state(),plan),wording)
    result=state['result']
    expected=plan['policies'][0][field].copy()
    expected[index]=value
    assert result['document']['request']['policies'][0][field]==expected
    assert result['document']['request']['budget_krw']==plan['budget_krw']
    given,steps,output=build(result)
    assert given[0].label==steps[0].label==output[0].label
    assert formula in steps[0].expression
    if field=='participation':
        assert '발주 한도' in steps[0].expression and '분석 원장 발주' in output[0].expression
    else:
        assert '운전계수' in steps[0].expression and '운전비' in output[0].expression


def test_a_range_uses_each_month_and_each_policy_baseline(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    plan=_plan(multiple=True)
    text='내년 1월부터 3월까지 모든 정책의 가동률을 10%p 높여줘.'
    result=_turn(calculate(new_state(),plan),text,use_llm=True,config=object())
    calculated=result['result']['document']['request']
    assert [row['duty'][:4] for row in calculated['policies']]==[[.7,.85,.9,1.],[.65,.65,.65,.55]]
    source=calculation_source(result)['confirmed_inputs']
    assert [row['value'] for row in source]==['2027-01, 2027-02, 2027-03',10.]*2
    assert all(row['quote']==text for row in source)
    formulas='\n'.join(row.expression for row in build(result['result'])[1])
    assert all(part in formulas for part in ('60% + 10%p = 70%','75% + 10%p = 85%','55% + 10%p = 65%'))


def test_overflow_is_atomic_and_needs_only_a_short_replacement_rate(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    plan=_plan()
    text='내년 1월부터 4월까지 가동률을 10%p 높여줘.'
    held=_turn(calculate(new_state(),plan),text,use_llm=True,config=object())
    assert not held['result'] and held['fields']['pathway_request']==plan
    assert '2027-04' in held['clarification']['prompt'] and '110%' in held['clarification']['prompt']
    state=_turn(held,'85%로',use_llm=True,config=object())
    assert state['result']['document']['request']['policies'][0]['duty'][:5]==[.85,.85,.85,.85,.8]
    source=calculation_source(state)['confirmed_inputs']
    assert source[0]['quote']==text and source[1]['quote']=='85%로' and source[1]['scope_quote']==text


def test_calendar_policy_and_new_rate_are_grounded_across_four_turns(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    plan=_plan(multiple=True)
    wording='가동률을 10%p 높여줘.'
    initial=_turn(calculate(new_state(),plan),wording)
    assert not initial['result'] and '연도와 월' in initial['clarification']['prompt']
    date='2027년 4월'
    held=_turn(initial,date)
    assert not held['result'] and '보일러' in held['clarification']['choices']
    assert _turn(held,'다른 얘기 먼저 하자')['fields']==held['fields']
    asked=_turn(held,'보일러')
    assert not asked['result'] and '110%' in asked['clarification']['prompt']
    done=_turn(asked,'80%로',use_llm=True,config=object())
    assert done['result']['document']['request']['policies'][0]['duty'][3]==.8
    proof=calculation_source(done)['confirmed_inputs']
    assert (proof[0]['quote'],proof[0]['scope_quote'],proof[0]['context_quotes'])==(wording,'보일러',[date])
    assert (proof[1]['quote'],proof[1]['scope_quote'],proof[1]['context_quotes'])==('80%로',wording,[date,'보일러'])


def test_provider_replay_applies_the_verified_rate_change_once(monkeypatch):
    origin=calculate(new_state(),_plan())
    wording='다음 달 가동률을 10%p 높여줘.'
    monkeypatch.setattr('clicomap.assistant.provider.request_json',lambda *_args,**_kwargs:{'input_ids':['wrong']})
    held=_turn(origin,wording,use_llm=True,config=object())
    assert held['result']==origin['result'] and provider_retry(held)
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    done=_turn(held,PROVIDER_RETRY_ACTION,use_llm=True,config=object())
    assert done['result']['document']['request']['policies'][0]['duty'][0]==.7
    assert all(row['quote']==wording for row in calculation_source(done)['confirmed_inputs'])


@pytest.mark.parametrize('text',[
    '내년 2월 가동률을 10%p로 바꿔줘.', '내년 2월 가동률 10%p',
    '내년 2월 가동률을 −5%로 설정해줘.', '내년 2월 가동률을 −10%p 높여줘.',
    '내년 2월 가동률을 대략 10% 더 높여줘.', '내년 2월 가동률을 60%로 올려줘.',
    '내년 2월 가동률을 0.5~1배로 바꿔줘.', '내년 2월 가동률이 10% 더 높아졌나요?',
])
def test_unresolved_or_conflicting_rates_preserve_the_whole_plan(text):
    base=_plan()
    held=_turn(calculate(new_state(),base),text)
    assert not held['result'] and held['fields']['pathway_request']==base
