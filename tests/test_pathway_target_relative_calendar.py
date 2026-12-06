import pytest

from pathway_support import request
from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.grounded_reply import PROVIDER_RETRY_ACTION, provider_retry
from clicomap.assistant.pathway_conversation import calculate
from clicomap.assistant.pathway_edits import edit_request
from clicomap.reporting.calculation_record import build


def _plan():
    plan,_=edit_request(request(36), '2028년 12월까지 PM2.5 누적 최소 10kg; 2028년 12월 PM2.5 당월 최소 1kg')
    return plan


def _ask(state, text, *, today='2026-12-03', **kwargs):
    return respond(state,text,{},today=today,**kwargs)


def _target(state, kind):
    return next(row for row in state['result']['document']['targets'] if row['kind']==kind)


def _select(_prompt,payload,_schema,**_kwargs):
    return {'input_ids':[row['id'] for row in payload['source_inputs']]}


@pytest.mark.parametrize('phrase,index,equation',[
    ('6개월 앞당겨줘.',17,'2028-12 − 6개월 = 2028-06'),
    ('반 년 늦춰줘.',29,'2028-12 + 6개월 = 2029-06'),
    ('1년 6개월 앞당겨줘.',5,'2028-12 − 18개월 = 2027-06'),
    ('기존 마감보다 6개월 뒤로 옮겨줘.',29,'2028-12 + 6개월 = 2029-06'),
    ('2028년 목표 기준으로 6개월 앞당겨줘.',17,'2028-12 − 6개월 = 2028-06'),
])
def test_duration_uses_old_cutoff_and_recomputes_the_original_threshold(phrase,index,equation):
    plan=_plan()
    state=_ask(calculate(new_state(),plan),'PM2.5 누적 목표 마감을 '+phrase)
    doc=state['result']['document']
    target=_target(state,'cumulative')
    assert target['month']==index and target['minimum_kg']==10.
    assert _target(state,'monthly')['month']==23 and doc['request']['budget_krw']==plan['budget_krw']
    assert target['value_kg']==pytest.approx(doc['monthly'][index]['cumulative_low_kg']['PM2.5'])
    inputs,steps,outputs=build(state['result'])
    assert inputs[0].label==steps[0].label==outputs[0].label
    assert equation in steps[0].expression and f'24개월 → {index+1}개월' in steps[0].expression


@pytest.mark.parametrize('phrase,index,basis',[
    ('내년 6월로 옮겨줘.',5,'대화 기준일 2026-12-03'),
    ('내년 6월 말로 옮겨줘.',5,'대화 기준일 2026-12-03'),
    ('2028년 6월 말로 옮겨줘.',17,'이전 마감 2028-12'),
    ('다음 달로 옮겨줘.',0,'대화 기준일 2026-12-03'),
    ('2028년 12월에서 다음 해 6월로 옮겨줘.',29,'이전 마감 2028-12'),
    ('기존 마감의 다음 해 6월로 옮겨줘.',29,'이전 마감 2028-12'),
])
def test_calendar_phrases_use_their_explicit_anchor(phrase,index,basis):
    state=_ask(calculate(new_state(),_plan()),'PM2.5 누적 목표 마감을 '+phrase)
    assert _target(state,'cumulative')['month']==index
    inputs,steps,_=build(state['result'])
    assert basis in inputs[0].expression
    assert '누적 기간의 월수' in steps[0].expression
    if not phrase.startswith('2028년 6월 말'):
        assert '마감 월 계산' in steps[0].expression


