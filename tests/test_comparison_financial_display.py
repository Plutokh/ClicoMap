from copy import deepcopy

import pytest

from clicomap.assistant.conversation import new_state
from clicomap.assistant.conversation_models import comparison
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.short_comparison import INDUSTRY,VEHICLE
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.reporting.emission_review import columns,scope_for
from test_comparison_focus_return import case
from test_pair_assessment_calendar import accepted,scenario
from test_saved_emissions_lookup import ask,saved


@pytest.mark.parametrize(('query','ids','species','finance'),[
    ('방금 계산의 사업장 PM2.5와 운영비를 같이 보여줘.',[INDUSTRY],['PM2.5'],['operating']),
    ('기존 예산과 PM2.5 감축량을 한 화면에 보여줘.',[VEHICLE,INDUSTRY],['PM2.5'],['budget']),
    ('기존 예산이 1천만원이었는지 확인하고 PM2.5 감축량도 보여줘.',[VEHICLE,INDUSTRY],['PM2.5'],['budget']),
    ('예산 한도 보여줘.',[VEHICLE,INDUSTRY],[],['budget']),
    ('총지출과 순현재비용을 보여줘.',[VEHICLE,INDUSTRY],[],['gross','net']),
])
def test_saved_cost_and_emissions_lookup_never_runs_the_engine(saved,monkeypatch,query,ids,species,finance):
    original,resources=saved
    before=deepcopy(original)
    monkeypatch.setattr('clicomap.planning.integrated_policy.assess',lambda *a,**kw:pytest.fail('Lookup recalculated'))
    after=ask(resources,query,original,llm=True)
    assert after['interpreter']=='compatible_llm' and after['extraction']['read_only']
    assert not after['extraction']['applied_fields'] and 'policy_tradeoff' not in after
    for key in ('fields','result','history','question'):
        assert after[key]==before[key]
    assert after['result_revision']==before['revision']
    assert calculation_source(after)==calculation_source(before)
    scope=scope_for(after,after['result'])
    assert (scope['ids'],scope['species'],scope['financials'])==(ids,species,finance)
    inputs,equations,outputs=columns(after['result'],scope)
    assert [item.label for item in inputs]==[item.label for item in equations]==[item.label for item in outputs]
    if finance==['operating']:
        assert outputs[0].expression=='0.6 t'
        assert '30 만원/일 × 2일' in equations[-1].expression
        assert outputs[-1].expression=='30 만원/일 · 기간 합계 60 만원'
        assert '600kg' in after['messages'][-1]['content'] and outputs[-1].expression in after['messages'][-1]['content']
    if finance==['budget']:
        assert outputs[-1].label=='총지출 예산 한도' and outputs[-1].expression=='2,000 만원'
    if finance==['gross','net']:
        assert [item.expression for item in outputs]==['600 만원','575 만원','460 만원','456 만원']


def test_a_cost_followup_can_extend_or_replace_a_saved_view(saved):
    before,resources=saved
    viewed=ask(resources,'방금 사업장 PM2.5 감축량을 보여줘.',before,llm=True)
    extended=ask(resources,'순현재비용도요.',viewed,llm=True)
    finance_only=ask(resources,'운영비만요.',extended,llm=True)
    first=scope_for(extended,before['result'])
    last=scope_for(finance_only,before['result'])
    assert (first['ids'],first['species'],first['financials'])==([INDUSTRY],['PM2.5'],['net'])
    assert (last['ids'],last['species'],last['financials'])==([INDUSTRY],[],['operating'])
    assert finance_only['result']==before['result'] and finance_only['interpreter']=='compatible_llm'


