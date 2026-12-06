import pytest

from pathway_support import request
from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.pathway_conversation import calculate
from clicomap.assistant.pathway_edits import edit_request
from clicomap.assistant.pathway_target_adjustment import ADJUSTMENTS
from clicomap.assistant.pathway_year_targets import RULES
from clicomap.reporting.calculation_record import build


def _plan():
    return edit_request(request(),'2028년 12월까지 PM2.5 누적 최소 10kg; 첫해 PM2.5 최소 1kg; 둘째 해 NOx 최소 10kg')[0]


def _turn(state, wording, **kwargs):
    return respond(state, wording, {}, today='2026-12-03', **kwargs)


@pytest.mark.parametrize('wording,index,after,equation',[
    ('PM2.5 누적 목표를 20kg으로 바꿔줘',0,20,'10 → 20 kg'),
    ('첫해 PM2.5 목표를 두 배로 올려줘',1,2,'1 × 2 = 2 kg'),
    ('둘째 해 NOx 하한 5kg 더 높여줘',2,15,'10 + 5 = 15 kg'),
    ('둘째 해 NOx 하한을 0.005톤만큼 내려줘',2,5,'10 − 5 = 5 kg'),
    ('PM2.5 누적 목표는 절반으로 낮추고 나머지는 그대로',0,5,'10 × 0.5 = 5 kg'),
    ('PM2.5 누적 목표를 기존의 120%로 바꿔줘',0,12,'10 × (120/100) = 12 kg'),
    ('PM2.5 누적 하한을 25% 더 낮춰줘',0,7.5,'10 × (1 − 25/100) = 7.5 kg'),
])
def test_saved_target_edit_uses_the_declared_operation(wording,index,after,equation):
    before=_plan()
    state=_turn(calculate(new_state(),before),wording)
    doc=state['result']['document']
    target=before['targets'][index]
    key=lambda row:(row['species'],row['month'],row['kind'])
    new_targets={key(row):row['minimum_kg'] for row in doc['targets']}
    assert new_targets=={key(row):after if key(row)==key(target) else row['minimum_kg'] for row in before['targets']}
    assert doc['request']['goal']=='NOx' and doc['request']['budget_krw']==before['budget_krw']
    inputs,steps,outputs=build(state['result'])
    displayed=next(row for row in steps if equation in row.expression)
    assert any(row.label==displayed.label and f'적용 목표 {after:g} kg' in row.expression for row in inputs)
    assert any(row.label==displayed.label and f'목표 {after:g} kg 충족' in row.expression for row in outputs)


