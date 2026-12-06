from copy import deepcopy

import pytest

from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.grounded_reply import PROVIDER_RETRY_ACTION, provider_retry
from clicomap.assistant.pathway_conversation import calculate
from clicomap.assistant.pathway_intake import merge
from clicomap.planning.financing_contracts import is_payment_rule
from clicomap.planning.policy_pathways_v3 import promote
from clicomap.planning.policy_pathways_v4 import promote as promote_financing
from clicomap.reporting.calculation_record import build
from funding_support import fund
from pathway_support import policy, request


def _plan(*, shared=50_000, months=4):
    policies=[policy(months,id='industrial_filter',name='산업 방지시설',pool='factory',orders=[1,1]+[0]*(months-2)),
              policy(months,id='road_sweeper',name='도로 청소차',pool='roads',orders=[0,1]+[0]*(months-2))]
    plan=promote(request(months,mode='evaluate',policies=policies,budget_krw=[50_000+shared]*months))
    plan['policies'][0]['fixed_opex_krw']=[200]*months
    plan['funds']=[dict(fund('district',[50_000]*months),name='구비'),dict(fund('shared',[shared]*months),name='공통 재원')]
    return plan


def _turn(state,text,*,today='2026-12-03',**kwargs):
    return respond(state,text,{},today=today,**kwargs)


def _select(_instructions,payload,_schema,**_kwargs):
    return {'input_ids':[row['id'] for row in payload['source_inputs']]}


def test_explicit_account_scope_and_first_screen_match_the_allocation_ledger():
    plan=_plan()
    state=_turn(calculate(new_state(),plan),'2027년 2월 산업 방지시설의 설치비 전액을 공통 계정에서 집행해줘.')
    result=state['result']
    doc=result['document']
    assert doc['request']['funds']==plan['funds'] and doc['request']['budget_krw']==plan['budget_krw']
    rule=doc['request']['financing']['matching'][0]
    assert is_payment_rule(rule)
    assert (rule['policies'],rule['components'],rule['from_month'],rule['through_month'],rule['shares'])==(
        ['industrial_filter'],['capex'],1,1,{'shared':1.})
    assert result['tables']['의무 매칭 검토']==[]
    assigned=result['tables']['지정 지급처 검토'][0]
    assert (assigned['계정'],assigned['필요비용_원'],assigned['지급_원'],assigned['미지급_원'])==('공통 재원',10_000,10_000,0)
    ledger=next(row for row in doc['allocation_ledger'] if row['fund']=='shared' and row['policy']=='industrial_filter'
                and row['component']=='capex' and row['month']==1)
    assert assigned['지급_원']==ledger['payment_krw']
    actual,formula,output=(column[0] for column in build(result))
    assert actual.label==formula.label==output.label
    assert '공통 재원 100%' in actual.expression and '10,000원 × 100%' in formula.expression
    assert '지정 계정 지급 10,000원 · 미지급 0원' in output.expression


