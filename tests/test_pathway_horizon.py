from copy import deepcopy
import pytest

from pathway_support import request,policy
from clicomap.assistant.pathway_edits import edit_request
from clicomap.assistant.pathway_conversation import calculate,try_respond
from clicomap.assistant.pathway_horizon import (KEEP_PUBLIC_TOTAL, KEEP_SUPPORT_DATES, MOVE_FINAL_YEAR, REPEAT_MONTHS,
                                               APPLY_COMPLETE_YEAR_GOALS, KEEP_CURRENT_GOAL_YEARS,
                                               duration_edit, standalone_duration_request)


@pytest.mark.parametrize('wording', [
    '기간 3년으로 바꿀 수 있나?',
    '그럼 3년으로 바꿔줘.',
    '계획 기간만 36개월로',
    '평가기간은 3년으로 늘려주세요',
    '기간을 세 해로 연장해줘',
    '같은 조건에서 기간만 36개월로 변경해 주세요.',
    '그러면 36개월로 할 수 있어?',
])
def test_followup_period_wording_resolves_to_one_month_count(wording):
    assert duration_edit(wording)==36 and standalone_duration_request(wording)


@pytest.mark.parametrize('wording', [
    '설비 수명을 3년으로 바꿔줘',
    '설치 준비기간을 3개월로 늘려줘',
    '3년 동안 매년 2억원을 교부해줘',
    '울산 동구 산업 방지시설의 평가기간 3년과 PM10을 비교해줘',
])
def test_standalone_period_edit_does_not_capture_named_quantities_or_new_questions(wording):
    assert not standalone_duration_request(wording)


def test_period_range_requires_one_value_then_accepts_the_correction():
    from clicomap.assistant.conversation import respond

    prior=calculate(dict(messages=[],fields={},revision=0,result=None,history=[],question='합성 시험'),request())
    pending=respond(prior,'기간을 2~3년으로 바꿔줘',{'regions': []})
    assert '기간 하나' in pending['clarification']['prompt']
    assert pending['fields']['pathway_request']==prior['fields']['pathway_request']
    corrected=respond(pending,'그럼 3년으로 바꿔줘',{'regions': []})
    assert '추가 기간은 마지막 12개월 조건 반복' in corrected['clarification']['choices']


def test_unrecognized_reply_cannot_overwrite_a_pending_period():
    from clicomap.assistant.conversation import respond

    resources={'regions': []}
    prior=calculate(dict(messages=[],fields={},revision=0,result=None,history=[],question='합성 시험'),request())
    pending=respond(prior,'기간을 3년으로 바꿔줘',resources)
    talked=respond(pending,'어떤 자료가 들어가나요?',resources)
    assert talked['fields']['pending_pathway_edit']==pending['fields']['pending_pathway_edit']
    assert talked['clarification']['choices']==pending['clarification']['choices']
    done=respond(talked,'추가 기간은 마지막 12개월 조건 반복',resources)
    assert done['result']['document']['request']['months']==36


def test_extension_requires_confirmation_and_repeats_all_monthly_contracts():
    r=request()
    r['budget_krw'][12]=200000
    p=r['policies'][0]
    p['orders'][13]=1
    p['monthly_activity']=[4]*24;p['activity_limit']=1000
    p['monthly_effects_kg']={c:{s:[v/12]*24 for s,v in es.items()} for c,es in p['effects_annual_kg'].items()}
    before=deepcopy(r)
    with pytest.raises(ValueError,match='追加|추가 기간'):
        edit_request(r,'평가기간을 3년으로 늘려줘')
    assert r==before
    changed,_=edit_request(r,'평가기간을 3년으로 늘려줘 추가 기간은 마지막 12개월 조건 반복')
    assert changed['months']==36 and changed['budget_krw'][24:]==r['budget_krw'][12:]
    assert changed['policies'][0]['orders'][25]==1
    assert changed['policies'][0]['monthly_effects_kg']['low']['NOx']==[5.]*36
    assert changed['provenance']['conversation_assumptions']


