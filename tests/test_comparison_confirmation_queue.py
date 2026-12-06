import pytest

from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.short_comparison import INDUSTRY,VEHICLE
from clicomap.assistant.structured_retry import checklist,to_question
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.reporting.emission_review import columns,scope_for
from test_comparison_focus_return import case
from test_pair_assessment_calendar import accepted,scenario
from test_saved_emissions_lookup import ask,saved


QUESTION=('PM2.5 직접 배출 순감축률은 12%로 바꾸고 사업장 운영비를 40만원/년으로 바꾼 뒤 '
          '차량 총지출을 보여줘.')


def unresolved(state):
    pending=state['pending_recheck']
    return {key for entry in pending['comparison_checks'] for key in entry['keys']}


def fail_calculation(*args,**kwargs):
    pytest.fail('Unresolved inputs must not enter the engine')


@pytest.mark.parametrize('first_is_rate',[True,False])
def test_rate_scope_and_daily_cost_can_be_resolved_in_either_order(saved,monkeypatch,tmp_path,first_is_rate):
    before,resources=saved
    owner_reply,cost_reply='사업장에 적용해 주세요.','40만원/일로 바꿔줘.'
    first,second=(owner_reply,cost_reply) if first_is_rate else (cost_reply,owner_reply)
    with monkeypatch.context() as context:
        context.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
        pending=ask(resources,QUESTION,before,llm=True)
        assert not pending['result'] and unresolved(pending)=={'pm25_pct','industrial_operating'}
        assert 'pm25_pct' not in pending['fields']
        partial=ask(resources,first,pending,llm=True)
        assert partial['interpreter']=='compatible_llm'
        assert not partial['result'] and unresolved(partial)==({'industrial_operating'} if first_is_rate else {'pm25_pct'})
        assert 'pm25_pct' not in partial['fields'] and 'vehicle_pm25_pct' not in partial['fields']
        assert partial['fields']['industrial_pm25_pct']==(12 if first_is_rate else 10)
        assert partial['fields']['industrial_operating']==(.3 if first_is_rate else .4)
    store=HistoryStore(tmp_path/'conversations.sqlite')
    owner,thread=new_id(),new_id()
    store.save(owner,thread,partial,{},partial['messages'])
    after=ask(resources,second,store.load(owner,thread)['state'],llm=True)
    assert after['result'] and not after['clarification'] and after['interpreter']=='compatible_llm'
    assert 'pending_recheck' not in after and 'pm25_pct' not in after['fields']
    request=after['result']['document']['request']
    candidates={row['id']:row for row in request['candidates']}
    assert candidates[INDUSTRY]['effects']['PM2.5']['reduction_pct']==12
    assert candidates[VEHICLE]['effects']['PM2.5']['reduction_pct']==20
    assert (candidates[INDUSTRY]['operating'],candidates[VEHICLE]['operating'])==(.4,.2)
    facts={row['key']:row for row in calculation_source(after)['confirmed_inputs']}
    assert facts['industrial_pm25_pct']['quote']==owner_reply
    assert facts['industrial_operating']['quote']==cost_reply
    scope=scope_for(after,after['result'])
    assert (scope['ids'],scope['financials'])==([VEHICLE],['gross'])
    _,steps,outputs=columns(after['result'],scope)
    assert any('× 12 ÷ 100' in row.expression for row in steps)
    assert any(row.expression=='40 만원/일 × 2일' for row in steps)
    assert outputs[0].expression=='600 만원'


def test_two_clarifications_and_an_independent_budget_fit_in_one_answer(saved):
    before,resources=saved
    pending=ask(resources,QUESTION,before,llm=True)
    after=ask(resources,'사업장에 적용하고 하루 40만원으로 하고 예산은 1천만원으로 줄여줘.',pending,llm=True)
    assert after['result'] and not after['clarification'] and after['interpreter']=='compatible_llm'
    assert (after['fields']['industrial_pm25_pct'],after['fields']['industrial_operating'],after['fields']['budget_million'])==(12,.4,10)
    facts={row['key']:row for row in calculation_source(after)['confirmed_inputs']}
    for key in ('industrial_pm25_pct','industrial_operating','budget_million'):
        assert key in facts
    _,_,outputs=columns(after['result'],scope_for(after,after['result']))
    assert any(row.label=='변경 적용 · 총지출 예산 한도' and row.expression=='1,000 만원' for row in outputs)


