from math import isclose

import pandas as pd
import pytest

from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.conversation_models import comparison, validate_result
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.provider import Connection
from clicomap.assistant.short_comparison import INDUSTRY, VEHICLE
from clicomap.reporting.calculation_record import build
from clicomap.scenarios.regional import POLICY_SECTORS


EXPOSURE = '같은 지역과 기간에서 주민 노출 농도 기준으로 바꿔줘.'
RETURN = '그 조건을 기존 계획에 반영해서 배출량과 사업비를 다시 계산해줘.'
PAIR_PROMPT = '서울 강남구 차량 운행제한과 사업장 가동조정의 비용과 NOx 배출을 일주일간 비교해줘.'
MOVE = '공통 평가 기간을 2026-11-16부터 2026-11-22까지로 바꿔줘.'
OPEN = '서울 강남구에서 2026-11-16부터 2026-11-22까지 차량 운행제한과 사업장 가동조정을 비교해줘. '
COSTS = ('차량 초기비 500만원, 차량 일당 운영비 20만원, 차량 일당 절감액 5만원. '
         '사업장 초기비 400만원, 사업장 일당 운영비 30만원, 사업장 일당 절감액 2만원.')
EFFECTS = '차량 활동량 20% 감소, 사업장 가동량 10% 감소. '


@pytest.fixture
def accepted(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',lambda _instructions,payload,_schema,**kw:
                        {'input_ids':[row['id'] for row in payload['source_inputs']]})


@pytest.fixture
def scenario():
    sectors=sorted(set(POLICY_SECTORS[VEHICLE])|set(POLICY_SECTORS['industrial_control']))
    resources={'regions':[dict(code='11680',name='서울특별시 강남구')],
               'capss':pd.DataFrame([dict(sgg_code='11680',year=2023,sector=name,nox_tpy=365.) for name in sectors])}
    fields=dict(region='11680',group='short',start='2026-11-09',days=7,
                vehicle_activity_pct=20.,industrial_activity_pct=10.,budget_million=20.,
                investment=5.,operating=.2,savings=.05,
                industrial_investment=4.,industrial_operating=.3,industrial_savings=.02)
    result=comparison(fields,resources,PAIR_PROMPT,'2026-12-03')
    return {**new_state(),'route':'comparison','question':PAIR_PROMPT,'fields':fields,'result':result,'revision':1},resources


def ask(previous,text,resources,*,llm=False):
    return respond(previous,text,resources,today='2026-12-03',use_llm=llm,config=object() if llm else None)


def calculated(state):
    assert state['result'] and state['route']=='comparison',state['clarification']
    result=validate_result(state['result'])
    doc=result['document']
    return result,{row['id']:row for row in doc['request']['candidates']},{row['id']:row for row in doc['candidates']}


def test_first_question_binds_calendar_and_activity_to_each_policy(scenario,accepted):
    _,resources=scenario
    question=OPEN+'차량은 평일만 시행하고 도로 활동량 20% 감소, 사업장은 주말만 시행하고 가동량 10% 감소로 봐줘. '+COSTS
    state=respond(None,question,resources,today='2026-12-03',use_llm=True,config=Connection('','',''))
    result,inputs,outputs=calculated(state)
    assert state['interpreter']=='compatible_llm'
    assert [inputs[key]['active_days'] for key in (VEHICLE,INDUSTRY)]==[5,2]
    assert state['fields']['industrial_activity_pct']==10
    assert [outputs[key]['net_present_cost_million'] for key in (VEHICLE,INDUSTRY)]==pytest.approx([5.75,4.56])
    proof={row['key']:row['value'] for row in calculation_source(state)['confirmed_inputs']}
    assert proof[f'pair_{VEHICLE}_weekdays']==[0,1,2,3,4]
    assert proof[f'pair_{INDUSTRY}_weekdays']==[5,6]
    assert proof['industrial_activity_pct']==10
    _,formulas,outputs=build(result)
    assert any('400 + 2 × (30 − 2)' in row.expression for row in formulas)
    assert all(any(amount in row.expression for row in outputs) for amount in ('456 만원','575 만원'))