def test_shortening_preserves_target_and_observation_records():
    r=request(targets=[dict(month=23,species='NOx',minimum_kg=100,kind='cumulative')])
    with pytest.raises(ValueError,match='목표'):
        edit_request(r,'평가기간 1년')
    assert r['months']==24 and r['targets'][0]['month']==23
    r['targets']=[]
    changed,_=edit_request(r,'평가기간 1년')
    assert changed['months']==12 and len(changed['policies'][0]['capacity'])==12
    r['frozen_months']=13
    with pytest.raises(ValueError,match='확정된'):
        edit_request(r,'평가기간 1년')


def test_extension_conversation_choice_recalculates_and_cancel_keeps_plan():
    state=dict(messages=[],fields={},revision=0,result=None,history=[],question='합성 시험')
    s=calculate(state,request())
    pending=try_respond(s,'평가기간을 3년으로 늘려줘',{},today='2026-11-04')
    assert pending['clarification']['choices'] and not pending['result']
    done=try_respond(pending,'추가 기간은 마지막 12개월 조건 반복',{},today='2026-11-04')
    assert done['result']['document']['request']['months']==36
    assert any(i['label']=='대화에서 확인한 미래 가정' for i in done['result']['inputs'])
    assert 'pending_pathway_edit' not in done['fields']
    cancelled=try_respond(pending,'기간 변경 취소',{},today='2026-11-04')
    assert cancelled['result']['document']['request']['months']==24


def test_public_sector_horizon_keeps_reference_and_one_time_total_budget():
    from clicomap.assistant.conversation import respond
    from clicomap.assistant.sector_portfolio_question import PUBLIC_CONFIRM
    from clicomap.dashboard.policy_workbench import context_facts
    from test_sector_portfolio_question import QUESTION

    resources={'regions':[{'code':'31170','name':'울산광역시 동구'}]}
    original=QUESTION.replace('울산 남구','울산 동구').replace('1억원','3억원')+' 국내 공개자료로 비교해줘.'
    initial=respond(respond(None,original,resources),PUBLIC_CONFIRM,resources)
    saved=initial['fields']['pathway_request']
    assert saved['months']==12
    pending=respond(initial,'기간 3년으로 바꿀 수 있나?',resources)
    assert pending['clarification']['choices']==[KEEP_PUBLIC_TOTAL,'기간 변경 취소']
    assert '300,000,000원' in pending['clarification']['prompt'] and '추가 교부액은 0원' in pending['clarification']['prompt']
    assert pending['history'][-1]['result']==initial['result']
    facts=dict(context_facts(pending,resources['regions']))
    assert facts['변경 요청 기간']=='3년 · 확인 중' and facts['기존 평가기간']=='1 년'

    older_session=deepcopy(pending)
    older_session['fields'].pop('pending_pathway_edit')
    older_session['messages'].extend([
        {'role':'user','content':'공개 참고값 적용 가능해?'},
        {'role':'assistant','content':'이 질문은 예산·설치·효과의 시간 경로를 함께 확인해야 합니다.'},
    ])
    for previous in (pending,older_session):
        followup=respond(previous,'공개 참고값 적용 가능해?',resources)
        assert followup['clarification']['prompt'].startswith('네, 기존 계획에 연결된 공개 참고값을 사용할 수 있습니다.')
        assert followup['clarification']['choices']==pending['clarification']['choices']
        assert followup['fields']['pending_pathway_edit']=='기간 3년으로 바꿀 수 있나?'
    result=respond(followup,KEEP_PUBLIC_TOTAL,resources)['result']
    revised=result['document']['request']
    assert (revised['start'],revised['region'],revised['goal'],revised['months'])==('2027-01','31170','PM10',36)
    assert revised['budget_krw']==[300_000_000]+[0]*35
    assert revised['provenance']['sector_reference']==saved['provenance']['sector_reference']
    assert [p['stock'] for p in revised['policies']]==[p['stock'] for p in saved['policies']]
    assert any('추가 교부액 0원' in line for line in revised['provenance']['conversation_assumptions'])
    assert '기간 3년으로 바꿀 수 있나?' in result['adapter_request']['question']


