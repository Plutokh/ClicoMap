from math import isclose

import pytest

from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.short_comparison import INDUSTRY,VEHICLE
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.reporting.emission_review import columns,scope_for
from test_comparison_focus_return import case
from test_pair_assessment_calendar import accepted,scenario
from test_saved_emissions_lookup import ask,saved


@pytest.mark.parametrize(('question','field'),[
    ('사업장 PM2.5 직접 배출 순감축률은 12%로 바꾸고 차량 총지출을 보여줘.','gross'),
    ('차량 총지출만 보여주고 사업장 PM2.5 직접 배출 순감축률은 12%로 수정해줘.','gross'),
    ('사업장 PM2.5 직접 배출 순감축률은 12%로 바꾸고 차량 운영비를 보여줘.','operating'),
])
def test_effect_change_does_not_take_its_policy_from_the_lookup(saved,question,field):
    before,resources=saved
    result=ask(resources,question,before,llm=True)
    assert not result['clarification'] and result['interpreter']=='compatible_llm'
    doc=result['result']['document']
    source={row['id']:row for row in doc['request']['candidates']}
    assert source[INDUSTRY]['effects']['PM2.5']['reduction_pct']==12
    assert source[VEHICLE]['effects']['PM2.5']['reduction_pct']==20
    assert doc['primary_pollutant']=='NOx' and doc['request']['budget_million']==20
    assert [row['active_days'] for row in source.values()]==[5,2]
    scope=scope_for(result,result['result'])
    assert (scope['ids'],scope['species'],scope['financials'])==([VEHICLE],[],[field])
    assert '사업장' not in result['messages'][-1]['content']
    applied,formulas,outputs=columns(result['result'],scope)
    assert '적용 12%' in applied[-1].expression
    assert '1,095 × (2/365) × 12 ÷ 100' in formulas[-1].expression
    assert outputs[-1].label=='변경 적용 · 사업장 가동조정 · PM2.5' and outputs[-1].expression=='0.72 t'
    evidence={row['key']:row for row in calculation_source(result)['confirmed_inputs']}
    assert evidence['industrial_pm25_pct']['quote'] in question
    assert '차량' not in evidence['industrial_pm25_pct']['quote']


@pytest.mark.parametrize('question',[
    '후보에서 차량 운행제한을 제외하고 사업장의 PM2.5 감축량을 보여줘.',
    '차량 운행제한은 후보에서 빼고 사업장 PM2.5만 알려줘.',
])
def test_roster_change_is_distinct_from_a_read_only_filter(saved,question):
    before,resources=saved
    peek=ask(resources,'차량 말고 사업장 PM2.5만 보여줘.',before,llm=True)
    assert peek['result']==before['result']
    after=ask(resources,question,peek,llm=True)
    assert not after['clarification'] and after['interpreter']=='compatible_llm'
    assert after['fields']['excluded_policies']==VEHICLE
    assert [row['id'] for row in after['result']['document']['candidates']]==['baseline',INDUSTRY]
    assert scope_for(after,after['result'])['ids']==[INDUSTRY]


@pytest.mark.parametrize(('question','species','cost'),[
    ('차량 NOx 감축량과 사업장 PM2.5 감축량을 바꾸지 말고 차량 운영비만 보여줘.',[],['operating']),
    ('기존 사업장 PM2.5 9%가 맞는지 확인하고 차량 운영비를 보여줘.',['PM2.5'],['operating']),
])
def test_keep_or_verify_wording_does_not_run_a_calculation(saved,monkeypatch,question,species,cost):
    before,resources=saved
    def forbidden(*args,**kwargs):
        pytest.fail('A read-only request entered the engine')
    monkeypatch.setattr('clicomap.planning.integrated_policy.assess',forbidden)
    after=ask(resources,question,before,llm=True)
    assert after['interpreter']=='compatible_llm' and after['extraction']['read_only']
    assert after['result']==before['result'] and after['fields']==before['fields']
    scope=scope_for(after,after['result'])
    assert (scope['species'],scope['financials'])==(species,cost)
    if species:
        assert '적용 비율 10%' in after['messages'][-1]['content']