def test_relative_date_keeps_original_clock_when_target_is_confirmed_next_year(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    wording='PM2.5 목표 마감을 내년 6월로 옮겨줘.'
    state=calculate(new_state(),_plan())
    asked=_ask(state,wording,today='2026-12-31',use_llm=True,config=object())
    assert asked['clarification']['choices'] and not asked['result']
    done=_ask(asked,'누적',today='2027-01-01',use_llm=True,config=object())
    assert _target(done,'cumulative')['month']==5
    proof=calculation_source(done)['confirmed_inputs'][0]
    assert (proof['quote'],proof['scope_quote'],proof['value'])==(wording,'누적','2027-06')
    assert '2026-12-31' in proof['label'] and '2026-12-31' in build(done['result'])[0][0].expression


def test_a_relative_destination_in_a_separate_turn_uses_that_turn_clock(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    origin=calculate(new_state(),_plan())
    state=_ask(origin,'PM2.5 목표 마감을 옮겨줘.',today='2026-12-31')
    asked=_ask(state,'내년 6월',today='2027-01-01')
    assert not asked['result'] and asked['clarification']['choices']
    done=_ask(asked,'당월',today='2028-01-01',use_llm=True,config=object())
    assert _target(done,'monthly')['month']==17
    evidence=calculation_source(done)['confirmed_inputs'][0]
    assert '2027-01-01' in evidence['label'] and evidence['quote']=='내년 6월'
    assert evidence['scope_quote']=='당월' and evidence['context_quotes']==['PM2.5 목표 마감을 옮겨줘.']


def test_provider_retry_does_not_reinterpret_next_year_across_a_year_boundary(monkeypatch):
    options=dict(use_llm=True,config=object())
    wording='PM2.5 누적 목표 마감을 내년 6월로 옮겨줘.'
    state=calculate(new_state(),_plan())
    monkeypatch.setattr('clicomap.assistant.provider.request_json',lambda *_args,**_kwargs:{'input_ids':['unknown']})
    held=_ask(state,wording,today='2026-12-31',**options)
    assert held['fields']==state['fields'] and provider_retry(held)['question_today']=='2026-12-31'
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    calculated=_ask(held,PROVIDER_RETRY_ACTION,today='2027-01-01',**options)
    assert _target(calculated,'cumulative')['month']==5
    assert calculation_source(calculated)['confirmed_inputs'][0]['quote']==wording


def test_shift_as_an_input_is_grounded_separately_from_its_computed_destination(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    wording='PM2.5 목표 마감을 6개월 앞당겨줘.'
    origin=calculate(new_state(),_plan())
    asked=_ask(origin,wording)
    assert not asked['result'] and len(asked['clarification']['choices'])==3
    state=_ask(asked,'누적',use_llm=True,config=object())
    assert _target(state,'cumulative')['month']==17
    row=calculation_source(state)['confirmed_inputs'][0]
    assert row['key'].endswith('_deadline_offset') and (row['quote'],row['scope_quote'],row['value'])==(wording,'누적',-6)


def test_bare_month_and_conflicting_shift_request_require_only_the_missing_date_part():
    base=calculate(new_state(),_plan())
    waiting=_ask(base,'PM2.5 누적 목표 마감을 6월로 옮겨줘.')
    assert '6월로 확인' in waiting['clarification']['prompt']
    assert _target(_ask(waiting,'2028년'),'cumulative')['month']==17
    held=_ask(base,'PM2.5 누적 목표 마감을 6개월 앞당겨 2028년 8월로 옮겨줘.')
    assert '2028-06' in held['clarification']['prompt'] and not held['result']
    assert _target(_ask(held,'2028년 6월'),'cumulative')['month']==17


def test_only_month_is_needed_when_original_request_provided_the_year(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    base=calculate(new_state(),_plan())
    wording='PM2.5 누적 목표 마감을 내년으로 옮겨줘.'
    waiting=_ask(base,wording,today='2026-12-31')
    assert '몇 월' in waiting['clarification']['prompt']
    done=_ask(waiting,'6월',today='2027-01-01',use_llm=True,config=object())
    assert _target(done,'cumulative')['month']==5
    evidence=calculation_source(done)['confirmed_inputs'][0]
    assert evidence['quote']=='6월' and evidence['scope_quote']==wording and '2026-12-31' in evidence['label']


@pytest.mark.parametrize('phrase',[
    '다음 해 6월로 옮겨줘.', '6개월 뒤로 옮겨줘.', '6~7개월 앞당겨줘.',
    '1.5개월 앞당겨줘.', '25개월 앞당겨줘.', '내년 13월로 옮겨줘.',
    '내년 2028년 6월로 옮겨줘.',
])
def test_ambiguous_invalid_and_out_of_range_dates_leave_the_target_unchanged(phrase):
    plan=_plan()
    result=_ask(calculate(new_state(),plan),'PM2.5 누적 목표 마감을 '+phrase)
    assert not result['result'] and result['fields']['pathway_request']==plan


def test_a_relative_old_target_date_is_shared_by_mass_change_and_removal():
    origin=calculate(new_state(),_plan())
    raised=_ask(origin,'내후년 12월 PM2.5 누적 목표를 5kg 더 높여줘.')
    assert _target(raised,'cumulative')['minimum_kg']==15.
    removed=_ask(raised,'내후년 12월 PM2.5 당월 목표를 빼줘.')
    assert [row['kind'] for row in removed['result']['document']['targets']]==['cumulative']
