import pytest

from pathway_support import request
from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.pathway_conversation import calculate
from clicomap.assistant.pathway_edits import edit_request
from clicomap.assistant.pathway_year_targets import RULES, resize_change
from clicomap.reporting.calculation_record import build


def _edit(plan,text):
    return edit_request(plan,text)[0]


def _turn(state,text,**kwargs):
    return respond(state,text,{},today='2026-12-03',**kwargs)


def _plan():
    return _edit(request(36),'매년 NOx 최소 10kg; 둘째 해 NOx 최소 25kg; '
                 '2028년 12월까지 PM2.5 누적 최소 10kg; 2028년 12월 PM2.5 당월 최소 1kg')


def _values(plan):
    return {(row['species'],row['kind'],row['month']):row['minimum_kg'] for row in plan['targets']}


def _select(_prompt,payload,_schema,**_kwargs):
    return {'input_ids':[row['id'] for row in payload['source_inputs']]}


def test_recurring_change_updates_generated_targets_and_preserves_exceptions(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    base=_plan()
    wording='매년 NOx 공통 목표를 5kg 더 높여줘.'
    state=_turn(calculate(new_state(),base),wording,use_llm=True,config=object())
    result=state['result']
    updated=result['document']['request']
    assert _values(updated)==_values(base)|{('NOx','yearly',11):15.,('NOx','yearly',35):15.}
    assert updated['budget_krw']==base['budget_krw'] and updated['policies']==base['policies']
    assert updated['provenance'][RULES]['NOx']==dict(minimum_kg=15.,months=[11,35])
    assert [(row['month'],row['minimum_kg']) for row in resize_change(updated,48)['added']]==[(47,15.)]
    saved=calculation_source(state)['confirmed_inputs']
    assert len(saved)==1 and 'recurring_floor' in saved[0]['key'] and saved[0]['value']==5 and saved[0]['quote']==wording
    inputs,steps,outputs=build(result)
    labels={row.label for row in steps if '10 + 5 = 15 kg' in row.expression}
    assert labels=={'1년차 NOx','3년차 NOx'}
    assert {row.label for row in inputs if '적용 목표 15 kg' in row.expression}==labels
    assert {row.label for row in outputs if '목표 15 kg 충족' in row.expression}==labels


def test_recurring_edits_can_disambiguate_by_species_and_hold_unresolved_time():
    plan=_edit(_plan(),'매년 PM2.5 최소 1kg')
    origin=calculate(new_state(),plan)
    asked=_turn(origin,'해마다 공통 목표를 두 배로 바꿔줘')
    assert not asked['result'] and set(asked['clarification']['choices'])=={'NOx','PM2.5','변경 취소'}
    chosen=_turn(asked,'NOx')['result']['document']['request']
    assert chosen['provenance'][RULES]['NOx']['minimum_kg']==20.
    assert chosen['provenance'][RULES]['PM2.5']['minimum_kg']==1.
    held=_turn(origin,'내년부터 매년 NOx 공통 목표만 5kg 더 높여줘')
    assert not held['result'] and held['fields']['pathway_request']==plan


def test_old_and_new_amounts_are_both_checked_and_stale_value_can_be_corrected(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    options=dict(use_llm=True,config=object())
    plan=_plan()
    origin=calculate(new_state(),plan)
    correct='PM2.5 누적 목표를 0.01톤에서 20kg으로 바꿔줘.'
    done=_turn(origin,correct,**options)
    assert _values(done['result']['document']['request'])[('PM2.5','cumulative',23)]==20.
    sources=calculation_source(done)['confirmed_inputs']
    assert [row['value'] for row in sources]==[10.,20.] and all(row['quote']==correct for row in sources)
    stale='PM2.5 누적 하한을 9kg에서 20kg으로 바꿔줘.'
    held=_turn(origin,stale,**options)
    assert not held['result'] and held['fields']['pathway_request']==plan
    assert '이전 값은 9kg' in held['clarification']['prompt'] and '10kg' in held['clarification']['prompt']
    confirmed=_turn(held,'20kg으로',**options)
    sources=calculation_source(confirmed)['confirmed_inputs']
    assert [(row['quote'],row['scope_quote'],row['value']) for row in sources]==[('20kg으로',stale,20.)]


@pytest.mark.parametrize('wording',[
    'PM2.5 누적 목표 마감을 2028년 6월로 당겨줘.',
    'PM2.5 누적 목표 기한을 2028년 12월에서 2028년 6월로 옮겨줘.',
    'PM2.5 누적 목표 마감을 2028-06으로 바꿔줘.',
])
def test_change_only_the_deadline_and_calculate_the_new_window(wording):
    base=_plan()
    state=_turn(calculate(new_state(),base),wording)
    result=state['result']
    updated=result['document']['request']
    expected=_values(base)
    expected[('PM2.5','cumulative',17)]=expected.pop(('PM2.5','cumulative',23))
    assert _values(updated)==expected and updated['budget_krw']==base['budget_krw']
    row=next(row for row in result['document']['targets'] if row['kind']=='cumulative')
    assert row['value_kg']==result['document']['monthly'][17]['cumulative_low_kg']['PM2.5']
    inputs,steps,outputs=build(result)
    assert inputs[0].label==steps[0].label==outputs[0].label=='2028-06 누적 PM2.5'
    assert '이전 마감 2028-12 → 적용 마감 2028-06' in inputs[0].expression and '24개월 → 18개월' in steps[0].expression
    assert '목표 10 kg 충족' in outputs[0].expression


def test_deadline_and_target_can_be_confirmed_on_separate_turns(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    options=dict(use_llm=True,config=object())
    base=_plan()
    first='PM2.5 목표 마감 좀 당겨줘.'
    state=_turn(calculate(new_state(),base),first,**options)
    assert not state['result'] and '새 마감 월' in state['clarification']['prompt']
    waiting=_turn(state,'2028년 6월',**options)
    assert not waiting['result'] and len(waiting['clarification']['choices'])==3
    done=_turn(waiting,'당월',**options)
    assert _values(done['result']['document']['request'])[('PM2.5','monthly',17)]==1.
    evidence=calculation_source(done)['confirmed_inputs'][0]
    assert (evidence['quote'],evidence['scope_quote'],evidence['context_quotes'],evidence['value'])==('2028년 6월','당월',[first],'2028-06')


@pytest.mark.parametrize('wording',[
    'PM2.5 누적 목표 마감을 2031년 6월로 옮겨줘.',
    'PM2.5 누적 목표 마감을 2028년 6월 11일로 당겨줘.',
    '둘째 해 NOx 목표 마감을 2028년 6월로 옮겨줘.',
    'PM2.5 누적 목표 마감을 2029년 6월로 당겨줘.',
    'PM2.5 누적 목표 마감을 2028년 6월로 미뤄줘.',
    'PM2.5 누적 목표 마감을 2028년 6월로 변경했나요?',
    'PM2.5 목표 마감을 삭제해줘.',
])
def test_invalid_and_mixed_deadline_edits_are_atomic(wording):
    plan=_plan()
    with pytest.raises(ValueError):_edit(plan,wording)
    assert plan==_plan()


def test_target_collision_requires_only_a_new_deadline():
    base=_edit(_plan(),'2028년 6월까지 PM2.5 누적 최소 8kg')
    wording='2028년 12월 PM2.5 누적 목표 마감을 2028년 6월로 옮겨줘.'
    pending=_turn(calculate(new_state(),base),wording)
    assert not pending['result'] and pending['fields']['pathway_request']==base
    assert '이미 있어요' in pending['clarification']['prompt']
    updated=_turn(pending,'2028년 7월')['result']['document']['request']
    assert _values(updated)[('PM2.5','cumulative',17)]==8.
    assert _values(updated)[('PM2.5','cumulative',18)]==10.


@pytest.mark.parametrize(('wording','value','formula'),[
    ('PM2.5 누적 목표 마감은 2028년 6월로 옮기고 목표량은 5kg으로 바꿔줘.',5.,'10 → 5 kg'),
    ('PM2.5 누적 목표량은 5kg으로 바꾸고 마감은 2028년 6월로 당겨줘.',5.,'10 → 5 kg'),
    ('PM2.5 누적 목표 마감을 2028년 6월로 앞당기면서 목표량은 5kg으로 바꿔줘.',5.,'10 → 5 kg'),
    ('PM2.5 누적 목표 마감을 6개월 앞당기고 목표량은 5kg 더 높여줘.',15.,'10 + 5 = 15 kg'),
])
def test_one_utterance_revises_the_same_amount_and_deadline(wording,value,formula,monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    original=_plan()
    origin=calculate(new_state(),original)
    done=_turn(origin,wording,use_llm=True,config=object())
    result=done['result']
    assert result and done['extraction']['interpreter']=='compatible_llm'
    expected=_values(original)
    expected.pop(('PM2.5','cumulative',23))
    expected[('PM2.5','cumulative',17)]=value
    plan=result['document']['request']
    assert _values(plan)==expected and plan['budget_krw']==original['budget_krw'] and plan['goal']==original['goal']
    assert origin['result']['document']['request']==original
    proof=calculation_source(done)['confirmed_inputs']
    assert len(proof)==2 and all(row['quote'] in wording and row['context_quotes'] for row in proof)
    given,steps,outputs=build(result)
    assert given[0].label==steps[0].label==outputs[0].label=='2028-06 누적 PM2.5'
    assert '이전 마감 2028-12 → 적용 마감 2028-06' in given[0].expression
    assert formula in steps[0].expression and '24개월 → 18개월' in steps[0].expression
    outcome=next(row for row in result['document']['targets'] if row['species']=='PM2.5' and row['kind']=='cumulative')
    answer=done['messages'][-1]['content']
    assert f"2028-06 누적 PM2.5 최소 {value:g}kg" in answer
    assert f"모의 감축량 {outcome['value_kg']:,.3f}kg" in answer


@pytest.mark.parametrize('wording',[
    'PM2.5 누적 목표 마감을 2028년 6월로 당기고 둘째 해 NOx 목표는 35kg으로 바꿔줘.',
    'PM2.5 누적 목표 마감은 2029년 6월로 당기고 목표량은 5kg으로 바꿔줘.',
    'PM2.5 누적 목표 마감은 2028년 6월로 옮기고 목표량은 5kg 또는 8kg으로 바꿔줘.',
    'PM2.5 누적 목표 마감은 2028년 6월로 옮기고 목표량은 5kg/년으로 바꿔줘.',
])
def test_invalid_joint_edit_leaves_both_saved_fields_intact(wording):
    base=_plan()
    waiting=_turn(calculate(new_state(),base),wording)
    assert not waiting['result'] and waiting['fields']['pathway_request']==base
    restored=_turn(waiting,'변경 취소')
    assert restored['result']['document']['request']==base


def test_clarifications_keep_the_target_and_the_already_stated_amount(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    opts=dict(use_llm=True,config=object())
    base=_plan()
    first='PM2.5 목표 마감은 2028년 6월로 옮기고 목표량은 5kg으로 바꿔줘.'
    waiting=_turn(calculate(new_state(),base),first,**opts)
    assert waiting['clarification']['choices']==['2028-12 누적 PM2.5 최소 10kg','2028-12 당월 PM2.5 최소 1kg','변경 취소']
    result=_turn(waiting,'누적',**opts)
    assert _values(result['result']['document']['request'])[('PM2.5','cumulative',17)]==5.
    assert all(row['scope_quote']=='누적' for row in calculation_source(result)['confirmed_inputs'])

    first='PM2.5 누적 목표 마감은 당기고 목표량을 5kg 또는 8kg으로 바꿔줘.'
    waiting=_turn(calculate(new_state(),base),first,**opts)
    assert waiting['fields']['pending_target_amount']
    waiting=_turn(waiting,'5kg으로',**opts)
    assert waiting['fields']['pending_target_deadline'] and waiting['fields']['pathway_request']==base
    done=_turn(waiting,'2028년 6월',**opts)
    assert _values(done['result']['document']['request'])[('PM2.5','cumulative',17)]==5.
    rows=calculation_source(done)['confirmed_inputs']
    assert {row['quote'] for row in rows}=={'5kg으로','2028년 6월'}
    assert all('목표' in row['scope_quote'] for row in rows)


@pytest.mark.parametrize('bundled',[False,True])
@pytest.mark.parametrize(('first','second','next_prompt'),[
    ('2028년','6월이요','몇 월'),('6월','2028년','어느 연도')])
def test_deadline_composes_confirmed_year_and_month_from_separate_replies(bundled,first,second,next_prompt,monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    opts=dict(use_llm=True,config=object())
    plan=_plan()
    wording=('PM2.5 누적 목표의 마감을 앞당기고 목표량은 5kg으로 바꿔줘.' if bundled else
             'PM2.5 누적 목표의 마감을 앞당겨줘.')
    pending=_turn(calculate(new_state(),plan),wording,**opts)
    partial=_turn(pending,first,**opts)
    assert not partial['result'] and next_prompt in partial['clarification']['prompt']
    assert partial['fields']['pathway_request']==plan
    done=_turn(partial,second,**opts)
    assert done['result'] and _values(done['result']['document']['request'])[('PM2.5','cumulative',17)]==(5. if bundled else 10.)
    row=next(row for row in calculation_source(done)['confirmed_inputs'] if row['key'].endswith('_deadline'))
    assert row['value']=='2028-06' and row['quote']==second and first in row['context_quotes']