@pytest.mark.parametrize(('first','answer','expected','reason'),[
    (OPEN+'평일만 시행해줘. '+EFFECTS+COSTS,'차량',[5,7],'어디에'),
    ('서울 강남구 차량 운행제한과 사업장 가동조정을 일주일간 비교해줘. 차량은 평일만, 사업장은 주말만 시행. '
     +EFFECTS+COSTS,'2026-11-16',[5,2],'시작일'),
    (OPEN+'차량은 평일만, 사업장은 주말만 시행. ',EFFECTS+COSTS,[5,2],'감소율'),
])
def test_first_comparison_keeps_the_other_inputs_when_clarifying(scenario,accepted,first,answer,expected,reason):
    _,resources=scenario
    config=Connection('','','')
    pending=respond(None,first,resources,today='2026-12-03',use_llm=True,config=config)
    assert not pending['result'] and reason in pending['clarification']['prompt']
    state=respond(pending,answer,resources,today='2026-12-03',use_llm=True,config=config)
    _,inputs,outputs=calculated(state)
    assert state['interpreter']=='compatible_llm'
    assert [inputs[key]['active_days'] for key in (VEHICLE,INDUSTRY)]==expected
    assert [outputs[key]['net_present_cost_million'] for key in (VEHICLE,INDUSTRY)]==pytest.approx(
        [5+expected[0]*.15,4+expected[1]*.28])


def test_first_comparison_supports_two_date_ranges_inside_common_period(scenario):
    _,resources=scenario
    state=ask(None,OPEN+'차량은 2026-11-16부터 2026-11-18까지만, 사업장은 2026-11-21부터 2026-11-22까지만 시행. '
              +EFFECTS+COSTS,resources)
    _,inputs,_=calculated(state)
    assert inputs[VEHICLE]['active_dates']==['2026-11-16','2026-11-17','2026-11-18']
    assert inputs[INDUSTRY]['active_dates']==['2026-11-21','2026-11-22']


@pytest.mark.parametrize(('initial','question','reply','count','effect_field'),[
    (OPEN+'평일만 시행. '+EFFECTS+COSTS,'어디에','차량만요',(5,7),'industrial_activity_pct'),
    (OPEN.replace('서울 강남구에서 ','')+'차량은 평일만, 사업장은 주말만 시행. '+EFFECTS+COSTS,
     '어느 지역','서울 강남구',(5,2),'industrial_activity_pct'),
    (OPEN+'차량은 평일만, 사업장은 주말만 시행. 차량 활동량 20% 감소. '+COSTS,
     '사업장 활동량','10%',(5,2),'industrial_activity_pct'),
    (OPEN+'차량은 평일만, 사업장은 주말만 시행. 차량 활동량 20% 감소. '+COSTS,
     '사업장 활동량','10%로요.',(5,2),'industrial_activity_pct'),
    (OPEN+'차량은 평일만, 사업장은 주말만 시행. 차량 활동량 20% 감소. '+COSTS,
     '사업장 활동량','NOx 10%',(5,2),'industrial_nox_pct'),
])
def test_saved_partial_inputs_keep_original_confirmation_and_apply_the_reply(
        tmp_path,scenario,accepted,initial,question,reply,count,effect_field):
    from clicomap.dashboard.conversation_history import HistoryStore,new_id

    _,resources=scenario
    config=Connection('','','')
    state=respond(None,initial,resources,today='2026-12-03',use_llm=True,config=config)
    assert not state['result'] and question in state['clarification']['prompt']
    store=HistoryStore(tmp_path/'conversations.sqlite')
    profile,thread=new_id(),new_id()
    store.save(profile,thread,state,{},state['messages'])
    state=store.load(profile,thread)['state']
    answer=respond(state,reply,resources,today='2026-12-03',use_llm=True,config=config)
    result,inputs,outputs=calculated(answer)
    assert answer['interpreter']=='compatible_llm'
    assert tuple(inputs[key]['active_days'] for key in (VEHICLE,INDUSTRY))==count
    assert answer['fields'][effect_field]==10 and answer['fields']['vehicle_activity_pct']==20
    assert inputs[VEHICLE]['effects']['NOx']['method']=='shared_activity'
    assert inputs[VEHICLE]['effects']['NOx']['reduction_pct']==20
    proof={row['key']:row for row in calculation_source(answer)['confirmed_inputs']}
    for key in ('operating','industrial_operating','vehicle_activity_pct'):
        assert proof[key]['confirmed_turn']==state['revision'] and proof[key]['quote'] in initial
    assert proof[effect_field]['value']==10
    assert isclose(outputs[VEHICLE]['net_present_cost_million'],5+count[0]*.15)
    assert isclose(outputs[INDUSTRY]['net_present_cost_million'],4+count[1]*.28)