def test_relative_final_year_rebuilds_each_capacity_without_repeating_a_fixed_order():
    r=request(36,start='2027-04',policies=[policy(36,capacity=[3]*24+[8]*12,orders=[1]+[None]*35)],frozen_months=1)
    r['provenance']['derived_delivery_bounds']={'facility':{'capacity_mask':[False]+[True]*35}}
    plan,_=edit_request(r,'첫해 10월과 마지막 해 1월만 신규 지원')
    before=deepcopy(plan)
    resized,_=edit_request(plan,f'평가기간 4년 {REPEAT_MONTHS} {MOVE_FINAL_YEAR}')
    p=resized['policies'][0]
    restriction=resized['provenance']['support_windows']['facility']
    assert restriction['months']==['2027-10','2031-01'] and len(restriction['unrestricted_capacity'])==48
    assert (p['capacity'][0],p['capacity'][6],p['capacity'][33],p['capacity'][45])==(3,3,0,8)
    mask=resized['provenance']['derived_delivery_bounds']['facility']['capacity_mask']
    assert [index for index,open_month in enumerate(mask) if open_month]==[6,45]
    assert p['orders']==[1]+[None]*47 and p['duty']==[1.]*48
    assert resized['provenance']['support_horizon_change']['schedules']['facility']==dict(
        previous=['2027-10','2030-01'],current=['2027-10','2031-01'])
    assert before==plan


def test_keeping_existing_dates_clips_them_and_later_extensions_do_not_reopen_removed_months():
    r=request(36,policies=[policy(36)])
    plan,_=edit_request(r,'첫해 10월과 마지막 해 1월만 신규 지원')
    shorter,_=edit_request(plan,f'평가기간 2년 {KEEP_SUPPORT_DATES}')
    scope=shorter['provenance']['support_windows']['facility']
    assert scope['months']==['2027-10'] and scope['calendar_basis']=='fixed'
    assert list(scope['unrestricted_capacity'])[-1]=='2028-12'
    longer,_=edit_request(shorter,f'평가기간 4년 {REPEAT_MONTHS}')
    assert longer['provenance']['support_windows']['facility']['months']==['2027-10']
    assert longer['policies'][0]['capacity'][24:]==[0]*24


def test_incomplete_final_year_and_dated_orders_limit_available_choices():
    from clicomap.assistant.pathway_horizon import SupportHorizonQuestion

    raw=request(36,start='2027-04',policies=[policy(36)])
    winter,_=edit_request(raw,'마지막 해 3월만 신규 지원')
    with pytest.raises(SupportHorizonQuestion) as error:
        edit_request(winter,'평가기간 30개월')
    assert error.value.choices==[KEEP_SUPPORT_DATES,'기간 변경 취소']
    assert '새 마지막 해에 지정한 지원 월이 없어요' in str(error.value)
    shorter,_=edit_request(winter,f'평가기간 30개월 {KEEP_SUPPORT_DATES}')
    assert shorter['provenance']['support_windows']['facility']['months']==[]
    assert shorter['policies'][0]['capacity']==[0]*30

    winter['policies'][0]['orders'][35]=1
    with pytest.raises(SupportHorizonQuestion) as error:
        edit_request(winter,f'평가기간 4년 {REPEAT_MONTHS}')
    assert error.value.choices==[KEEP_SUPPORT_DATES,'기간 변경 취소']
    assert '기존에 지정한 발주 월' in str(error.value)
    kept,_=edit_request(winter,f'평가기간 4년 {REPEAT_MONTHS} {KEEP_SUPPORT_DATES}')
    assert kept['policies'][0]['orders'][35]==1 and kept['policies'][0]['orders'][-1] is None
    with pytest.raises(ValueError,match='지정한 발주량'):
        edit_request(winter,f'평가기간 30개월 {KEEP_SUPPORT_DATES}')