def test_amount_and_scope_questions_reuse_separate_authored_turns(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import PROVIDER_RETRY_ACTION, provider_retry

    calls=[]
    def select(_system,payload,_schema,**_kwargs):
        calls.append(payload)
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',select)
    options=dict(config={'model':'test'},use_llm=True)
    original='PM2.5 목표를 5kg 올려줘'
    corrected='5kg 더 높여줘'
    state=calculate(new_state(),_plan())
    first=_turn(state,original,**options)
    assert not first['result'] and '증감할 값인지' in first['clarification']['prompt'] and not calls
    second=_turn(first,corrected,**options)
    assert not second['result'] and '어느 감축 목표' in second['clarification']['prompt'] and not calls
    assert _turn(second,'오늘 날씨 이야기')['fields']==second['fields']
    monkeypatch.setattr(provider,'request_json',lambda *_args,**_kw:{'input_ids':['unlisted']})
    held=_turn(second,'누적',**options)
    assert not held['result'] and held['fields']==second['fields'] and provider_retry(held)
    monkeypatch.setattr(provider,'request_json',select)
    done=_turn(held,PROVIDER_RETRY_ACTION,**options)
    row=next(row for row in done['result']['document']['targets'] if row['kind']=='cumulative')
    assert row['minimum_kg']==15 and len(calls)==1
    proof=calculation_source(done)['confirmed_inputs']
    assert [(row['quote'],row['scope_quote'],row['context_quotes'],row['value']) for row in proof]==[(corrected,'누적',[original],5.)]


def test_scope_only_question_and_invalid_provider_do_not_commit_changes(monkeypatch):
    from clicomap.assistant import provider

    plan=_plan()
    first=_turn(calculate(new_state(),plan),'PM2.5 목표를 두 배로 올려줘')
    assert not first['result'] and len(first['clarification']['choices'])==3
    assert _turn(first,'오늘 날씨 이야기')['fields']==first['fields']
    monkeypatch.setattr(provider,'request_json',lambda *_args,**_kw: {'input_ids':['unexpected']})
    held=_turn(first,'첫해',use_llm=True,config={'model':'test'})
    assert held['fields']['pathway_request']==plan and held['extraction']['interpreter']=='llm_rejected'


def test_previous_ai_evidence_is_not_reused_for_the_same_increment_on_a_new_base(monkeypatch):
    from clicomap.assistant import provider

    def select(_prompt,payload,_schema,**_kwargs):
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',select)
    wording='둘째 해 NOx 하한을 5kg 더 높여줘'
    first=_turn(calculate(new_state(),_plan()),wording,use_llm=True,config={'model':'test'})
    assert calculation_source(first)['confirmed_inputs'][0]['value']==5
    second=_turn(first,wording)
    assert not calculation_source(second)
    assert second['result']['document']['targets'][-1]['minimum_kg']==20


def test_a_new_annual_value_preserves_other_years_and_invalidates_old_adjustment():
    plan=edit_request(request(36),'매년 NOx 최소 10kg')[0]
    adjusted=edit_request(plan,'둘째 해 NOx 목표를 5kg 더 높여줘')[0]
    assert {row['month']:row['minimum_kg'] for row in adjusted['targets']}=={11:10,23:15,35:10}
    assert adjusted['provenance'][RULES]['NOx']['months']==[11,35]
    assert len(adjusted['provenance'][ADJUSTMENTS])==1
    repeated=edit_request(adjusted,'매년 NOx 최소 12kg')[0]
    assert {row['month']:row['minimum_kg'] for row in repeated['targets']}=={11:12,23:15,35:12}
    explicit=edit_request(repeated,'둘째 해 NOx 최소 14kg')[0]
    assert not explicit['provenance'][ADJUSTMENTS]


def test_preserved_floor_is_not_treated_as_an_operand_for_another_change():
    plan=_plan()
    sentence='PM2.5 누적 목표는 그대로 두고 둘째 해 NOx 목표를 5kg 더 높여줘.'
    updated=edit_request(plan,sentence)[0]
    assert [(row['species'],row['minimum_kg']) for row in updated['targets']]==[('PM2.5',10.),('PM2.5',1.),('NOx',15.)]
    sentence='PM2.5 누적 목표는 그대로 두고 평가기간을 3년으로 늘려줘.'
    state=_turn(calculate(new_state(),plan),sentence)
    assert '마지막 12개월 조건 반복' in state['clarification']['choices'][0]
    assert state['fields']['pathway_request']==plan


@pytest.mark.parametrize('request_text,remaining_kg',[
    ('내년 12월 PM2.5 누적 목표를 두 배로 바꿔줘',20.),
    ('다음 해 12월 PM2.5 누적 감축 목표만 빼줘',None),
])
def test_unresolved_relative_date_cannot_silently_select_the_only_candidate(request_text,remaining_kg):
    plan=edit_request(request(),'2028년 12월까지 PM2.5 누적 최소 10kg')[0]
    held=_turn(calculate(new_state(),plan),request_text)
    assert not held['result'] and held['fields']['pathway_request']==plan
    assert '연도와 월' in held['clarification']['prompt']
    answer=_turn(held,'2028년 12월')['result']['document']['targets']
    assert [row['minimum_kg'] for row in answer]==([] if remaining_kg is None else [remaining_kg])


@pytest.mark.parametrize('wording',[
    '첫해 PM2.5 목표를 2kg 더 낮춰줘', '첫해 PM2.5 목표를 50%로 바꿔줘',
    '첫해 PM2.5 목표를 2~3kg으로 바꿔줘', '첫해 PM2.5 목표를 두 배로 낮춰줘',
    '첫해 PM2.5 목표를 2kg 이상 더 높여줘',
    '첫해 PM2.5 목표를 5kg으로 변경하지 마', '첫해 PM2.5 목표를 5kg 더 올려주고 예산 1억',
    '첫해 PM2.5 목표를 두 배로; 첫해 PM2.5 목표는 절반으로',
    '2030년 8월 PM2.5 당월 목표를 5kg 더 높여줘',
])
def test_invalid_or_conflicting_operations_preserve_prior_values(wording):
    origin=_plan()
    with pytest.raises(ValueError):
        edit_request(origin,wording)
    assert origin==_plan()


@pytest.mark.parametrize('rate',['5kg/년','연간 5kg'])
def test_rate_cannot_be_read_as_total_mass(rate):
    plan=_plan()
    state=_turn(calculate(new_state(),plan),f'PM2.5 누적 목표를 {rate}만큼 높여줘')
    assert not state['result'] and state['fields']['pathway_request']==plan
    assert '기간 전체' in state['clarification']['prompt']
    result=_turn(state,'5kg 더 높여줘')['result']
    assert result['document']['targets'][0]['minimum_kg']==15