def test_an_explicit_new_question_does_not_inherit_prior_confirmation(scenario,accepted):
    _,resources=scenario
    config=Connection('','','')
    first=OPEN+'차량은 평일만, 사업장은 주말만 시행. 차량 활동량 20% 감소. '+COSTS
    pending=respond(None,first,resources,today='2026-12-03',use_llm=True,config=config)
    state=respond(pending,'새 질문입니다. '+OPEN+EFFECTS,resources,today='2026-12-03',use_llm=True,config=config)
    assert 'pending_confirmed_inputs' not in state
    assert 'operating' not in state['fields'] and 'industrial_operating' not in state['fields']
    assert not {'operating','industrial_operating'} & {
        row['key'] for row in (calculation_source(state) or {}).get('confirmed_inputs',[])}


def test_retrying_the_last_answer_does_not_discard_the_earlier_confirmations(scenario,accepted,monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import PROVIDER_RETRY_ACTION

    _,resources=scenario
    config=Connection('','','')
    initial=OPEN+'차량은 평일만, 사업장은 주말만 시행. 차량 활동량 20% 감소. '+COSTS
    pending=respond(None,initial,resources,today='2026-12-03',use_llm=True,config=config)
    assert not pending['result'] and '사업장 활동량' in pending['clarification']['prompt']
    confirm=provider.request_json

    def timeout(*args,**kwargs):
        raise provider.ProviderError('timeout')

    monkeypatch.setattr(provider,'request_json',timeout)
    rejected=respond(pending,'10%',resources,today='2026-12-03',use_llm=True,config=config)
    assert rejected['interpreter']=='llm_rejected' and not rejected['result']
    assert rejected['fields']==pending['fields']
    assert 'industrial_activity_pct' not in rejected['fields']
    monkeypatch.setattr(provider,'request_json',confirm)
    answer=respond(rejected,PROVIDER_RETRY_ACTION,resources,today='2026-12-03',use_llm=True,config=config)
    calculated(answer)
    proof={row['key']:row for row in calculation_source(answer)['confirmed_inputs']}
    assert proof['industrial_activity_pct']['quote']=='10%'
    assert proof['industrial_operating']['confirmed_turn']==pending['revision']


def test_common_window_can_move_without_changing_both_policies_impl(scenario,accepted):
    original,resources=scenario
    exposure=ask(original,EXPOSURE,resources)
    changed=ask(exposure,MOVE,resources)
    state=ask(changed,RETURN,resources,llm=True)
    result,inputs,outputs=calculated(state)
    expected=[f'2026-11-{day}' for day in range(16,23)]
    assert inputs[VEHICLE]['active_dates']==inputs[INDUSTRY]['active_dates']==expected
    assert result['document']['baseline']==original['result']['document']['baseline']
    assert outputs[VEHICLE]['net_present_cost_million']==original['result']['document']['candidates'][0]['net_present_cost_million']
    assert outputs[INDUSTRY]['net_present_cost_million']==original['result']['document']['candidates'][1]['net_present_cost_million']
    proof={row['key']:row['value'] for row in calculation_source(state)['confirmed_inputs']}
    assert proof['assessment_return_pair_window_start']=='2026-11-16'
    assert proof['assessment_return_pair_window_end']=='2026-11-22'


def test_independent_weekdays_cost_and_no_double_count_on_first_record(scenario,accepted):
    original,resources=scenario
    exposure=ask(original,EXPOSURE,resources)
    changed=ask(exposure,MOVE+' 차량은 평일만, 사업장은 토·일요일만 시행해줘.',resources)
    state=ask(changed,RETURN,resources,llm=True)
    result,inputs,outputs=calculated(state)
    road=list(range(16,21))
    assert inputs[VEHICLE]['active_dates']==[f'2026-11-{day}' for day in road]
    assert inputs[INDUSTRY]['active_dates']==['2026-11-21','2026-11-22']
    assert isclose(outputs[VEHICLE]['net_present_cost_million'],5.75)
    assert isclose(outputs[INDUSTRY]['net_present_cost_million'],4.56)
    ledger={(row['candidate_id'],row['pollutant']):row for row in result['document']['species_ledger']}
    assert isclose(outputs[VEHICLE]['reductions']['NOx'],ledger[VEHICLE,'NOx']['inventory_tpy']*5/365*.2)
    assert isclose(outputs[INDUSTRY]['reductions']['NOx'],ledger[INDUSTRY,'NOx']['inventory_tpy']*2/365*.1)
    proof={row['key']:row for row in calculation_source(state)['confirmed_inputs']}
    assert proof[f'assessment_return_pair_{VEHICLE}_weekdays']['value']==[0,1,2,3,4]
    assert proof[f'assessment_return_pair_{INDUSTRY}_weekdays']['value']==[5,6]
    assert '사업장은' in proof[f'assessment_return_pair_{INDUSTRY}_weekdays']['quote']
    given,formulas,numeric=build(result)
    assert [row.label for row in given[:2]]==['차량 운행제한 시행일수','사업장 가동조정 시행일수']
    assert '요일 제외 5' in formulas[1].expression and numeric[1].expression=='2 일'
    assert any('400 + 2 × (30 − 2)' in row.expression for row in formulas)
    assert {(row['정책'],row['날짜']) for row in result['tables']['정책별 일자별 시행 판단'] if row['상태']=='시행'}=={
        *[('차량 운행제한',f'2026-11-{day}') for day in road],
        ('사업장 가동조정','2026-11-21'),('사업장 가동조정','2026-11-22')}


def test_bare_owner_reply_retains_the_other_alternative_and_its_cost(scenario,accepted):
    original,resources=scenario
    exposure=ask(original,EXPOSURE,resources)
    need=ask(exposure,'평일만 시행해줘.',resources)
    assert not need['result'] and '어디에 적용' in need['clarification']['prompt']
    ready=ask(need,'차량만',resources)
    assert ready['result']['document']['context']['handoff_target']['policies']==[VEHICLE,INDUSTRY]
    inherited=ready['result']['tables']['이어받은 배출·비용 계산']
    assert next(row for row in inherited if row['정책']=='사업장 가동조정')['적용범위'].startswith('선택한 지역')
    done=ask(ready,RETURN,resources,llm=True)
    _,inputs,outputs=calculated(done)
    assert len(inputs[VEHICLE]['active_dates'])==5 and len(inputs[INDUSTRY]['active_dates'])==7
    assert inputs[INDUSTRY]['operating']==.3
    proof=next(row for row in calculation_source(done)['confirmed_inputs'] if row['key']==f'assessment_return_pair_{VEHICLE}_weekdays')
    assert proof['context_quotes']==['차량만']


def test_policy_specific_date_window_and_cost_change_do_not_leak(scenario,accepted):
    original,resources=scenario
    exposure=ask(original,EXPOSURE,resources)
    updated=ask(exposure,'사업장은 2026-11-11부터 2026-11-14까지만, 차량은 평일만 시행하고 2026-11-11일은 제외해줘.',resources)
    updated=ask(updated,'사업장은 일 운영비 40만원으로 하고 차량은 일 절감액 7만원으로 바꿔줘.',resources)
    done=ask(updated,RETURN,resources,llm=True)
    result,stats,outputs=calculated(done)
    assert result['document']['request']['start']=='2026-11-09'
    assert result['document']['request']['days']==7
    assert stats[INDUSTRY]['active_dates']==[f'2026-11-{day}' for day in range(11,15)]
    assert stats[VEHICLE]['active_dates']==[f'2026-11-{day:02d}' for day in (9,10,12,13)]
    assert stats[INDUSTRY]['operating']==.4 and stats[VEHICLE]['operating']==.2
    assert stats[INDUSTRY]['savings']==.02 and stats[VEHICLE]['savings']==.07
    assert isclose(outputs[INDUSTRY]['net_present_cost_million'],4+4*.38)


def test_shared_weekdays_require_scope_and_do_not_anchor_individual_dates(scenario):
    original,resources=scenario
    exposure=ask(original,EXPOSURE,resources)
    pending=ask(exposure,'공통 평가 기간은 2026-11-16부터 2026-11-22까지 평일만 적용해줘.',resources)
    assert '어디에 적용' in pending['clarification']['prompt']
    review=ask(pending,'차량만',resources)
    next_review=ask(review,'공통 평가 기간을 2026-11-23부터 2026-11-29까지로 옮겨줘.',resources)
    _,inputs,_=calculated(ask(next_review,RETURN,resources))
    assert inputs[VEHICLE]['active_dates']==[f'2026-11-{day}' for day in range(23,28)]
    assert inputs[INDUSTRY]['active_dates']==[f'2026-11-{day}' for day in range(23,30)]


def test_no_active_day_for_one_candidate_needs_only_that_policy_resolved(scenario):
    original,resources=scenario
    exposure=ask(original,EXPOSURE,resources)
    pending=ask(exposure,'공통 평가 기간은 2026-11-09부터 2026-11-13까지, 차량은 월·수요일만, 사업장은 주말만 시행해줘.',resources)
    assert '사업장 가동조정에 시행일이 없어요' in pending['clarification']['prompt']
    repaired=ask(pending,'사업장은 목요일만 시행해줘.',resources)
    _,inputs,_=calculated(ask(repaired,RETURN,resources))
    assert inputs[VEHICLE]['active_dates']==['2026-11-09','2026-11-11']
    assert inputs[INDUSTRY]['active_dates']==['2026-11-12']


def test_direct_edit_of_saved_comparison_only_changes_named_weekdays(scenario,accepted):
    original,resources=scenario
    changed=ask(original,'차량은 월·수·금요일로 바꿔줘.',resources,llm=True)
    _,inputs,_=calculated(changed)
    assert inputs[VEHICLE]['active_dates']==['2026-11-09','2026-11-11','2026-11-13']
    assert len(inputs[INDUSTRY]['active_dates'])==7
    assert any(row['key']==f'assessment_return_pair_{VEHICLE}_weekdays'
               for row in calculation_source(changed)['confirmed_inputs'])


def test_joint_execution_is_not_mistaken_for_an_alternatives_total(scenario,accepted):
    original,resources=scenario
    exposure=ask(original,EXPOSURE,resources)
    pending=ask(exposure,'같은 조건에서 차량과 사업장을 동시에 시행하는 합산 비용과 감축량을 다시 계산해줘.',resources)
    assert pending['result']==exposure['result'] and '공통 배출원' in pending['clarification']['prompt']
    state=ask(pending,'각각 비교',resources,llm=True)
    result,_,_=calculated(state)
    assert {row['id'] for row in result['document']['candidates']}=={VEHICLE,INDUSTRY}
    proof=next(row for row in calculation_source(state)['confirmed_inputs'] if row['key']=='assessment_return_outcome')
    assert proof['context_quotes']==['각각 비교']


def test_bare_start_reply_only_binds_unresolved_candidate_window(scenario):
    original,resources=scenario
    exposure=ask(original,EXPOSURE,resources)
    pending=ask(exposure,'사업장은 3일간 시행해줘.',resources)
    assert '사업장 가동조정' in pending['clarification']['prompt'] and '시작일' in pending['clarification']['prompt']
    review=ask(pending,'2026-11-12',resources)
    result,inputs,_=calculated(ask(review,RETURN,resources))
    assert result['document']['request']['start']=='2026-11-09'
    assert inputs[INDUSTRY]['active_dates']==['2026-11-12','2026-11-13','2026-11-14']
    assert len(inputs[VEHICLE]['active_dates'])==7