@pytest.mark.parametrize(('reply','vehicle_value'),[('사업장이요.',None),('둘 다요.',12.)])
def test_rate_owner_reply_uses_the_held_number_and_saved_display(saved,tmp_path,reply,vehicle_value):
    before,resources=saved
    question='PM2.5 직접 배출 순감축률은 12%로 바꾸고 차량 총지출을 보여줘.'
    pending=ask(resources,question,before,llm=True)
    assert not pending['result'] and pending['pending_recheck']['origin']=='comparison_rate_owner'
    assert pending['fields']['industrial_pm25_pct']==10 and 'pm25_pct' not in pending['fields']
    if reply=='사업장이요.':
        for _ in range(22):
            pending=ask(resources,'고양이 사진 보여줘.',pending)
        assert all(question not in turn['content'] for turn in pending['messages'])
    store=HistoryStore(tmp_path/'conversations.sqlite')
    owner,thread=new_id(),new_id()
    store.save(owner,thread,pending,{},pending['messages'])
    after=ask(resources,reply,store.load(owner,thread)['state'],llm=True)
    assert after['result'] and not after['clarification'] and after['interpreter']=='compatible_llm'
    assert after['fields']['industrial_pm25_pct']==12 and after['fields'].get('vehicle_pm25_pct')==vehicle_value
    scope=scope_for(after,after['result'])
    assert (scope['ids'],scope['species'],scope['financials'])==([VEHICLE],[],['gross'])
    evidence={row['key']:row for row in calculation_source(after)['confirmed_inputs']}
    assert evidence['industrial_pm25_pct']['quote']==reply
    assert all(quote in question for quote in evidence['industrial_pm25_pct']['context_quotes'])


@pytest.mark.parametrize('valid_unit',[True,False])
def test_operating_cost_scope_and_daily_unit_are_kept_through_calculation(saved,valid_unit):
    before,resources=saved
    unit='일' if valid_unit else '년'
    question=f'사업장 운영비를 40만원/{unit}로 올리고 차량 NOx 감축량을 보여줘.'
    after=ask(resources,question,before,llm=True)
    if not valid_unit:
        assert not after['result'] and after['pending_recheck']['keys']==['industrial_operating']
        assert after['fields']['industrial_operating']==.3
        ambiguous=ask(resources,'40만원',after,llm=True)
        assert ambiguous['pending_recheck']['keys']==['industrial_operating']
        assert ambiguous['fields']['budget_million']==20
        after=ask(resources,'40만원/일',ambiguous,llm=True)
    assert not after['clarification'] and after['interpreter']=='compatible_llm'
    result=after['result']
    scope=scope_for(after,result)
    assert (scope['ids'],scope['species'],scope['financials'])==([VEHICLE],['NOx'],[])
    assert after['fields']['industrial_operating']==.4 and after['fields']['operating']==.2
    assert isclose(result['document']['candidates'][1]['gross_cost_million'],4.8)
    _,steps,outputs=columns(result,scope)
    assert steps[-1].expression=='40 만원/일 × 2일'
    assert outputs[-1].expression=='40 만원/일 · 기간 합계 80 만원'
    evidence={row['key']:row for row in calculation_source(after)['confirmed_inputs']}
    assert '40만원/일' in evidence['industrial_operating']['quote']
    if not valid_unit:
        assert evidence['industrial_operating']['context_quotes']==[question]


@pytest.mark.parametrize(('reply','budget','rate'),[
    ('사업장에 적용해 주세요.',20,12),
    ('사업장 쪽이요.',20,12),
    ('사업장이요. 예산은 1천만원으로 줄여줘.',10,12),
    ('사업장에 적용하고 예산은 1천만원으로 줄여줘.',10,12),
    ('예산은 1천만원으로 줄여줘. 사업장에 적용해 주세요.',10,12),
    ('사업장으로 하고 PM2.5는 14%로 정정할게.',20,14),
    ('사업장에 14%로 적용해 줘.',20,14),
    ('사업장 PM2.5 14%로 적용해 줘.',20,14),
])
def test_policy_confirmation_composes_with_new_inputs(saved,reply,budget,rate):
    before,resources=saved
    question='PM2.5 직접 배출 순감축률은 12%로 바꾸고 차량 총지출을 보여줘.'
    pending=ask(resources,question,before,llm=True)
    after=ask(resources,reply,pending,llm=True)
    assert after['result'] and not after['clarification'] and after['interpreter']=='compatible_llm'
    assert after['fields']['industrial_pm25_pct']==rate and 'vehicle_pm25_pct' not in after['fields']
    assert after['fields']['budget_million']==budget
    scope=scope_for(after,after['result'])
    assert (scope['ids'],scope['species'],scope['financials'])==([VEHICLE],[],['gross'])
    inputs,steps,outputs=columns(after['result'],scope)
    assert any(f'적용 {rate}%' in row.expression for row in inputs)
    assert any(f'× {rate} ÷ 100' in row.expression for row in steps)
    if budget==10:
        assert any(row.label=='변경 적용 · 총지출 예산 한도' and row.expression=='1,000 만원' for row in outputs)
    evidence={row['key']:row for row in calculation_source(after)['confirmed_inputs']}
    rate_row=evidence['industrial_pm25_pct']
    assert rate_row['quote'] in reply and rate_row['value']==rate
    if rate==14 and '정정' in reply:
        assert '14%' in rate_row['quote'] and all(quote in reply for quote in rate_row['context_quotes'])
    else:
        assert all(quote in question for quote in rate_row['context_quotes'])
        if rate==14:
            assert '14%' in rate_row['quote']
    if budget==10:
        assert '예산' in evidence['budget_million']['quote'] and evidence['budget_million']['value']==10