@pytest.mark.parametrize(('query','criterion','ids','shown','finance'),[
    ('예산을 1천만원으로 줄이면 PM2.5 감축량을 보여줘.','NOx',[VEHICLE,INDUSTRY],['PM2.5'],[]),
    ('예산을 1천만원으로 줄이고 사업장 PM2.5와 운영비를 보여줘.','NOx',[INDUSTRY],['PM2.5'],['operating']),
    ('PM2.5를 기준으로 바꾸고 예산을 1천만원으로 줄인 뒤 NOx 수치를 보여줘.','PM2.5',[VEHICLE,INDUSTRY],['NOx'],[]),
    ('PM2.5 직접 배출량을 기준으로 바꾸고 예산을 1천만원으로 조정한 뒤 NOx 수치를 보여줘.','PM2.5',[VEHICLE,INDUSTRY],['NOx'],[]),
    ('PM2.5를 기준으로 하지 말고 예산을 1천만원으로 바꾼 뒤 PM2.5 감축량을 보여줘.','NOx',[VEHICLE,INDUSTRY],['PM2.5'],[]),
])
def test_change_to_budget_preserves_the_difference_between_decision_and_display(saved,query,criterion,ids,shown,finance):
    before,resources=saved
    updated=ask(resources,query,before,llm=True)
    assert not updated['clarification'] and updated['interpreter']=='compatible_llm',updated['clarification']
    doc=updated['result']['document']
    assert doc['request']['budget_million']==10
    assert doc['primary_pollutant']==criterion and doc['request']['decision_species']==[criterion]
    assert [row['id'] for row in doc['candidates']]==[VEHICLE,INDUSTRY]
    assert doc['baseline']==before['result']['document']['baseline']
    assert not any(key.endswith('display') for key in updated['fields'])
    scope=scope_for(updated,updated['result'])
    assert (scope['ids'],scope['species'],scope['financials'])==(ids,shown,finance)


def test_date_edit_with_display_request_resolves_the_common_calendar_first(saved):
    before,resources=saved
    updated=ask(resources,'공통 평가를 2026-11-23부터 2026-11-29까지 옮기고 PM2.5를 보여줘.',before,llm=True)
    assert not updated['clarification'] and updated['interpreter']=='compatible_llm'
    doc=updated['result']['document']
    assert doc['primary_pollutant']=='NOx' and doc['request']['start']=='2026-11-23'
    assert doc['request']['budget_million']==20
    assert [row['active_days'] for row in doc['request']['candidates']]==[5,2]
    assert scope_for(updated,updated['result'])['species']==['PM2.5']


def test_pending_display_is_restored_and_used_after_budget_only_clarification(saved,tmp_path):
    before,resources=saved
    pending=ask(resources,'예산을 줄이고 사업장 PM2.5 감축량과 운영비만 보고 싶어.',before,llm=True)
    assert not pending['result'] and pending['pending_recheck']['keys']==['budget_million']
    assert '총지출 예산을 얼마로' in pending['clarification']['prompt']
    store=HistoryStore(tmp_path/'conversations.sqlite')
    owner,thread=new_id(),new_id()
    store.save(owner,thread,pending,{},pending['messages'])
    restored=store.load(owner,thread)['state']
    done=ask(resources,'1천만원',restored,llm=True)
    assert not done['clarification']
    assert done['result']['document']['primary_pollutant']=='NOx'
    assert done['result']['document']['request']['budget_million']==10
    scope=scope_for(done,done['result'])
    assert (scope['ids'],scope['species'],scope['financials'])==([INDUSTRY],['PM2.5'],['operating'])


@pytest.mark.parametrize('known_savings',[True,False])
def test_long_cost_lookup_preserves_annual_units_and_uses_saved_discount_basis(scenario,accepted,known_savings):
    _,resources=scenario
    fields=dict(region='11680',group='long',policy='industrial_control',start='2026-01-01',years=3,
                investment=50.,operating=10.,discount_pct=5.,nox_pct=10.)
    if known_savings:
        fields['savings']=2.
    question='산업 저감시설의 3년 비용과 NOx를 계산해줘.'
    result=comparison(fields,resources,question,'2026-12-03')
    state={**new_state(),'route':'comparison','question':question,'fields':fields,'result':result,'revision':1}
    viewed=ask(resources,'기존 기록의 운영비와 총지출, 순현재비용을 보여줘.',state,llm=True)
    assert viewed['result']==result and viewed['interpreter']=='compatible_llm'
    scope=scope_for(viewed,result)
    inputs,formulas,outputs=columns(result,scope)
    assert '사용자 비용 입력' in inputs[0].expression
    assert outputs[0].expression=='1,000 만원/년 · 할인 전 기간 합계 3,000 만원'
    assert outputs[1].expression=='8,000 만원'
    if known_savings:
        assert '1/(1+5%)^3' in formulas[-1].expression
        assert outputs[-1].expression=='7,178.598423 만원'
    else:
        assert formulas[-1].expression=='대입 보류'
        assert outputs[-1].expression=='운영 절감액 입력 필요'