def test_combined_confirmation_uses_each_original_value_and_keeps_the_clock(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    origin=calculate(new_state(),_plan())
    wording='다음 달 구비 대신 공통 계정에서 지출해줘.'
    held=_turn(origin,wording,today='2026-12-31')
    assert '어느 정책' in held['clarification']['prompt']
    assert held['fields']['pathway_request']==origin['fields']['pathway_request']
    irrelevant=_turn(held,'내일 선물은 뭘 살까?',today='2027-01-01')
    assert irrelevant['fields']==held['fields']
    result=_turn(irrelevant,'산업 방지시설, 설치비, 전액',today='2027-01-01',use_llm=True,config=object())
    assert result['result']['tables']['지정 지급처 검토'][0]['월']=='2027-01'
    evidence=calculation_source(result)['confirmed_inputs']
    assert [row['value'] for row in evidence]==['shared','industrial_filter','capex','2027-01',1.]
    assert [row['quote'] for row in evidence]==[wording,'산업 방지시설','설치비',wording,'전액']


@pytest.mark.parametrize('period,selected',[
    ('2027년 2월부터',[1,2,3]),('2027년 2월부터 2027년 2월까지',[1]),('2027년 2월·4월',[1,3]),
])
def test_calendar_and_named_non_preset_policy_apply_to_the_intended_months(period,selected):
    result=_turn(calculate(new_state(),_plan()),f'{period} 도로 청소차의 운영비를 구비에서 지급해줘.')['result']
    assert result
    doc=result['document']
    rows=[row for row in doc['matching_ledger'] if is_payment_rule(doc['request']['financing']['matching'][row['rule']])]
    assert {row['from_month'] for row in rows}==set(selected)
    assert {row['components'][0] for row in rows}=={'variable_opex','fixed_opex'}
    assert {row['policies'][0] for row in rows}=={'road_sweeper'}


def test_existing_user_route_is_updated_only_for_the_newly_named_cells():
    state=calculate(new_state(),_plan())
    before=_turn(state,'전체 기간 산업 방지시설 운영비를 공통 계정에서 지급해줘.')
    after=_turn(before,'2027년 2월 산업 방지시설 고정 관리비는 구비에서 지급해줘.')
    data=after['result']['tables']['지정 지급처 검토']
    assert len(data)==8
    changed=[row for row in data if row['계정']=='구비']
    assert len(changed)==1 and (changed[0]['비용'],changed[0]['월'],changed[0]['지급_원'])==('고정 관리비','2027-02',400.)
    assert any(row['계정']=='공통 재원' and row['비용']=='고정 관리비' and row['월']=='2027-03' for row in data)


def test_shortfall_is_reported_even_when_other_accounts_have_cash():
    result=_turn(calculate(new_state(),_plan(shared=0)),
                 '2027년 2월 산업 방지시설의 설치비 100%를 공통 계정에서 집행해줘.')['result']
    row=result['tables']['지정 지급처 검토'][0]
    assert row['지급_원']==0 and row['미지급_원']==10_000
    assert result['document']['status']=='specified_plan_violates_constraints'
    assert '미지급 10,000원' in build(result)[2][0].expression
    assert result['summary'].startswith('지급처를 지정한 비용 중 모형상 지급 0원 · 미지급 10,000원.')


def test_existing_matching_and_other_confirmed_inputs_are_protected():
    plan=promote_financing(_plan())
    plan['financing']['matching']=[dict(policies=['industrial_filter'],components=['capex'],from_month=0,through_month=3,
        timing='monthly',scope='per_policy',cost_basis='each_component',shares={'district':.6,'shared':.4},basis='합성 의무 매칭')]
    origin=calculate(new_state(),plan)
    held=_turn(origin,'2027년 2월 산업 방지시설 설치비를 공통 계정에서 지급해줘.')
    assert not held['result'] and '기존 매칭' in held['clarification']['prompt']
    assert held['fields']['pathway_request']==origin['fields']['pathway_request']
    permitted=_turn(held,'2027년 2월 산업 방지시설 고정 관리비는 공통 계정에서 지급해줘.')
    assert permitted['result']['document']['request']['financing']['matching'][0]==plan['financing']['matching'][0]
    assert len(permitted['result']['tables']['의무 매칭 검토'])==4


def test_source_snapshot_and_payment_route_survive_later_grant_amendment():
    state=new_state()
    state['fields']['pathway_draft']=merge({},'재원별 매칭비율 없음. 전액 집행 의무 없음. 시비는2027년1월에6만원 교부. 구비는2027년1월에4만원 교부. 시비는전체 기간 이월 가능. 구비는전체 기간 이월 가능.')
    plan=request(4,budget_krw=[100_000,0,0,0],mode='evaluate',policies=[policy(4,id='industrial_filter',name='산업 방지시설',orders=[1,1,0,0])])
    initial=calculate(state,plan)
    routed=_turn(initial,'2027년 2월 산업 방지시설 설치비는 구비에서 지급해줘.')
    assert not routed['clarification']
    original=deepcopy(routed['result']['document']['request'])
    amended=_turn(routed,'내년 2월 시비 교부액은 3만원으로 바꿔줘.')
    updated=amended['result']['document']['request']
    assert original['financing']==updated['financing']
    assert updated['provenance']['conversation_source_funding']['grants']['city']=={'2027-01':60_000,'2027-02':30_000}
    assert amended['result']['tables']['지정 지급처 검토'][0]['지급_원']==10_000


def test_rejected_llm_selection_preserves_the_existing_calculation(monkeypatch):
    origin=calculate(new_state(),_plan())
    question='내년 2월 산업 방지시설 설치비를 공통 계정에서 지급해줘.'
    monkeypatch.setattr('clicomap.assistant.provider.request_json',lambda *_args,**_kwargs:{'input_ids':['unknown']})
    held=_turn(origin,question,today='2026-12-31',use_llm=True,config=object())
    assert held['result']==origin['result'] and provider_retry(held)
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    done=_turn(held,PROVIDER_RETRY_ACTION,today='2027-01-01',use_llm=True,config=object())
    assert done['result']['tables']['지정 지급처 검토'][0]['월']=='2027-02'
    assert all(row['quote']==question for row in calculation_source(done)['confirmed_inputs'])


@pytest.mark.parametrize('ambiguous',['50~100%', '100% 이상', '+100%', '2만원'])
def test_near_matches_do_not_turn_a_partial_or_fixed_payment_into_full_payment(ambiguous):
    origin=calculate(new_state(),_plan())
    held=_turn(origin,f'2027년 2월 산업 방지시설 설치비 중 {ambiguous}를 공통 계정에서 지급해줘.')
    assert not held['result'] and held['fields']['pathway_request']==origin['fields']['pathway_request']


def test_cost_subcomponent_requests_need_to_confirm_the_supported_cost_scope():
    origin=calculate(new_state(),_plan())
    held=_turn(origin,'2027년 2월 산업 방지시설 운영비 중 전력비를 공통 계정에서 지급해줘.')
    assert not held['result'] and '비용 항목 전체' in held['clarification']['prompt']
    final=_turn(held,'변동 운영비')
    assert final['result']['document']['request']['financing']['matching'][0]['components']==['variable_opex']


@pytest.mark.parametrize('connector',['와 ',' 그리고 ',', '])
def test_compound_payment_relates_each_policy_to_its_own_costs(connector):
    origin=calculate(new_state(),_plan())
    result=_turn(origin,f'2027년 2월 산업 방지시설 설치비{connector}도로 청소차 운영비를 공통 계정에서 지급해줘.')['result']
    rows=result['tables']['지정 지급처 검토']
    assert {(row['정책'],row['비용'],row['지급_원']) for row in rows}=={
        ('산업 방지시설','설치비',10_000.),('도로 청소차','가동 비례 운영비',100.),('도로 청소차','고정 관리비',0.)}
    columns=build(result)
    assert all([row.label.split(' · ')[0] for row in column[:2]]==['산업 방지시설','도로 청소차'] for column in columns)
    assert '설치비' in columns[0][0].expression and '운영비' in columns[0][1].expression
    assert '필요비용 10,000원 × 100%' in columns[1][0].expression and '필요비용 100원 × 100%' in columns[1][1].expression
    assert '지정 계정 지급 10,000원' in columns[2][0].expression and '지정 계정 지급 100원' in columns[2][1].expression


def test_only_the_missing_policy_cost_is_confirmed_with_original_scope(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    origin=calculate(new_state(),_plan())
    question='다음 달 산업 방지시설 설치비와 도로 청소차를 공통 계정에서 지급해줘.'
    held=_turn(origin,question,today='2026-12-31')
    assert '도로 청소차의 비용' in held['clarification']['prompt']
    done=_turn(held,'변동 운영비',today='2027-01-01',use_llm=True,config=object())
    rows=done['result']['tables']['지정 지급처 검토']
    assert {(row['정책'],row['비용'],row['월']) for row in rows}=={
        ('산업 방지시설','설치비','2027-01'),('도로 청소차','가동 비례 운영비','2027-01')}
    proof=[row for row in calculation_source(done)['confirmed_inputs'] if row['key'].endswith('_cost')]
    assert [(row['value'],row['scope_quote']) for row in proof]==[('capex',question),('variable_opex',question)]
    assert '산업 방지시설 설치비' in proof[0]['quote'] and proof[1]['quote']=='변동 운영비'


@pytest.mark.parametrize('clause',[
    '2027년 2월 산업 방지시설 설치비 3월 도로 청소차 운영비',
    '2027년 2월 산업 방지시설 설치비와 3월, 도로 청소차 운영비',
    '2027년 2월 설치비는 산업 방지시설, 운영비는 도로 청소차',
    '2027년 2월 산업 방지시설 설치비 또는 도로 청소차 운영비',
])
def test_compound_requests_with_unclear_relationships_cannot_gain_scope(clause):
    origin=calculate(new_state(),_plan())
    held=_turn(origin,clause+'를 공통 계정에서 지급해줘.')
    assert not held['result'] and held['fields']['pathway_request']==origin['fields']['pathway_request']


def test_shared_cost_prefix_or_suffix_uses_the_same_cost_for_both_policies():
    origin=calculate(new_state(),_plan())
    for phrase in ('산업 방지시설과 도로 청소차 설치비를', '설치비는 산업 방지시설과 도로 청소차 모두',
                   '산업 방지시설하고 도로 청소차 설치비를','산업 방지시설랑 도로 청소차 설치비를'):
        state=_turn(origin,'2027년 2월 '+phrase+' 공통 계정에서 지급해줘.')
        rows=state['result']['tables']['지정 지급처 검토']
        assert {row['정책'] for row in rows}=={'산업 방지시설','도로 청소차'}
        assert {row['비용'] for row in rows}=={'설치비'}


def test_grouped_payment_does_not_apply_the_other_side_if_one_conflicts():
    plan=promote_financing(_plan())
    plan['financing']['matching']=[dict(policies=['road_sweeper'],components=['variable_opex'],from_month=1,through_month=1,
        timing='monthly',scope='per_policy',cost_basis='each_component',shares={'district':.6,'shared':.4},basis='합성 의무 매칭')]
    origin=calculate(new_state(),plan)
    held=_turn(origin,'2027년 2월 산업 방지시설 설치비와 도로 청소차 운영비를 공통 계정에서 지급해줘.')
    assert '기존 매칭' in held['clarification']['prompt'] and not held['result']
    assert held['fields']['pathway_request']==origin['fields']['pathway_request']


@pytest.mark.parametrize(('phrase','industrial','road'),[
    ('2027년 2월 산업 방지시설 설치비와 3월 도로 청소차 운영비를',{'2027-02'},{'2027-03'}),
    ('2027년 4월 도로 청소차 운영비 그리고 2월 산업 방지시설 설치비를',{'2027-02'},{'2027-04'}),
    ('산업 방지시설 설치비는 2027년 2월에, 도로 청소차 운영비는 3월에',{'2027-02'},{'2027-03'}),
    ('산업 방지시설 설치비는 2027년 2월, 4월, 도로 청소차 운영비는 3월에',{'2027-02','2027-04'},{'2027-03'}),
    ('2027년 2월 산업 방지시설 설치비와 3월부터 도로 청소차 운영비를',{'2027-02'},{'2027-03','2027-04'}),
    ('내년에는 산업 방지시설 설치비를 2월, 도로 청소차 운영비를 3월에',{'2027-02'},{'2027-03'}),
])
def test_policy_scoped_periods_apply_exactly_to_their_own_costs(phrase,industrial,road):
    origin=calculate(new_state(),_plan())
    result=_turn(origin,phrase+' 공통 계정에서 지급해줘.')['result']
    rows=result['tables']['지정 지급처 검토']
    assert {(row['정책'],row['비용'],row['월']) for row in rows}=={
        *(('산업 방지시설','설치비',month) for month in industrial),
        *(('도로 청소차',cost,month) for month in road for cost in ('가동 비례 운영비','고정 관리비'))}
    given,formulas,outputs=build(result)
    for policy,selected in [('산업 방지시설',industrial),('도로 청소차',road)]:
        title=next(row.label for row in given[:2] if row.label.startswith(policy))
        assert all(month in title for month in selected)
        required=sum(row['필요비용_원'] for row in rows if row['정책']==policy)
        assert f'필요비용 {required:,.0f}원 × 100%' in next(row.expression for row in formulas if row.label==title)
        assert f'지정 계정 지급 {required:,.0f}원' in next(row.expression for row in outputs if row.label==title)


def test_month_only_confirmation_does_not_move_the_other_policy_or_change_its_cost(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    origin=calculate(new_state(),_plan())
    question='산업 방지시설 설치비, 2027년 3월 도로 청소차 운영비를 공통 계정에서 지급해줘.'
    held=_turn(origin,question)
    assert '산업 방지시설' in held['clarification']['prompt'] and '2027년 중 어느 달' in held['clarification']['prompt']
    done=_turn(held,'2월',use_llm=True,config=object())
    rows=done['result']['tables']['지정 지급처 검토']
    assert {(x['정책'],x['월']) for x in rows}=={('산업 방지시설','2027-02'),('도로 청소차','2027-03')}
    periods=[row for row in calculation_source(done)['confirmed_inputs'] if row['key'].endswith('_period')]
    assert [row['value'] for row in periods]==['2027-02','2027-03']
    assert (periods[0]['quote'],periods[0]['scope_quote'],periods[0]['context_quotes'])==('2월',question,['2027년 3월'])
    assert periods[1]['quote'].startswith('2027년 3월 도로 청소차')


def test_explicit_correction_is_scoped_to_the_policy_with_invalid_month(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    origin=calculate(new_state(),_plan())
    question='2027년 2월 산업 방지시설 설치비와 13월 도로 청소차 운영비를 공통 계정에서 지급해줘.'
    held=_turn(origin,question)
    assert '도로 청소차' in held['clarification']['prompt']
    assert held['fields']['pathway_request']==origin['fields']['pathway_request']
    state=_turn(held,'2027년 3월',use_llm=True,config=object())
    rows=state['result']['tables']['지정 지급처 검토']
    assert {(x['정책'],x['월']) for x in rows}=={('산업 방지시설','2027-02'),('도로 청소차','2027-03')}
    assert '확인한 적용 월 2027-03' in build(state['result'])[1][1].expression


def test_linked_year_and_date_proof_remain_attached_across_policies(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    initial=calculate(new_state(),_plan(months=15))
    opening='다음 달 산업 방지시설 설치비 그리고 다음 해 1월 도로 청소차를 공통 계정에서 지급해줘.'
    held=_turn(initial,opening,today='2027-11-30')
    assert '도로 청소차의 비용' in held['clarification']['prompt']
    state=_turn(held,'변동 운영비',today='2027-12-01',use_llm=True,config=object())
    values,steps,_=build(state['result'])
    assert '2027-12' in values[0].label and '2028-01' in values[1].label
    assert '2027-11 + 1개월 = 2027-12' in steps[0].expression
    assert '2027년 + 1년 = 2028년, 1월 → 2028-01' in steps[1].expression
    periods=[row for row in calculation_source(state)['confirmed_inputs'] if row['key'].endswith('_period')]
    assert [(row['value'],row['scope_quote']) for row in periods]==[('2027-12',opening),('2028-01',opening)]


def test_bare_months_in_a_multiyear_plan_can_share_a_single_confirmed_year(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    initial=calculate(new_state(),_plan(months=16))
    opening='2월 산업 방지시설 설치비와 3월 도로 청소차 운영비를 공통 계정에서 지급해줘.'
    held=_turn(initial,opening)
    assert not held['result'] and '공통으로 적용할 연도' in held['clarification']['prompt']
    state=_turn(held,'2028년',use_llm=True,config=object())
    rows=state['result']['tables']['지정 지급처 검토']
    assert {(row['정책'],row['월']) for row in rows}=={('산업 방지시설','2028-02'),('도로 청소차','2028-03')}
    proof=[row for row in calculation_source(state)['confirmed_inputs'] if row['key'].endswith('_period')]
    assert all(row['scope_quote']==opening and row['context_quotes']==['2028년'] for row in proof)


def test_matching_conflict_checks_the_month_bound_to_each_policy():
    plan=promote_financing(_plan())
    plan['financing']['matching']=[dict(policies=['road_sweeper'],components=['variable_opex'],from_month=1,through_month=1,
        timing='monthly',scope='per_policy',cost_basis='each_component',shares={'district':.6,'shared':.4},basis='합성 의무 매칭')]
    origin=calculate(new_state(),plan)
    accepted=_turn(origin,'2027년 2월 산업 방지시설 설치비와 3월 도로 청소차 운영비를 공통 계정에서 지급해줘.')
    assert len(accepted['result']['tables']['의무 매칭 검토'])==1
    held=_turn(origin,'2027년 3월 산업 방지시설 설치비와 2월 도로 청소차 운영비를 공통 계정에서 지급해줘.')
    assert not held['result'] and held['fields']['pathway_request']==origin['fields']['pathway_request']


@pytest.mark.parametrize(('wording','road_account'),[
    ('2027년 2월 산업 방지시설 설치비는 구비에서, 3월 도로 청소차 운영비는 공통 계정에서 지급해줘.','공통 재원'),
    ('구비에서 2027년 2월 산업 방지시설 설치비, 공통 계정에서 3월 도로 청소차 운영비를 지급해줘.','공통 재원'),
    ('2027년 2월 산업 방지시설 설치비는 구비로 그리고 3월 도로 청소차 운영비는 공통 계정으로 지급해줘.','공통 재원'),
    ('2027년 2월 산업 방지시설 설치비는 구비로 그리고 3월 도로 청소차 운영비도 구비로 지급해줘.','구비'),
])
def test_payment_account_is_bound_per_policy_cost_and_month(wording,road_account):
    plan=_plan()
    result=_turn(calculate(new_state(),plan),wording)['result']
    rows=result['tables']['지정 지급처 검토']
    assert {(x['정책'],x['비용'],x['월'],x['계정'],x['지급_원']) for x in rows}=={
        ('산업 방지시설','설치비','2027-02','구비',10_000.),('도로 청소차','가동 비례 운영비','2027-03',road_account,100.),
        ('도로 청소차','고정 관리비','2027-03',road_account,0.)}
    assert result['document']['request']['funds']==plan['funds']
    values,_,outputs=build(result)
    assert '구비 100%' in values[0].expression and f'{road_account} 100%' in values[1].expression
    assert '지급 10,000원' in outputs[0].expression and '지급 100원' in outputs[1].expression


@pytest.mark.parametrize('answer',['공통 계정에서요','공통 계정에서 지급해줘'])
def test_only_the_missing_account_is_confirmed_with_policy_specific_source_proof(monkeypatch,answer):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    origin=calculate(new_state(),_plan())
    opening='2027년 2월 산업 방지시설 설치비는 구비에서, 3월 도로 청소차 운영비를 지급해줘.'
    held=_turn(origin,opening)
    assert '도로 청소차' in held['clarification']['prompt'] and held['fields']['pending_funding_slot']['slot']=='account:road_sweeper'
    state=_turn(held,answer,use_llm=True,config=object())
    proof=[row for row in calculation_source(state)['confirmed_inputs'] if row['key'].endswith('_account')]
    assert [(row['value'],row['scope_quote']) for row in proof]==[('district',opening),('shared',opening)]
    assert '설치비는 구비에서' in proof[0]['quote'] and proof[1]['quote']==answer
    periods=[row['월'] for row in state['result']['tables']['지정 지급처 검토']]
    assert periods==['2027-02','2027-03','2027-03']


def test_new_explicit_payment_request_can_replace_an_unconfirmed_draft():
    origin=calculate(new_state(),_plan())
    held=_turn(origin,'2027년 2월 산업 방지시설 설치비는 구비에서, 3월 도로 청소차 운영비를 지급해줘.')
    settled=_turn(held,'2027년 4월 도로 청소차 운영비를 구비에서 지급해줘.')
    rows=settled['result']['tables']['지정 지급처 검토']
    assert {(row['정책'],row['월'],row['계정']) for row in rows}=={('도로 청소차','2027-04','구비')}


def test_ineligible_local_payer_can_be_corrected_without_changing_the_other_assignment():
    plan=_plan()
    plan['funds'][0]['policy']='industrial_filter'
    origin=calculate(new_state(),plan)
    opening='2027년 2월 산업 방지시설 설치비는 구비에서, 3월 도로 청소차 운영비도 구비에서 지급해줘.'
    held=_turn(origin,opening)
    assert '도로 청소차' in held['clarification']['prompt']
    assert held['clarification']['choices']==['공통 재원','변경 취소']
    assert held['fields']['pathway_request']==origin['fields']['pathway_request']
    state=_turn(held,'공통 재원')
    assert {(row['정책'],row['계정']) for row in state['result']['tables']['지정 지급처 검토']}=={
        ('산업 방지시설','구비'),('도로 청소차','공통 재원')}


def test_no_common_payer_exists_when_both_policies_have_separate_earmarks():
    plan=_plan()
    plan['funds'][0]['policy']='industrial_filter'
    plan['funds'][1]['policy']='road_sweeper'
    origin=calculate(new_state(),plan)
    held=_turn(origin,'2027년 2월 산업 방지시설 설치비와 3월 도로 청소차 운영비를 공통 계정에서 지급해줘.')
    assert '공통 계정이 없어요' in held['clarification']['prompt']
    assert held['fields']['pathway_request']==origin['fields']['pathway_request']


def test_shortfall_is_confined_to_the_assigned_timeline_and_account():
    state=_turn(calculate(new_state(),_plan(shared=0)),
                '2027년 2월 산업 방지시설 설치비는 구비에서, 3월 도로 청소차 운영비는 공통 계정에서 지급해줘.')
    data=state['result']['tables']['지정 지급처 검토']
    assert {(x['정책'],x['지급_원'],x['미지급_원']) for x in data}=={
        ('산업 방지시설',10_000.,0.),('도로 청소차',0.,100.),('도로 청소차',0.,0.)}
    outputs=build(state['result'])[2]
    assert '지정 계정 지급 10,000원 · 미지급 0원' in outputs[0].expression
    assert '지정 계정 지급 0원 · 미지급 100원' in outputs[1].expression


def test_same_policy_can_have_separate_source_constraints_in_different_months():
    origin=calculate(new_state(),_plan())
    opening='2027년 1월 산업 방지시설 설치비는 구비에서, 2월 산업 방지시설 설치비는 공통 계정에서 지급해줘.'
    settled=_turn(origin,opening)
    rows=settled['result']['tables']['지정 지급처 검토']
    assert {(x['월'],x['계정']) for x in rows}=={('2027-01','구비'),('2027-02','공통 재원')}
    held=_turn(origin,opening.replace('1월','2월'))
    assert '지급 계정이 겹쳐요' in held['clarification']['prompt']
    assert held['fields']['pathway_request']==origin['fields']['pathway_request']


@pytest.mark.parametrize(('wording','notice'),[
    ('울산 남구에서 2027년 2월 산업 방지시설 설치비는 구비에서 지급해줘.','별도 실행계획'),
    ('서울 강남구 2027년 2월 산업 방지시설 설치비는 구비에서, 울산 남구 3월 도로 청소차 운영비는 공통 계정에서 지급해줘.',
     '대상 지역이 여러 곳'),
    ('울산 남구에서 2027년 2월 구비 교부액을 5만원으로 바꿔줘.','별도 실행계획'),
    ('서울 전체에서 2027년 2월 산업 방지시설 설치비는 구비에서 지급해줘.','시군구를 확인할 수 없어요'),
    ('부산 미래구에서 2027년 2월 구비 교부액을 5만원으로 바꿔줘.','시군구를 확인할 수 없어요'),
])
def test_out_of_plan_geography_never_mutates_the_active_financial_plan(monkeypatch,wording,notice):
    def reject_provider_call(*args,**kwargs):
        pytest.fail('A mismatched region must be held before source verification or calculation.')

    monkeypatch.setattr('clicomap.assistant.provider.request_json',reject_provider_call)
    origin=calculate(new_state(),_plan())
    geography=dict(regions=[dict(code='11680',name='서울특별시 강남구'),dict(code='31140',name='울산광역시 남구'),
                            dict(code='26530',name='부산광역시 사상구')])
    answer=respond(origin,wording,geography,today='2026-12-03',use_llm=True,config=object())
    assert answer['result']==origin['result'] and answer['fields']==origin['fields']
    assert answer['extraction']['read_only'] and notice in answer['messages'][-1]['content']


def test_correct_region_can_resume_after_a_temporary_wrong_region_request():
    geography=dict(regions=[dict(code='11680',name='서울특별시 강남구'),dict(code='31140',name='울산광역시 남구')])
    origin=calculate(new_state(),_plan())
    split='서울 강남구 2027년 2월 산업 방지시설 설치비는 구비에서, 3월 도로 청소차 운영비를 지급해줘.'
    pending=respond(origin,split,geography,today='2026-12-03')
    wrong=respond(pending,'울산 남구에서 처리해줘.',geography,today='2026-12-03')
    assert wrong['fields']==pending['fields'] and '별도 실행계획' in wrong['messages'][-1]['content']
    resumed=respond(wrong,'공통 계정에서 지급해줘.',geography,today='2026-12-03')
    assert resumed['result']['document']['request']['region']=='11680'
    rows=resumed['result']['tables']['지정 지급처 검토']
    assert {(row['월'],row['계정']) for row in rows}=={('2027-02','구비'),('2027-03','공통 재원')}


@pytest.mark.parametrize('wording',[
    '2027년 2월 산업 방지시설 설치비는 구비 60%, 공통 계정 40%로 부담해줘.',
    '2027-02 산업 방지시설 설치비의 60%는 구비, 40%는 공통 계정에서 지급해줘.',
    '내년 2월 산업 방지시설 설치비를 구비 60퍼센트와 공통 재원 40퍼센트로 나눠 부담해줘.',
])
def test_split_uses_the_full_required_cost_and_preserves_grants(wording):
    plan=_plan()
    result=_turn(calculate(new_state(),plan),wording)['result']
    assert result['document']['request']['funds']==plan['funds']
    assert result['document']['request']['budget_krw']==plan['budget_krw']
    rows=result['tables']['지정 지급처 검토']
    assert [(row['계정'],row['분담률_퍼센트'],row['필요비용_원'],row['지급_원'],row['미지급_원']) for row in rows]==[
        ('구비',60.,6_000.,6_000.,0.),('공통 재원',40.,4_000.,4_000.,0.)]
    given,formula,outputs=[column[0].expression for column in build(result)]
    assert '구비 60%, 공통 재원 40%' in given
    assert '10,000원 × 60% = 6,000원' in formula and '10,000원 × 40% = 4,000원' in formula
    assert '구비 · 지급 6,000원 · 미지급 0원' in outputs


def test_account_with_cash_still_pays_only_its_own_fraction_in_diagnostic():
    plan=_plan(shared=0)
    result=_turn(calculate(new_state(),plan),'2027년 2월 산업 방지시설 설치비는 구비 60%, 공통 계정 40%로 분담해줘.')['result']
    rows=result['tables']['지정 지급처 검토']
    assert [(x['계정'],x['지급_원'],x['미지급_원']) for x in rows]==[('구비',6_000.,0.),('공통 재원',0.,4_000.)]
    assert result['document']['status']=='specified_plan_violates_constraints'
    assigned=next(row for row in result['document']['matching_ledger'] if row['components']==['capex'])
    assert (assigned['payment_krw'],assigned['unpaid_krw'],assigned['maximum_deviation_krw'])==(6_000.,4_000.,4_000.)
    assert '공통 재원 · 지급 0원 · 미지급 4,000원' in build(result)[2][0].expression


def test_fraction_questions_only_ask_for_unassigned_share_and_keep_both_exact_quotes(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    origin=calculate(new_state(),_plan())
    question='내년 2월 산업 방지시설 설치비는 구비 60%로 부담해줘.'
    held=_turn(origin,question,today='2026-12-31')
    assert not held['result'] and '남은 40%' in held['clarification']['prompt']
    reply='공통 계정 40%로 부담해줘.'
    state=_turn(held,reply,today='2027-01-01',use_llm=True,config=object())
    rows=state['result']['tables']['지정 지급처 검토']
    assert {row['월'] for row in rows}=={'2027-02'}
    proof=[row for row in calculation_source(state)['confirmed_inputs'] if '_ratio:' in row['key']]
    assert [row['value'] for row in proof]==[.6,.4]
    assert all(row['scope_quote']==question for row in proof)
    assert '구비 60%' in proof[0]['quote'] and proof[1]['quote']=='공통 계정 40%'


def test_multiple_partial_replies_keep_each_known_account_until_the_sum_is_complete():
    plan=_plan()
    plan['funds'].append(dict(fund('city',[0]*4),name='시비'))
    initial=calculate(new_state(),plan)
    first=_turn(initial,'2027년 2월 산업 방지시설 설치비는 구비 33.33%로 부담해줘.')
    second=_turn(first,'공통 계정 33.33%')
    assert not second['result'] and '남은 33.34%' in second['clarification']['prompt']
    done=_turn(second,'시비 33.34%')
    rows=done['result']['tables']['지정 지급처 검토']
    assert {row['계정']:round(row['필요비용_원'],2) for row in rows}=={'구비':3_333.,'공통 재원':3_333.,'시비':3_334.}


def test_two_scoped_splits_preserve_policy_component_month_pairs():
    origin=calculate(new_state(),_plan())
    wording=('2027년 2월 산업 방지시설 설치비는 구비 60%, 공통 계정 40%, '
             '3월 도로 청소차 운영비는 구비 35%, 공통 계정 65%로 부담해줘.')
    rows=_turn(origin,wording)['result']['tables']['지정 지급처 검토']
    assert {(row['정책'],row['월'],row['계정'],row['지급_원']) for row in rows if row['필요비용_원']}=={
        ('산업 방지시설','2027-02','구비',6_000.),('산업 방지시설','2027-02','공통 재원',4_000.),
        ('도로 청소차','2027-03','구비',35.),('도로 청소차','2027-03','공통 재원',65.)}


@pytest.mark.parametrize('portion',['구비 60%p, 공통 계정 40%', '구비 60%, 구비 40%', '구비 60%, 공통 계정 50%',
                                    '구비 60%, 등록되지 않은 특별회계 40%', '구비 60%, 공통 계정 40% 이상',
                                    '구비 1E6%, 공통 계정 94%'])
def test_unclear_split_held_without_mutating_the_existing_plan(portion):
    initial=calculate(new_state(),_plan())
    state=_turn(initial,f'2027년 2월 산업 방지시설 설치비는 {portion}로 부담해줘.')
    assert not state['result'] and state['fields']['pathway_request']==initial['fields']['pathway_request']


def test_formal_matching_is_never_replaced_by_a_scenario_split():
    plan=promote_financing(_plan())
    plan['financing']['matching']=[dict(policies=['industrial_filter'],components=['capex'],from_month=1,through_month=1,
        timing='monthly',scope='per_policy',cost_basis='each_component',shares={'district':.8,'shared':.2},basis='합성 의무 매칭')]
    initial=calculate(new_state(),plan)
    state=_turn(initial,'2027년 2월 산업 방지시설 설치비를 구비 60%, 공통 계정 40%로 부담해줘.')
    assert '기존 매칭' in state['clarification']['prompt']
    assert not state['result'] and state['fields']['pathway_request']==initial['fields']['pathway_request']


@pytest.mark.parametrize('unregistered',['등록되지 않은 특별회계','등록되지 않은 공통 계정'])
def test_one_new_account_replaces_the_unrecognized_pair_without_erasing_valid_pairs(monkeypatch,unregistered):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    origin=calculate(new_state(),_plan())
    opening=f'2027년 2월 산업 방지시설 설치비는 구비 60%, {unregistered} 40%로 부담해줘.'
    pending=_turn(origin,opening)
    assert not pending['result'] and '이미 확인한 60%' in pending['clarification']['prompt']
    state=_turn(pending,'공통 계정 40%',use_llm=True,config=object())
    proof=[row for row in calculation_source(state)['confirmed_inputs'] if '_ratio:' in row['key']]
    assert [row['value'] for row in proof]==[.6,.4]
    assert '구비 60%' in proof[0]['quote'] and proof[1]['quote']=='공통 계정 40%'
    assert all(row['scope_quote']==opening for row in proof)


@pytest.mark.parametrize('payment',[
    '구비 60%, 나머지는 공통 계정에서 지급해줘.',
    '구비 60%고 나머지는 공통 계정으로 부담해줘.',
    '공통 계정은 나머지, 구비 60%로 부담해줘.',
    '구비 60% 그리고 잔여분은 공통 계정에서 지급해줘.',
    '구비 60%, 공통 계정은 나머지로 지급하고 나머지 조건은 그대로 두자.',
])
def test_remainder_is_derived_from_one_explicit_partition_and_shown_in_record(monkeypatch,payment):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    origin=calculate(new_state(),_plan())
    wording=f'2027년 2월 산업 방지시설 설치비는 {payment}'
    state=_turn(origin,wording,use_llm=True,config=object())
    assert state['result'],state['clarification']
    rows=state['result']['tables']['지정 지급처 검토']
    assert {row['계정']:row['지급_원'] for row in rows if row['필요비용_원']}=={'구비':6000,'공통 재원':4000}
    proof=next(row for row in calculation_source(state)['confirmed_inputs'] if row['key'].endswith('_ratio:shared'))
    assert proof['value']==.4 and '잔여 분담률(계산값)' in proof['label']
    assert '공통 계정' in proof['quote'] and '60%' not in proof['quote']
    assert any('구비 60%' in quote for quote in proof['context_quotes'])
    actual,formula,output=(column[0] for column in build(state['result']))
    assert '잔여분으로 계산' in actual.expression
    assert '공통 재원 분담률 = 100% − 60% = 40%' in formula.expression
    assert '공통 재원 · 지급 4,000원 · 미지급 0원' in output.expression


@pytest.mark.parametrize('last_reply',['공통 계정','나머지는 공통 계정','공통 계정 40%'])
def test_partial_share_confirmation_preserves_plan_and_ignores_a_wrong_account(monkeypatch,last_reply):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    origin=calculate(new_state(),_plan(shared=0))
    first='다음 달 산업 방지시설 설치비로 구비 60%를 부담해줘.'
    pending=_turn(origin,first,today='2026-12-31')
    assert '남은 40%' in pending['clarification']['prompt']
    wrong=_turn(pending,'구비',today='2027-01-01')
    assert not wrong['result'] and wrong['fields']['pathway_request']==origin['fields']['pathway_request']
    resumed=_turn(wrong,last_reply,today='2027-01-01',use_llm=True,config=object())
    assert resumed['result'],resumed['clarification']
    rows=resumed['result']['tables']['지정 지급처 검토']
    assert {(row['월'],row['계정'],row['지급_원'],row['미지급_원']) for row in rows if row['필요비용_원']}=={
        ('2027-01','구비',6000,0),('2027-01','공통 재원',0,4000)}
    proof=next(row for row in calculation_source(resumed)['confirmed_inputs'] if row['key'].endswith('_ratio:shared'))
    assert proof['quote']==last_reply and proof['scope_quote']==first


@pytest.mark.parametrize('tail',[
    '구비 60%, 나머지는 공통 계정과 특별회계에 나눠서 지급해줘.',
    '구비 60%, 나머지는 공통 계정, 나머지는 구비로 부담해줘.',
    '구비 100%, 나머지는 공통 계정에서 지급해줘.',
    '구비 60%, 나머지 기간은 공통 계정 40%로 부담해줘.',
    '나머지는 공통 계정에서 지급해줘.',
])
def test_remainder_needs_one_account_and_an_unallocated_fraction(tail):
    origin=calculate(new_state(),_plan())
    pending=_turn(origin,'2027년 2월 산업 방지시설 설치비는 '+tail)
    assert not pending['result'] and pending['fields']['pathway_request']==origin['fields']['pathway_request']


def test_two_policy_remainders_are_resolved_independently():
    origin=calculate(new_state(),_plan())
    wording=('2027년 2월 산업 방지시설 설치비의 구비 59.5%, 잔여분은 공통 계정, '
             '3월 도로 청소차 운영비의 구비 30%, 나머지는 공통 계정으로 부담해줘.')
    state=_turn(origin,wording)
    assert state['result'],state['clarification']
    rows=state['result']['tables']['지정 지급처 검토']
    paid={(row['월'],row['계정']):row['지급_원'] for row in rows if row['필요비용_원']}
    assert paid==pytest.approx({('2027-02','구비'):5950,('2027-02','공통 재원'):4050,
                               ('2027-03','구비'):30,('2027-03','공통 재원'):70},abs=.01)


def test_named_remainder_stays_pending_until_a_literal_share_is_supplied():
    origin=calculate(new_state(),_plan())
    state=_turn(origin,'2027년 2월 산업 방지시설 설치비의 잔여분은 공통 계정에서 지급해줘.')
    assert '다른 계정에 배정할 비율' in state['clarification']['prompt']
    state=_turn(state,'구비 60%')
    assert state['result'],state['clarification']
    assert '공통 재원 분담률 = 100% − 60% = 40%' in build(state['result'])[1][0].expression


@pytest.mark.parametrize('wording,share,note',[
    ('구비 분담률만 10%p 올려줘. 나머지는 공통 계정으로.',.7,'60% + 10%p = 70%'),
    ('구비는 70%로 바꾸고 나머지는 공통 계정에서 지급해줘.',.7,'60% → 70%'),
    ('구비 몫을 12.5 퍼센트포인트 내려줘.',.475,'60% − 12.5%p = 47.5%'),
    ('구비 분담률을 +10%p 변경해줘 그리고 나머지는 공통 계정으로.',.7,'60% + 10%p = 70%'),
])
def test_relative_and_absolute_share_changes_inherit_the_saved_cost_scope(monkeypatch,wording,share,note):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    origin=calculate(new_state(),_plan())
    previous=_turn(origin,'다음 달 산업 방지시설 설치비는 구비 60%, 나머지는 공통 계정에서 지급해줘.',today='2027-01-31')
    updated=_turn(previous,wording,today='2027-02-01',use_llm=True,config=object())
    assert updated['result'],updated['clarification']
    doc=updated['result']['document']
    assert doc['request']['funds']==previous['result']['document']['request']['funds']
    rows=updated['result']['tables']['지정 지급처 검토']
    assert {(row['월'],row['정책'],row['비용']) for row in rows}=={('2027-02','산업 방지시설','설치비')}
    assert {row['계정']:row['지급_원'] for row in rows}==pytest.approx({'구비':10_000*share,'공통 재원':10_000*(1-share)})
    proof=calculation_source(updated)['confirmed_inputs']
    assert len(proof)==(6 if '%p' in note else 5)
    assert note in build(updated['result'])[1][0].expression


def test_short_followup_asks_for_an_unassigned_remainder_and_reuses_the_entered_delta(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    origin=calculate(new_state(),_plan())
    previous=_turn(origin,'2027년 2월 산업 방지시설 설치비는 구비 60%, 공통 계정 40%로 지급해줘.')
    opening='구비 분담률을 15%p 내려줘.'
    pending=_turn(previous,opening)
    assert '남은 몫은 어느 계정' in pending['clarification']['prompt']
    assert pending['fields']['pathway_request']==previous['fields']['pathway_request']
    done=_turn(pending,'공통 계정',use_llm=True,config=object())
    proof=calculation_source(done)['confirmed_inputs']
    residual=next(row for row in proof if row['key'].endswith('_ratio:shared'))
    delta=next(row for row in proof if row['key'].endswith('_delta_points'))
    assert residual['value']==.55 and residual['quote']=='공통 계정' and residual['scope_quote']==opening
    assert delta['value']==-15 and delta['quote']==opening


def test_separate_scope_replies_keep_the_first_scope_axis(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    origin=calculate(new_state(),_plan())
    initial=('2027년 2월 산업 방지시설 설치비의 구비 60%, 나머지는 공통 계정에서 지급해줘; '
             '2027년 3월 산업 방지시설 변동 운영비의 구비 50%, 나머지는 공통 계정에서 지급해줘; '
             '2027년 2월 도로 청소차 운영비의 구비 60%, 나머지는 공통 계정에서 지급해줘.')
    previous=_turn(origin,initial)
    opening='구비 분담률을 10%p 올려줘.'
    pending=_turn(previous,opening)
    assert len(pending['clarification']['choices'])==4
    first=_turn(pending,'산업 방지시설')
    assert len(first['clarification']['choices'])==3 and not first['result']
    final=_turn(first,'2027년 2월',use_llm=True,config=object())
    assert final['result'],final['clarification']
    rows=final['result']['tables']['지정 지급처 검토']
    district={(row['정책'],row['비용'],row['월']):row['분담률_퍼센트'] for row in rows if row['계정']=='구비'}
    assert district['산업 방지시설','설치비','2027-02']==70
    assert district['산업 방지시설','가동 비례 운영비','2027-03']==50
    assert district['도로 청소차','가동 비례 운영비','2027-02']==60
    proof=calculation_source(final)['confirmed_inputs']
    assert any(row['key'].endswith('_policy') and row['quote']=='산업 방지시설' for row in proof)
    assert any(row['key'].endswith('_period') and row['quote']=='2027년 2월' for row in proof)


def test_changes_apply_only_to_focused_or_explicitly_selected_months():
    origin=calculate(new_state(),_plan())
    first=_turn(origin,'2027년 1월, 2027년 2월, 산업 방지시설 설치비는 구비 60%, 나머지는 공통 계정으로 부담해줘.')
    assert first['result'],first['clarification']
    second=_turn(first,'2027년 2월 도로 청소차 운영비는 구비 75%, 잔여분은 공통 계정에서 지급해줘.')
    focused=_turn(second,'구비 몫 5%p 올려줘.')
    result=_turn(focused,'2027년 2월 산업 방지시설 설치비 구비 분담률을 10%p 내려줘.')
    rows=result['result']['tables']['지정 지급처 검토']
    assert {(row['정책'],row['월'],row['분담률_퍼센트']) for row in rows if row['계정']=='구비'}=={
        ('산업 방지시설','2027-01',60),('산업 방지시설','2027-02',50),('도로 청소차','2027-02',80)}
    reapplied=_turn(result,'2027년 1월 산업 방지시설 설치비 구비 분담률을 5%p 올려줘.')
    assert reapplied['result'],reapplied['clarification']
    assert '60% + 5%p = 65%' in build(reapplied['result'])[1][0].expression


@pytest.mark.parametrize('first,points',[('5%p 올리고',[-10,5]),('65%로 바꾸고',[-10])])
def test_each_complete_scope_gets_its_own_change_in_a_coordinated_sentence(monkeypatch,first,points):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    origin=calculate(new_state(),_plan())
    previous=_turn(origin,'2027년 2월 산업 방지시설 설치비는 구비 60%, 나머지는 공통 계정, '
                          '3월 도로 청소차 운영비는 구비 40%, 나머지는 공통 계정에서 지급해줘.')
    wording=(f'2027년 2월 산업 방지시설 설치비 구비 분담률은 {first} '
             '2027년 3월 도로 청소차 운영비 구비 분담률은 10%p 내려줘.')
    state=_turn(previous,wording,use_llm=True,config=object())
    assert state['result'],state['clarification']
    proof=calculation_source(state)['confirmed_inputs']
    assert sorted(row['value'] for row in proof if row['key'].endswith('_delta_points'))==points
    rows=state['result']['tables']['지정 지급처 검토']
    assert {(row['정책'],row['월'],row['분담률_퍼센트']) for row in rows if row['계정']=='구비'}=={
        ('산업 방지시설','2027-02',65),('도로 청소차','2027-03',30)}


@pytest.mark.parametrize('wording',[
    '구비 분담률을 10% 늘려줘.',
    '구비 분담률을 50%p 올려줘.',
    '구비 몫을 −10%p 올려줘.',
    '구비 분담률을 약 10%p 올려줘.',
    '구비 분담률을 1E-8%p 내려줘.',
])
def test_unusable_relative_share_changes_leave_the_prior_plan_intact(wording):
    origin=calculate(new_state(),_plan())
    prior=_turn(origin,'2027년 2월 산업 방지시설 설치비는 구비 60%, 나머지는 공통 계정에서 지급해줘.')
    held=_turn(prior,wording)
    assert held['clarification'] and not held['result']
    assert held['fields']['pathway_request']==prior['fields']['pathway_request']


_TWO_PAYMENT_SCOPES=('2027년 2월 산업 방지시설 설치비는 구비 60%, 나머지는 공통 계정, '
                     '3월 도로 청소차 운영비는 구비 40%, 나머지는 공통 계정에서 지급해줘.')


@pytest.mark.parametrize('wording,expected,points',[
    ('위 두 정책 모두 구비 분담률을 5%p씩 올려줘.',(65,45),5),
    ('산업 방지시설과 도로 청소차에 구비 몫을 10 퍼센트포인트씩 내려줘.',(50,30),-10),
    ('위 두 정책 모두 구비 분담률을 55%로 바꿔줘.',(55,55),None),
])
def test_plural_followup_uses_each_saved_scope_and_its_own_base(monkeypatch,wording,expected,points):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    before=_turn(calculate(new_state(),_plan()),_TWO_PAYMENT_SCOPES)
    after=_turn(before,wording,use_llm=True,config=object())
    assert after['result'],after['clarification']
    rows=after['result']['tables']['지정 지급처 검토']
    actual={(row['정책'],row['월']):row['분담률_퍼센트'] for row in rows if row['계정']=='구비'}
    assert actual==pytest.approx({('산업 방지시설','2027-02'):expected[0],('도로 청소차','2027-03'):expected[1]})
    proof=calculation_source(after)['confirmed_inputs']
    assert sorted(row['value'] for row in proof if row['key'].endswith('_delta_points'))==([points,points] if points is not None else [])
    assert after['result']['document']['request']['funds']==before['result']['document']['request']['funds']


@pytest.mark.parametrize('text',[
    '위 두 정책 모두 구비 분담률을 45%p씩 올려줘.',
    '위 세 정책 모두 구비 분담률을 5%p씩 올려줘.',
    '위 두 정책 모두 2월에 구비 분담률을 5%p씩 올려줘.',
])
def test_plural_followup_is_atomic_when_a_requested_scope_or_rate_is_invalid(text):
    before=_turn(calculate(new_state(),_plan()),_TWO_PAYMENT_SCOPES)
    state=_turn(before,text)
    assert not state['result'] and state['clarification']
    assert state['fields']['pathway_request']==before['fields']['pathway_request']


def test_plural_followup_can_confirm_each_unspecified_residual_account():
    initial=('2027년 2월 산업 방지시설 설치비는 구비 60%, 공통 계정 40%로 지급해줘; '
             '2027년 3월 도로 청소차 운영비는 구비 40%, 공통 계정 60%로 지급해줘.')
    before=_turn(calculate(new_state(),_plan()),initial)
    first=_turn(before,'두 정책 모두 구비 분담률 5%p씩 올려줘.')
    assert not first['result'] and '남은 몫은 어느 계정' in first['clarification']['prompt']
    second=_turn(first,'공통 계정')
    assert not second['result'] and second['clarification']['prompt']!=first['clarification']['prompt']
    assert second['fields']['pathway_request']==before['fields']['pathway_request']
    done=_turn(second,'공통 계정')
    assert done['result'],done['clarification']
    assert {row['분담률_퍼센트'] for row in done['result']['tables']['지정 지급처 검토'] if row['계정']=='구비'}=={45,65}


@pytest.mark.parametrize('wording',[
    '산업 방지시설 설치비는 3월에도 같은 비율을 적용해줘.',
    '산업 방지시설 설치비의 2027년 2월 비율을 2027년 3월에도 그대로 적용해줘.',
    '산업 방지시설 설치비는 그 다음 달에도 같은 분담률을 적용해줘.',
])
def test_copy_creates_a_new_month_and_reuses_the_observed_rates(monkeypatch,wording):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    plan=_plan()
    plan['policies'][0]['orders']=[1,1,1,0]
    before=_turn(calculate(new_state(),plan),_TWO_PAYMENT_SCOPES)
    done=_turn(before,wording,use_llm=True,config=object())
    assert done['result'],done['clarification']
    rows=done['result']['tables']['지정 지급처 검토']
    assert {(row['월'],row['계정'],row['지급_원']) for row in rows if row['정책']=='산업 방지시설'}=={
        ('2027-02','구비',6000),('2027-02','공통 재원',4000),('2027-03','구비',6000),('2027-03','공통 재원',4000)}
    proof=calculation_source(done)['confirmed_inputs']
    assert any(row['key'].endswith('_copy_period') and row['value']=='2027-02' for row in proof)
    assert any(row['key'].endswith('_period') and row['value']=='2027-03' for row in proof)
    actual,formula,output=(column[0] for column in build(done['result']))
    assert '2027-02 적용값 재사용' in actual.expression
    assert '2027-02 분담률 → 2027-03에 적용' in formula.expression
    assert '구비 · 지급 6,000원' in output.expression


def test_copy_prompts_for_the_source_then_rejects_an_overwrite_and_allows_a_new_month():
    start=calculate(new_state(),_plan())
    before=_turn(start,'2027년 2월 산업 방지시설 설치비는 구비 60%, 나머지는 공통 계정에서 지급해줘; '
                       '2027년 3월 산업 방지시설 설치비는 구비 55%, 나머지는 공통 계정에서 지급해줘.')
    choose=_turn(before,'산업 방지시설 설치비는 3월에도 같은 비율을 적용해줘.')
    assert choose['clarification'] and not choose['result']
    conflict=_turn(choose,'2027년 2월')
    assert '이미 다른 분담률' in conflict['clarification']['prompt']
    assert conflict['fields']['pathway_request']==before['fields']['pathway_request']
    done=_turn(conflict,'2027년 4월')
    assert done['result'],done['clarification']
    actual={row['월']:row['분담률_퍼센트'] for row in done['result']['tables']['지정 지급처 검토'] if row['계정']=='구비'}
    assert actual==pytest.approx({'2027-02':60,'2027-03':55,'2027-04':60})


def test_copy_reuses_an_explicitly_confirmed_year_for_a_destination_month():
    before=_turn(calculate(new_state(),_plan(months=15)),'2027년 3월 산업 방지시설 설치비는 구비 60%, 나머지는 공통 계정으로 부담해줘.')
    held=_turn(before,'산업 방지시설 설치비는 2월에도 같은 비율로 적용해줘.')
    assert not held['result'] and '연도' in held['clarification']['prompt']
    done=_turn(held,'2028년')
    assert done['result'],done['clarification']
    assert {row['월'] for row in done['result']['tables']['지정 지급처 검토']}=={'2027-03','2028-02'}


def test_repeated_copy_uses_the_latest_matching_payment_scope():
    before=_turn(calculate(new_state(),_plan()),_TWO_PAYMENT_SCOPES)
    march=_turn(before,'산업 방지시설 설치비는 3월에도 같은 비율을 적용해줘.')
    final=_turn(march,'산업 방지시설 설치비는 4월에도 같은 비율을 적용해줘.')
    assert final['result'],final['clarification']
    assert '2027-03 분담률 → 2027-04에 적용' in build(final['result'])[1][0].expression


def test_alternative_copy_dates_are_not_both_applied():
    before=_turn(calculate(new_state(),_plan()),_TWO_PAYMENT_SCOPES)
    state=_turn(before,'산업 방지시설 설치비는 3월 또는 4월에도 같은 비율을 적용해줘.')
    assert not state['result'] and state['clarification']
    assert state['fields']['pathway_request']==before['fields']['pathway_request']


@pytest.mark.parametrize('question',[
    '산업 방지시설 2027년 2월 비율을 도로 청소차 2027년 3월 설치비에도 그대로 적용해줘.',
    '산업 방지시설 분담률을 도로 청소차 3월 설치비에도 같은 비율로 적용해줘.',
    '산업 방지시설 2월 비율을 도로 청소차 2월 변경분에 그대로 적용해줘.',
])
def test_copy_has_distinct_source_and_destination_policies(monkeypatch,question):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    before=_turn(calculate(new_state(),_plan()),'2027년 2월 산업 방지시설 설치비는 구비 60%, 나머지는 공통 계정에서 지급해줘; '
                                               '2027년 2월 도로 청소차 설치비는 구비 40%, 나머지는 공통 계정에서 지급해줘.')
    state=_turn(before,question,use_llm=True,config=object())
    if '변경분' in question:
        assert '비용 항목' in state['clarification']['prompt']
        conflict=_turn(state,'설치비')
        assert '이미 다른 분담률' in conflict['clarification']['prompt']
        state=_turn(conflict,'2027년 3월',use_llm=True,config=object())
    assert state['result'],state['clarification']
    rows=state['result']['tables']['지정 지급처 검토']
    assert {(row['정책'],row['월'],row['분담률_퍼센트']) for row in rows if row['계정']=='구비'}=={
        ('산업 방지시설','2027-02',60),('도로 청소차','2027-02',40),('도로 청소차','2027-03',60)}
    proof=calculation_source(state)['confirmed_inputs']
    assert any(row['key'].endswith('_copy_policy') and row['value']=='산업 방지시설' for row in proof)
    assert any(row['key'].endswith('_policy') and not row['key'].endswith('_copy_policy') and row['value']=='road_sweeper'
               for row in proof)
    assert '산업 방지시설 · 설치비 · 2027-02 분담률 → 2027-03에 적용' in build(state['result'])[1][0].expression


def test_completed_batch_undo_restores_each_preceding_rate_and_groups_remain_intact(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    previous=_turn(calculate(new_state(),_plan()),_TWO_PAYMENT_SCOPES)
    raised=_turn(previous,'위 두 정책 모두 구비 분담률을 5%p씩 올려줘.')
    done=_turn(raised,'방금 올렸던 두 정책 분담률만 원래대로 돌려줘.',use_llm=True,config=object())
    assert done['result'],done['clarification']
    doc=done['result']['document']
    before=previous['result']['document']
    assert doc['request']['funds']==before['request']['funds']
    assert doc['request']['budget_krw']==before['request']['budget_krw']
    assert doc['request']['financing']==before['request']['financing']
    changes=done['result']['tables']['지급 조건 변경 전후']
    assert {row['현재'] for row in changes}=={'구비 60%, 공통 재원 40%','구비 40%, 공통 재원 60%'}
    assert {row['복원기준기록'] for row in changes}=={previous['revision']}
    proof=calculation_source(done)['confirmed_inputs']
    assert len(proof)==18 and {row['value'] for row in proof if '_restored:district' in row['key']}=={.6,.4}
    inputs,formulas,outputs=build(done['result'])
    assert '구비 65%' in inputs[0].expression
    assert '구비 65%, 공통 재원 35% → 구비 60%, 공통 재원 40%' in formulas[0].expression
    assert '구비 6,500원 → 6,000원' in outputs[0].expression


def test_selective_undo_keeps_an_independent_later_change():
    before=_turn(calculate(new_state(),_plan()),_TWO_PAYMENT_SCOPES)
    raised=_turn(before,'산업 방지시설 구비 분담률은 5%p 올려줘.')
    separate=_turn(raised,'도로 청소차 구비 분담률을 10%p 내려줘.')
    done=_turn(separate,'산업 방지시설 분담률만 원래대로 돌려줘.')
    assert done['result'],done['clarification']
    rates={(row['정책'],row['분담률_퍼센트']) for row in done['result']['tables']['지정 지급처 검토'] if row['계정']=='구비'}
    assert rates=={('산업 방지시설',60),('도로 청소차',30)}


def test_remove_only_the_newly_copied_month_preserves_the_cost_and_original_rule(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    plan=_plan()
    plan['policies'][0]['orders']=[1,1,0,1]
    before=_turn(calculate(new_state(),plan),_TWO_PAYMENT_SCOPES)
    copied=_turn(before,'산업 방지시설 설치비는 4월에도 같은 비율로 적용해줘.')
    done=_turn(copied,'방금 추가한 4월 분담 조건은 빼줘.',use_llm=True,config=object())
    assert done['result'],done['clarification']
    doc=done['result']['document']
    assert doc['request']['financing']==before['result']['document']['request']['financing']
    assert doc['request']['policies']==before['result']['document']['request']['policies']
    change,=done['result']['tables']['지급 조건 변경 전후']
    assert (change['월'],change['현재'],change['현재지급_원'])==('2027-04','사용자 지정 분담 없음',10000)
    assert len(calculation_source(done)['confirmed_inputs'])==4
    formula=build(done['result'])[1][0].expression
    assert '기존 계정별 예산과 사용 범위로 비용을 다시 배분' in formula


def test_remove_prompts_for_scope_when_several_policies_match(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    initial=('2027년 2월 산업 방지시설 설치비는 구비 60%, 나머지는 공통 계정에서 지급해줘; '
             '2027년 2월 도로 청소차 설치비는 구비 40%, 나머지는 공통 계정에서 지급해줘.')
    before=_turn(calculate(new_state(),_plan()),initial)
    pending=_turn(before,'2월 분담 조건을 해제해줘.')
    assert not pending['result'] and len(pending['clarification']['choices'])==3
    done=_turn(pending,'도로 청소차',use_llm=True,config=object())
    assert done['result'],done['clarification']
    proof=calculation_source(done)['confirmed_inputs']
    assert next(row for row in proof if row['key'].endswith('_policy'))['quote']=='도로 청소차'
    assert {row['정책'] for row in done['result']['tables']['지정 지급처 검토']}=={'산업 방지시설'}


@pytest.mark.parametrize('question',[
    '방금 올린 세 정책 분담률만 원래대로 돌려줘.',
    '방금 올린 분담률은 되돌리지 마.',
    '구비 분담만 지워줘.',
    '2월과 4월 분담 조건을 모두 해제해줘.',
])
def test_unresolved_or_negative_undo_keeps_existing_conditions(question):
    before=_turn(calculate(new_state(),_plan()),_TWO_PAYMENT_SCOPES)
    raised=_turn(before,'위 두 정책 모두 구비 분담률을 5%p씩 올려줘.')
    held=_turn(raised,question)
    assert held['fields']['pathway_request']==raised['fields']['pathway_request']
    assert held['clarification']


def test_completed_undo_is_not_treated_as_a_redo():
    before=_turn(calculate(new_state(),_plan()),_TWO_PAYMENT_SCOPES)
    raised=_turn(before,'위 두 정책 모두 구비 분담률을 5%p씩 올려줘.')
    done=_turn(raised,'방금 올린 두 정책 분담률을 원래대로 돌려줘.')
    duplicate=_turn(done,'방금 분담률을 다시 원래대로 돌려줘.')
    assert '이미 되돌리거나 해제한' in duplicate['clarification']['prompt']
    assert duplicate['fields']['pathway_request']==done['fields']['pathway_request']
