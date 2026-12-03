import pytest

from pathway_support import policy, request
from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.pathway_conversation import calculate
from clicomap.assistant.pathway_edits import edit_request
from clicomap.assistant.pathway_monthly_edits import current
from clicomap.reporting.calculation_record import build


def _turn(state,text,*,today='2026-12-03',**kwargs):
    return respond(state,text,{},today=today,**kwargs)


def _select(_prompt,payload,_schema,**_kwargs):
    return {'input_ids':[row['id'] for row in payload['source_inputs']]}


@pytest.mark.parametrize('wording,field,index,value',[
    ('내년 6월 예산을 2억원으로 바꿔줘.','budget_krw',5,200_000_000),
    ('다음 달 합성 설비 가동률을 60%로 바꿔줘.','duty',0,.6),
    ('내년 6월 참여율을 75%로 적용해줘.','participation',5,.75),
    ('내년 6월 합성 설비 월 설치 상한 2개소.','capacity',5,2),
    ('내년 6월 합성 설비 설치를 중단해줘.','capacity',5,0),
    ('다음 달에는 합성 설비 2개소를 발주해줘.','orders',0,2),
])
def test_monthly_fields_only_change_the_reported_month(wording,field,index,value):
    base=request(36)
    state=_turn(calculate(new_state(),base),wording)
    result=state['result']
    doc=result['document']
    plan=doc['request']
    actual=plan[field] if field=='budget_krw' else plan['policies'][0][field]
    expected=base[field] if field=='budget_krw' else base['policies'][0][field]
    expected[index]=value
    assert actual==expected
    entry=next(iter(current(plan).values()))
    since=doc['monthly'][index]['month']
    assert entry['months']==[since]
    given,formula,output=build(result)
    assert given[0].label==formula[0].label==output[0].label and since in given[0].expression
    if field=='budget_krw':
        assert doc['monthly'][index]['budget_krw']==value and '200,000,000원' in output[0].expression
    elif field=='duty':
        assert '60% ÷ 100 = 0.6' in formula[0].expression and '운전비' in output[0].expression
    else:
        assert '발주' in output[0].expression


