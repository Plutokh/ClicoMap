import math
import pytest
from pathway_scenarios import CASES,contract
from clicomap.planning.policy_pathways import assess
from clicomap.assistant.pathway_conversation import try_respond,calculate
from clicomap.assistant.conversation import new_state
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.policy_pathways import exports

@pytest.mark.parametrize('case',CASES,ids=lambda c:c['id']+'_'+c['category'])
def test_predeclared_complex_scenario_contract_and_raw_question(case):
    # Selecting the staged-plan workspace is explicit; this is not an LLM
    # extraction accuracy test. Missing numbers are supplied in contract().
    state=new_state();state['route']='pathway'
    s=try_respond(state,case['question'],{'regions':[dict(code='11680',name='서울특별시 강남구')]},today='2026-10-29')
    assert s['result'] is None and s['clarification'] and s['extraction']['interpreter']=='local_pathway'
    assert case['question'] in s['question']
    req=contract(case);before=__import__('copy').deepcopy(req);d=assess(req)
    assert req==before and len(d['monthly'])==req['months']
    assert d['status'] in ('conditional_plan','specified_plan_violates_constraints','diagnostic_no_feasible_plan')
    assert all(type(q) is int and q>=0 for orders in d['orders'].values() for q in orders)
    assert math.isclose(d['nominal_spend_krw'],sum(m['spend_krw'] for m in d['monthly']),abs_tol=1e-5)
    assert all(math.isclose(m['spend_krw'],m['installation_krw']+m['operation_krw'],abs_tol=1e-5) for m in d['monthly'])
    if d['status']=='conditional_plan':assert all(m['cash_krw']>=-.01 for m in d['monthly']) and not d['violations']
    for p in req['policies']:
        orders=d['orders'][p['id']]
        if d['status']=='conditional_plan':
            assert sum(orders)<=p['stock']
            assert all(q<=math.floor(c*u+1e-10) for q,c,u in zip(orders,p['capacity'],p['participation']))
        assert all(orders[t]==p['orders'][t] for t in range(req['frozen_months']))
    if case['category']=='joint_species' and case['variant']==7:assert d['totals'][req['goal']]['low_kg'] is None
    if case['category']=='targets_deadlines' and case['variant']==7:assert d['status']=='diagnostic_no_feasible_plan' and d['targets'][0]['gap_kg']>0
    if case['category']=='observation_rules':
        e=d['branch_events'][0];assert e['basis']=='scenario' and e['triggered']==(case['variant']<4)
        assert not d['observation_used_as_causal_effect']
    if case['category']=='effect_lag_ramp':
        p=req['policies'][0];early=p['lead_months']+p['lag_months']
        assert all(m['effects'][req['goal']]['known_low_kg']==0 for m in d['monthly'][:early])
    if case['category']=='budget_cuts':assert d['monthly'][0]['budget_krw']>=d['monthly'][12]['budget_krw']>=d['monthly'][24]['budget_krw']

def test_conversation_calculation_and_all_downloads_share_the_ledger():
    s=new_state();s['question']='합성 단계적 예산 시연';s=calculate(s,contract(CASES[0]))
    assert validate_result(s['result'])==s['result']
    bundle=exports(s['result'])
    assert '연차별 재정' in bundle['html'] and '성과 분기' in bundle['html']
    assert 'pathway' in bundle['json'] and b'\xef\xbb\xbf' in bundle['csv'][:3]

def test_corpus_count_and_distinct_questions():
    assert len(CASES)>=100 and len({c['question'] for c in CASES})==len(CASES)
    assert len({c['category'] for c in CASES})==16

def test_explicit_timing_is_preserved_for_input_review_without_inventing_a_ramp_definition():
    from clicomap.assistant.pathway_conversation import intake
    r=intake('보일러 첫해3천만원, 설치 준비2개월, 효과 지연6개월, 상승 시간상수3개월, 수명5년')
    assert r['annual_budgets']=={0:30000000}
    assert r['timing']==dict(lead_months=2,lag_months=6,ramp_months=3.,life_months=60)
    assert not intake('6개월 동안 천천히 성능이 개선돼')['timing']  # duration is not an exponential time constant