def test_negated_calendar_choice_and_a_frozen_destination_do_not_approve_a_new_window():
    from clicomap.assistant.pathway_horizon import SupportHorizonQuestion

    base=request(36,policies=[policy(36,orders=[0]*14+[None]*22)],frozen_months=14)
    original,_=edit_request(base,'마지막 해 1월만 신규 지원')
    with pytest.raises(SupportHorizonQuestion) as error:
        edit_request(original,f'평가기간 2년 {KEEP_SUPPORT_DATES}하지 마.')
    assert error.value.choices==[KEEP_SUPPORT_DATES,'기간 변경 취소']
    assert '이미 확정된 과거' in str(error.value)


def test_period_clarification_waits_for_both_budget_and_support_choices_then_saves_rule_proof(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.conversation import new_state, respond
    from clicomap.assistant.conversation_state import calculation_source
    from clicomap.reporting.calculation_record import build

    calls=[]
    def confirm(_prompt,body,_schema,**_kwargs):
        calls.append(body)
        return {'input_ids':[row['id'] for row in body['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',confirm)
    original,_=edit_request(request(36),'첫해 10월과 마지막 해 1월만 신규 지원')
    state=calculate(new_state(),original)
    wording='그럼 4년으로 바꿔줘'
    def send(state,text):
        return respond(state,text,{'regions':[]},use_llm=True,config=object(),today='2026-12-03')
    first=send(state,wording)
    assert first['clarification']['choices']==[REPEAT_MONTHS,'기간 변경 취소']
    second=send(first,REPEAT_MONTHS)
    assert second['clarification']['choices']==[MOVE_FINAL_YEAR,KEEP_SUPPORT_DATES,'기간 변경 취소']
    assert '2029-01' in second['clarification']['prompt'] and '2030-01' in second['clarification']['prompt']
    assert not calls and second['fields']['pathway_request']==original
    cancelled=send(second,'기간 변경 취소')
    assert cancelled['result']==state['result']
    reply='마지막 해 기준으로 옮겨줘.'
    final=send(second,reply)
    rows=calculation_source(final)['confirmed_inputs']
    assert len(calls)==1 and len(rows)==3
    assert all(row['quote']==wording and row['scope_quote']==reply for row in rows)
    assert [row['value'] for row in rows]==[48,'relative','2027-10, 2030-01']
    inputs,equations,outputs=build(final['result'])
    assert inputs[0].expression=='36 → 48개월 · 지원 가능 월\n기존 2027-10, 2029-01 → 적용 2027-10, 2030-01'
    assert '46개월 × 0' in equations[0].expression and outputs[0].expression=='0 대·개소'


def test_repeated_floor_extends_to_complete_years_without_overwriting_a_dated_exception():
    from clicomap.assistant.pathway_horizon import RecurringGoalsHorizonQuestion

    opening,_=edit_request(request(),'매년 NOx 최소 100kg, 둘째 해는 NOx 최소 130kg을 최소비용으로 달성해줘.')
    original=deepcopy(opening)
    with pytest.raises(RecurringGoalsHorizonQuestion) as error:
        edit_request(opening,f'평가기간 3년 {REPEAT_MONTHS}')
    assert '3년차 NOx 100kg' in str(error.value)
    amended,_=edit_request(opening,f'평가기간 3년 {REPEAT_MONTHS} {APPLY_COMPLETE_YEAR_GOALS}')
    assert [(row['month'],row['minimum_kg']) for row in amended['targets']]==[(11,100.),(23,130.),(35,100.)]
    changed,_=edit_request(amended,'해마다 NOx 최소 110kg을 달성하도록 해줘.')
    assert [(row['month'],row['minimum_kg']) for row in changed['targets']]==[(11,110.),(23,130.),(35,110.)]
    partial,_=edit_request(opening,f'평가기간 30개월 {REPEAT_MONTHS}')
    assert partial['targets']==opening['targets']
    assert opening==original


def test_current_target_years_are_pinned_and_explicit_two_year_goals_do_not_repeat():
    recurring,_=edit_request(request(),'매년 NOx 최소 100kg을 달성해줘.')
    pinned,_=edit_request(recurring,f'평가기간 3년 {REPEAT_MONTHS} {KEEP_CURRENT_GOAL_YEARS}')
    partially_extended,_=edit_request(recurring,f'평가기간 30개월 {REPEAT_MONTHS} {KEEP_CURRENT_GOAL_YEARS}')
    explicit,_=edit_request(request(),'첫해와 둘째 해 각각 NOx 최소 100kg을 달성해줘.')
    for plan in (pinned,partially_extended,explicit):
        amended,_=edit_request(plan,f'평가기간 4년 {REPEAT_MONTHS}')
        assert [row['month'] for row in amended['targets']]==[11,23]
    assert not pinned['provenance'].get('recurring_year_targets')


def test_shortening_requests_confirmation_for_generated_rows_and_preserves_dated_targets():
    from clicomap.assistant.pathway_horizon import RecurringGoalsHorizonQuestion

    recurring,_=edit_request(request(36),'매년 NOx 최소 100kg을 최소비용으로 달성해줘.')
    with pytest.raises(RecurringGoalsHorizonQuestion) as error:
        edit_request(recurring,'평가기간 2년')
    assert error.value.choices==[APPLY_COMPLETE_YEAR_GOALS,'기간 변경 취소']
    clipped,_=edit_request(recurring,f'평가기간 2년 {APPLY_COMPLETE_YEAR_GOALS}')
    assert [row['month'] for row in clipped['targets']]==[11,23]
    with pytest.raises(ValueError,match='기간 안에 들어오는 감축 목표'):
        edit_request(recurring,f'평가기간 6개월 {APPLY_COMPLETE_YEAR_GOALS}')
    specific,_=edit_request(recurring,'셋째 해 NOx 목표는 100kg으로 별도 적용해줘.')
    with pytest.raises(ValueError,match='기록은 삭제하지'):
        edit_request(specific,f'평가기간 2년 {APPLY_COMPLETE_YEAR_GOALS}')


def test_shared_duration_keeps_separate_authored_choices_for_schedule_and_floor(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.conversation import new_state, respond
    from clicomap.assistant.conversation_state import calculation_source
    from clicomap.reporting.calculation_record import build

    calls=[]
    def confirm(_prompt,body,_schema,**_kwargs):
        calls.append(body)
        return {'input_ids':[row['id'] for row in body['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',confirm)
    plan,_=edit_request(request(36),'첫해 10월과 마지막 해 1월만 신규 지원; 매년 NOx 최소 100kg을 달성해줘.')
    state=calculate(new_state(),plan)
    opening='그럼 4년으로 바꿔줘.'
    def send(text,base):
        return respond(base,text,{'regions':[]},use_llm=True,config=object(),today='2026-12-03')
    state=send(REPEAT_MONTHS,send(opening,state))
    assert MOVE_FINAL_YEAR in state['clarification']['choices']
    state=send(MOVE_FINAL_YEAR,state)
    assert APPLY_COMPLETE_YEAR_GOALS in state['clarification']['choices'] and not calls
    done=send(APPLY_COMPLETE_YEAR_GOALS,state)
    trace=calculation_source(done)['confirmed_inputs']
    assert len(calls)==1 and len(trace)==5 and all(row['quote']==opening for row in trace)
    assert [row['scope_quote'] for row in trace]==[APPLY_COMPLETE_YEAR_GOALS,MOVE_FINAL_YEAR,MOVE_FINAL_YEAR,
                                                  APPLY_COMPLETE_YEAR_GOALS,APPLY_COMPLETE_YEAR_GOALS]
    assert [row['value'] for row in trace]==[48,'relative','2027-10, 2030-01','repeat',100.]
    inputs,equations,outputs=build(done['result'])
    assert inputs[0].label==equations[0].label==outputs[0].label=='4년차 NOx'
    assert '36 → 48개월 연장으로 추가' in inputs[0].expression and '12개월 합계' in equations[0].expression
    pinned=send(KEEP_CURRENT_GOAL_YEARS,state)
    rows=calculation_source(pinned)['confirmed_inputs']
    assert [row['value'] for row in rows][-4:]==['fixed',100.,100.,100.]
    assert all(row['scope_quote']==KEEP_CURRENT_GOAL_YEARS for row in rows[-4:])