def test_single_cancellation_keeps_the_other_open_check(saved,monkeypatch):
    before,resources=saved
    with monkeypatch.context() as context:
        context.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
        pending=ask(resources,QUESTION,before,llm=True)
        held=ask(resources,'이번 감축률 변경은 취소해줘.',pending,llm=True)
        assert unresolved(held)=={'industrial_operating'} and not held['result']
        assert held['fields']['industrial_pm25_pct']==10 and 'pm25_pct' not in held['fields']
    after=ask(resources,'하루 40만원으로 적용해 줘.',held,llm=True)
    assert after['result'] and not after['clarification']
    assert after['fields']['industrial_pm25_pct']==10 and after['fields']['industrial_operating']==.4


def test_explicit_scope_on_another_clause_cannot_bind_an_unscoped_pollutant(saved,monkeypatch):
    before,resources=saved
    monkeypatch.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
    text='PM2.5 직접 배출 순감축률은 12%로 바꾸고 사업장 운영비를 일당 40만원으로 올리고 차량 총지출을 보여줘.'
    held=ask(resources,text,before,llm=True)
    assert held['fields']['industrial_operating']==.4 and not held['result']
    assert unresolved(held)=={'pm25_pct'} and 'pm25_pct' not in held['fields']


def test_structured_retry_lists_and_submits_both_pending_checks(saved):
    before,resources=saved
    pending=ask(resources,QUESTION,before,llm=True)
    rows=checklist(pending,resources['regions'])
    status={spec.key:status for spec,_,status in rows}
    assert status['comparison_rate_owner']==status['industrial_operating_krw']=='재확인 필요'
    question=to_question(rows,{'comparison_rate_owner':'사업장 가동조정','industrial_operating_krw':400000})
    after=ask(resources,question,pending,llm=True)
    assert after['result'] and not after['clarification'] and after['interpreter']=='compatible_llm'
    assert after['fields']['industrial_pm25_pct']==12 and after['fields']['industrial_operating']==.4


def test_selecting_and_excluding_the_same_policy_keeps_the_rate_pending(saved,monkeypatch):
    before,resources=saved
    monkeypatch.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
    pending=ask(resources,QUESTION,before,llm=True)
    held=ask(resources,'사업장에 적용하고 산업은 후보에서 제외해줘.',pending,llm=True)
    assert not held['result'] and unresolved(held)=={'pm25_pct','industrial_operating'}
    assert held['fields']['excluded_policies']==INDUSTRY and held['fields']['industrial_pm25_pct']==10
    assert held['clarification']['choices']==['차량 운행제한']


def test_candidate_changes_refresh_the_same_pending_question_and_form(saved,monkeypatch):
    before,resources=saved
    with monkeypatch.context() as context:
        context.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
        pending=ask(resources,QUESTION,before,llm=True)
        narrowed=ask(resources,'산업은 후보에서 제외해줘.',pending,llm=True)
        options=narrowed['clarification']['choices']
        field=next(spec for spec,_,_ in checklist(narrowed,resources['regions']) if spec.key=='comparison_rate_owner')
        assert options==['차량 운행제한'] and [label for _,label in field.options]==options
        restored=ask(resources,'사업장을 후보에 다시 포함해줘.',narrowed,llm=True)
        assert restored['clarification']['choices']==['차량 운행제한','사업장 가동조정','두 후보 모두']
        assert unresolved(restored)=={'pm25_pct','industrial_operating'}
    final=ask(resources,'사업장에 적용하고 하루 40만원으로 해 줘.',restored,llm=True)
    assert final['result'] and not final['clarification']
    assert final['fields']['industrial_pm25_pct']==12 and final['fields']['industrial_operating']==.4
    facts={row['key']:row for row in calculation_source(final)['confirmed_inputs']}
    assert 'PM2.5 직접 배출 순감축률은 12%로 바꾸고' in facts['industrial_pm25_pct']['context_quotes']


def test_queue_also_applies_when_the_user_does_not_request_a_particular_output(saved,monkeypatch):
    before,resources=saved
    monkeypatch.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
    text='PM2.5 감축률은 12%로 바꾸고 사업장 운영비는 연간 40만원으로 바꿔줘.'
    held=ask(resources,text,before,llm=True)
    assert not held['result'] and unresolved(held)=={'pm25_pct','industrial_operating'}
    assert 'pm25_pct' not in held['fields']


def test_a_correct_policy_answer_keeps_its_evidence_when_cost_unit_is_still_wrong(saved):
    before,resources=saved
    pending=ask(resources,QUESTION,before,llm=True)
    partial=ask(resources,'사업장에 적용하고 40만원/년으로 하고 예산은 1천만원으로 줄여줘.',pending,llm=True)
    assert not partial['result'] and partial['interpreter']=='compatible_llm' and unresolved(partial)=={'industrial_operating'}
    after=ask(resources,'40만원/일로 바꿔줘.',partial,llm=True)
    assert after['result'] and not after['clarification']
    facts={row['key']:row for row in calculation_source(after)['confirmed_inputs']}
    assert facts['industrial_pm25_pct']['quote']=='사업장에 적용하고'
    assert facts['budget_million']['value']==10 and facts['industrial_operating']['value']==.4