@pytest.mark.parametrize(('question','emissions','costs','budget'),[
    ('두 정책의 비용을 모두 보여주고, PM2.5 감축량은 사업장만 알려줘.',
     [(INDUSTRY,'PM2.5')],['차량 운행제한 · 총지출','차량 운행제한 · 순현재비용',
                         '사업장 가동조정 · 총지출','사업장 가동조정 · 순현재비용'],20),
    ('차량 운영비와 사업장 PM2.5를 함께 보여줘.',
     [(INDUSTRY,'PM2.5')],['차량 운행제한 · 운영비'],20),
    ('차량은 NOx, 사업장은 PM2.5만 보여줘.',[(VEHICLE,'NOx'),(INDUSTRY,'PM2.5')],[],20),
    ('운영비는 차량만, 초미세먼지 직접 감축량은 공장만 알려줘.',
     [(INDUSTRY,'PM2.5')],['차량 운행제한 · 운영비'],20),
    ('예산을 1천만원으로 줄이고 두 후보의 총지출과 사업장의 PM2.5 감축량을 보여줘.',
     [(INDUSTRY,'PM2.5')],['차량 운행제한 · 총지출','사업장 가동조정 · 총지출'],10),
    ('예산을 1천만원으로 줄이고 차량은 NOx, 사업장은 PM2.5만 보여줘.',
     [(VEHICLE,'NOx'),(INDUSTRY,'PM2.5')],[],10),
])
def test_each_requested_item_keeps_its_own_policy_scope(saved,question,emissions,costs,budget):
    from clicomap.reporting.emission_review import financial_columns,rows

    before,resources=saved
    after=ask(resources,question,before,llm=True)
    assert not after['clarification'] and after['interpreter']=='compatible_llm'
    result=after['result']
    assert (result==before['result'])==(budget==20)
    doc=result['document']
    assert doc['primary_pollutant']=='NOx' and doc['request']['budget_million']==budget
    assert [row['id'] for row in doc['candidates']]==[VEHICLE,INDUSTRY]
    scope=scope_for(after,result)
    assert [(row['candidate_id'],row['pollutant']) for row in rows(result,scope)]==emissions
    assert [row.label for row in financial_columns(result,scope)[2]]==costs
    inputs,equations,outputs=columns(result,scope)
    assert [row.label for row in inputs]==[row.label for row in equations]==[row.label for row in outputs]
    assert len(outputs)==len(emissions)+len(costs)


def test_scope_carries_after_restore_and_short_policy_filter(saved,tmp_path):
    from clicomap.reporting.emission_review import financial_columns,rows

    original,resources=saved
    first=ask(resources,'차량 NOx와 사업장 PM2.5, 두 정책의 순현재비용을 보여줘.',original,llm=True)
    history=HistoryStore(tmp_path/'conversations.sqlite')
    owner,thread=new_id(),new_id()
    history.save(owner,thread,first,{},first['messages'])
    state=history.load(owner,thread)['state']
    result=state['result']
    filtered=ask(resources,'사업장만요.',state,llm=True)
    scope=scope_for(filtered,result)
    assert filtered['result']==original['result']
    assert [(row['candidate_id'],row['pollutant']) for row in rows(result,scope)]==[(INDUSTRY,'PM2.5')]
    assert [row.label for row in financial_columns(result,scope)[2]]==['사업장 가동조정 · 순현재비용']
    widened=ask(resources,'두 정책 다 보여줘.',filtered,llm=True)
    scope=scope_for(widened,result)
    assert widened['result']==original['result']
    assert [(row['candidate_id'],row['pollutant']) for row in rows(result,scope)]==[(VEHICLE,'PM2.5'),(INDUSTRY,'PM2.5')]


def test_absent_policy_is_reported_separately_from_available_values(saved):
    from clicomap.reporting.emission_review import rows

    original,resources=saved
    after=ask(resources,'전기차 전환 PM2.5와 차량 운행제한 NOx 값을 보여줘.',original,llm=True)
    assert after['result']==original['result']
    assert '전기차 전환 · PM2.5' in after['messages'][-1]['content']
    assert [(row['candidate_id'],row['pollutant']) for row in rows(after['result'],scope_for(after,after['result']))]==[(VEHICLE,'NOx')]
    together=ask(resources,'산업 방지시설과 차량 운행제한 운영비를 보여줘.',original,llm=True)
    assert together['result']==original['result']
    assert '산업 방지시설 · 운영비' in together['messages'][-1]['content']
    assert '차량 운행제한 · 운영비** 20 만원/일' in together['messages'][-1]['content']