@pytest.mark.parametrize('correct_unit',[True,False])
def test_daily_cost_confirmation_accepts_separate_budget_edit(saved,correct_unit):
    before,resources=saved
    question='사업장 운영비를 40만원/년으로 올리고 차량 NOx 감축량을 보여줘.'
    pending=ask(resources,question,before,llm=True)
    unit='하루 ' if correct_unit else ''
    after=ask(resources,f'{unit}40만원으로 하고 예산은 1천만원으로 줄여줘.',pending,llm=True)
    if not correct_unit:
        assert not after['result'] and after['pending_recheck']['keys']==['industrial_operating']
        assert after['fields']['budget_million']==10 and after['fields']['industrial_operating']==.3
        after=ask(resources,'40만원/일',after,llm=True)
    assert after['result'] and not after['clarification'] and after['interpreter']=='compatible_llm'
    assert (after['fields']['budget_million'],after['fields']['industrial_operating'])==(10,.4)
    scope=scope_for(after,after['result'])
    assert (scope['ids'],scope['species'])==([VEHICLE],['NOx'])
    evidence={row['key']:row for row in calculation_source(after)['confirmed_inputs']}
    assert evidence['industrial_operating']['context_quotes']==[question]
    _,steps,outputs=columns(after['result'],scope)
    assert any(row.expression=='40 만원/일 × 2일' for row in steps)
    assert any(row.label=='변경 적용 · 총지출 예산 한도' and row.expression=='1,000 만원' for row in outputs)


def test_cancelling_only_the_pending_rate_preserves_the_saved_result(saved,monkeypatch):
    before,resources=saved
    pending=ask(resources,'PM2.5 직접 배출 순감축률은 12%로 바꾸고 차량 총지출을 보여줘.',before,llm=True)
    def forbidden(*args,**kwargs):
        pytest.fail('Cancelling an unconfirmed change must not run the engine')
    monkeypatch.setattr('clicomap.planning.integrated_policy.assess',forbidden)
    after=ask(resources,'이번 감축률 변경은 취소해줘. 차량 비용만 보고 싶어.',pending,llm=True)
    assert after['result']==before['result'] and after['fields']==before['fields']
    assert after['result_revision']==before['revision'] and calculation_source(after)==calculation_source(before)
    assert not after['clarification'] and 'pending_recheck' not in after
    assert after['interpreter']=='compatible_llm' and after['extraction']['read_only']
    assert '보류 중이던 변경을 취소했습니다' in after['messages'][-1]['content']


def test_cancelling_the_pending_rate_keeps_a_separate_budget_edit(saved):
    before,resources=saved
    pending=ask(resources,'PM2.5 직접 배출 순감축률은 12%로 바꾸고 차량 총지출을 보여줘.',before,llm=True)
    revised=ask(resources,'예산은 1천만원으로 줄여줘.',pending,llm=True)
    assert revised['pending_recheck']['origin']=='comparison_rate_owner' and revised['fields']['budget_million']==10
    after=ask(resources,'이번 감축률 변경은 취소하고 차량 비용만 보여줘.',revised,llm=True)
    assert not after['clarification'] and after['result']
    assert after['fields']['industrial_pm25_pct']==10 and after['fields']['budget_million']==10
    assert after['result']['document']['request']['budget_million']==10
    assert scope_for(after,after['result'])['ids']==[VEHICLE]


def test_daily_prefix_after_the_label_and_colloquial_edit_keep_candidate_roles(saved):
    before,resources=saved
    text='사업장 운영비는 일당 40만원, 차량 NOx 순감축률은 22%로 바꿔주고 산업 NOx 감축량도 보여줘.'
    after=ask(resources,text,before,llm=True)
    assert after['result'] and not after['clarification'] and after['interpreter']=='compatible_llm'
    assert after['fields']['industrial_operating']==.4 and after['fields']['vehicle_nox_pct']==22
    assert after['fields']['industrial_nox_pct']==15
    scope=scope_for(after,after['result'])
    assert (scope['ids'],scope['species'])==([INDUSTRY],['NOx'])
    evidence={row['key']:row for row in calculation_source(after)['confirmed_inputs']}
    assert evidence['vehicle_nox_pct']['value']==22 and evidence['industrial_operating']['value']==.4
    assert evidence['vehicle_nox_pct']['quote']=='차량 NOx 순감축률은 22%로 바꿔주고'
    assert evidence['industrial_operating']['quote']=='사업장 운영비는 일당 40만원'


def test_conflicting_cost_periods_hold_only_the_unresolved_cost(saved):
    before,resources=saved
    text='사업장 운영비는 일당 40만원/년으로 바꾸고 차량 NOx 감축량을 보여줘.'
    after=ask(resources,text,before,llm=True)
    assert not after['result'] and after['pending_recheck']['keys']==['industrial_operating']
    assert after['fields']['industrial_operating']==.3 and after['fields']['budget_million']==20