@pytest.mark.parametrize('lookup',[False,True])
def test_each_pollutant_waits_for_its_own_policy_without_running_the_model(saved,monkeypatch,tmp_path,lookup):
    before,resources=saved
    ending='바꾼 후 차량 총지출을 보여줘.' if lookup else '바꿔줘.'
    question='NOx 감축률은 12%로 바꾸고 PM2.5 감축률은 8%로 '+ending
    with monkeypatch.context() as context:
        context.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
        pending=ask(resources,question,before,llm=True)
        assert unresolved(pending)=={'nox_pct','pm25_pct'} and not pending['result']
        assert 'NOx 감축률 12%' in pending['clarification']['prompt']
        assert not {'reduction_pct','nox_pct','pm25_pct'}&pending['fields'].keys()
        partial=ask(resources,'PM2.5부터 차량에 적용해 주세요.',pending,llm=True)
        assert partial['interpreter']=='compatible_llm' and unresolved(partial)=={'nox_pct'}
        assert partial['fields']['vehicle_pm25_pct']==8 and partial['fields']['industrial_nox_pct']==15
    store=HistoryStore(tmp_path/'pollutants.sqlite')
    owner,thread=new_id(),new_id()
    store.save(owner,thread,partial,{},partial['messages'])
    final=ask(resources,'사업장에 적용해 주세요.',store.load(owner,thread)['state'],llm=True)
    assert final['result'] and final['interpreter']=='compatible_llm' and not final['clarification']
    assert (final['fields']['industrial_nox_pct'],final['fields']['vehicle_pm25_pct'],final['fields']['industrial_pm25_pct'])==(12,8,10)
    proof={row['key']:row for row in calculation_source(final)['confirmed_inputs']}
    assert proof['industrial_nox_pct']['context_quotes']==['NOx 감축률은 12%로 바꾸고']
    assert proof['vehicle_pm25_pct']['quote']=='PM2.5부터 차량에 적용해 주세요.'
    if lookup:
        scope=scope_for(final,final['result'])
        applied,equations,outputs=columns(final['result'],scope)
        assert len(applied)==len(equations)==len(outputs)==3
        assert any('365 × (5/365) × 8 ÷ 100' in row.expression for row in equations)
        assert any('1,095 × (2/365) × 12 ÷ 100' in row.expression for row in equations)
        assert {row.expression for row in outputs}=={'0.4 t','0.72 t','600 만원'}


def test_multiple_rate_form_rows_and_conflicting_reply_use_same_pollutant_keys(saved,monkeypatch):
    before,resources=saved
    initial='NOx 12%로 바꾸고 PM2.5 8%로 바꾸고 차량 총지출을 보여줘.'
    with monkeypatch.context() as context:
        context.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
        pending=ask(resources,initial,before,llm=True)
        fields=checklist(pending,resources['regions'])
        status={field.key:status for field,_,status in fields if field.key.startswith('comparison_rate_owner')}
        assert status==dict(comparison_rate_owner_nox_pct='재확인 필요',comparison_rate_owner_pm25_pct='재확인 필요')
        conflicting=ask(resources,'NOx는 사업장, NOx는 차량, PM2.5는 차량에 적용해 주세요.',pending,llm=True)
        assert unresolved(conflicting)=={'nox_pct'} and not conflicting['result']
        assert '여러 가지' in conflicting['clarification']['prompt']
        assert conflicting['fields']['vehicle_pm25_pct']==8
    packet=to_question(fields,dict(comparison_rate_owner_nox_pct='사업장 가동조정',comparison_rate_owner_pm25_pct='차량 운행제한'))
    final=ask(resources,packet,pending,llm=True)
    assert final['result'] and final['interpreter']=='compatible_llm'
    assert final['fields']['industrial_nox_pct']==12 and final['fields']['vehicle_pm25_pct']==8


def test_named_cancellation_removes_only_that_rate(saved,monkeypatch):
    before,resources=saved
    with monkeypatch.context() as context:
        context.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
        pending=ask(resources,'NOx 12%로 바꾸고 PM2.5 8%로 바꿔줘.',before,llm=True)
        held=ask(resources,'이번 PM2.5 감축률 변경은 취소해 줘.',pending,llm=True)
        assert not held['result'] and unresolved(held)=={'nox_pct'}
    final=ask(resources,'산업 쪽에 적용해 줘.',held,llm=True)
    assert final['result'] and not final['clarification']
    assert final['fields']['industrial_nox_pct']==12 and 'vehicle_pm25_pct' not in final['fields']