def test_combined_relative_constraints_preserve_disjoint_and_cross_year_months(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    state=calculate(new_state(),request(36))
    result=_turn(state,'내년 6월과 9월 예산을 각각 100만원으로; 내년 11월부터 다음 해 2월까지 참여율 60%',use_llm=True,config=object())
    plan=result['result']['document']['request']
    assert plan['budget_krw'][5:9]==[1_000_000,0,0,1_000_000]
    assert plan['policies'][0]['participation'][9:15]==[1.,.6,.6,.6,.6,1.]
    bound=calculation_source(result)['confirmed_inputs']
    assert [row['value'] for row in bound]==['2027-06, 2027-09',1_000_000,'2027-11, 2027-12, 2028-01, 2028-02',60.]
    assert bound[0]['quote']=='내년 6월과 9월 예산을 각각 100만원으로'


def test_missing_start_year_is_the_only_followup_for_a_cross_year_range(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    question='11월부터 다음 해 2월까지 합성 설비 가동률을 65%로 바꿔줘.'
    origin=calculate(new_state(),request(36))
    pending=_turn(origin,question)
    assert not pending['result'] and '시작하는 연도만' in pending['clarification']['prompt']
    state=_turn(pending,'2027년',use_llm=True,config=object())
    assert state['result']['document']['request']['policies'][0]['duty'][9:15]==[1.,.65,.65,.65,.65,1.]
    confirmed=calculation_source(state)['confirmed_inputs']
    assert all(item['quote']==question and item['scope_quote']=='2027년' for item in confirmed)


def test_policy_confirmation_across_year_end_retains_original_calendar(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    candidates=[policy(36,id='bus',name='경유버스',pool='road'),policy(36,id='boiler',name='보일러',pool='heating')]
    origin=calculate(new_state(),request(36,policies=candidates))
    question='내년 1월 가동률을 55%로 바꿔줘.'
    waiting=_turn(origin,question,today='2026-12-31')
    assert not waiting['result'] and '어느 정책' in waiting['clarification']['prompt']
    state=_turn(waiting,'보일러',today='2027-01-01',use_llm=True,config=object())
    policies=state['result']['document']['request']['policies']
    assert policies[0]['duty']==[1.]*36 and policies[1]['duty']==[.55]+[1.]*35
    proof=calculation_source(state)['confirmed_inputs']
    assert [(row['quote'],row['scope_quote'],row['value']) for row in proof]==[(question,'보일러','2027-01'),(question,'보일러',55.)]


def test_replace_an_out_of_range_month_without_repeating_the_budget(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    question='이번 달 예산을 10만원으로 바꿔줘.'
    origin=calculate(new_state(),request(36))
    waiting=_turn(origin,question)
    assert not waiting['result'] and '연도와 월' in waiting['clarification']['prompt']
    state=_turn(waiting,'2027년 2월',use_llm=True,config=object())
    assert state['result']['document']['monthly'][1]['budget_krw']==100_000
    assert all(row['scope_quote']=='2027년 2월' for row in calculation_source(state)['confirmed_inputs'])


def test_a_single_shared_fund_is_synchronized_with_its_real_monthly_grant():
    from clicomap.planning.policy_pathways_v3 import promote

    base=promote(request(36))
    state=_turn(calculate(new_state(),base),'내년 6월 예산 10만원')
    doc=state['result']['document']
    assert doc['request']['funds'][0]['grants_krw'][5]==100_000
    assert doc['monthly'][5]['budget_krw']==100_000
    assert '분석 원장 교부액 100,000원' in build(state['result'])[2][0].expression
    base['funds'] += [{**base['funds'][0],'id':'other','name':'별도 계정'}]
    with pytest.raises(ValueError,match='재원 계정'):
        edit_request(base,'내년 6월 예산 10만원',today='2026-12-03')


def test_annual_and_monthly_budget_are_distinct_and_an_explicit_replacement_can_recover():
    base=request(36)
    held=_turn(calculate(new_state(),base),'내년 6월 첫해 예산 500만원')
    assert not held['result'] and '사업연차 총액' in held['clarification']['prompt']
    answered=_turn(held,'2027년 6월 예산 500만원')['result']['document']
    assert answered['request']['budget_krw'][0]==base['budget_krw'][0]
    assert answered['monthly'][5]['budget_krw']==5_000_000


def test_budget_trace_distinguishes_input_from_a_triggered_grant_adjustment():
    plan=request(36,rules=[dict(at_month=0,from_month=1,indicator='test',operator='lt',threshold=10,budget_multiplier=.5)],
                 observations=[dict(month=0,indicator='test',value=5,basis='scenario',source='합성 시험')])
    answer=_turn(calculate(new_state(),plan),'내년 6월 예산을 20만원으로 바꿔줘.')
    body,formula,result=build(answer['result'])
    assert '200,000원' in body[0].expression
    assert '조건부 예산 규칙 반영 후 선택 월 교부액 100,000원' in formula[0].expression
    assert '분석 원장 교부액 100,000원' in result[0].expression


@pytest.mark.parametrize('text',[
    '다음 달 가동률을−5%로 바꿔줘.', '내년 6월 발주량을 2.5개소로 바꿔줘.',
    '내년 6월 예산 0.5원', '내년 6월과 9월 예산 10만원',
    '내년 6월 예산 10만원; 내년 6월 예산 20만원', '내년 2028년 6월 예산 1억원',
    '다음 달 가동률을 10%p 높여줘.',
])
def test_ambiguous_or_invalid_inputs_do_not_partially_update_the_plan(text):
    base=request(36)
    held=_turn(calculate(new_state(),base),text)
    assert not held['result'] and held['fields']['pathway_request']==base
