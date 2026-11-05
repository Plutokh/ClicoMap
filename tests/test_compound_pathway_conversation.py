from copy import deepcopy
import json

import pytest

from clicomap.assistant.conversation import exports
from clicomap.assistant.pathway_edits import PUBLIC
from compound_pathway_support import BASE,CASES,ask,ready


@pytest.mark.parametrize('name',['scoped_lag','different_lags','common_lag','disjoint_installs','no_carry','stock_limits','duty_participation'])
def test_actual_first_question_reaches_model_with_each_literal_condition(name):
    s=ready(name);r=s['result']['document']['request'];p={p['id']:p for p in r['policies']}
    assert r['start']=='2027-01' and r['months']==24 and r['budget_krw'][::12]==[100000000,200000000]
    if name=='scoped_lag':assert (p['bus']['lag_months'],p['boiler']['lag_months'])==(6,0)
    elif name=='different_lags':assert (p['bus']['lag_months'],p['boiler']['lag_months'])==(6,2)
    elif name=='common_lag':assert (p['bus']['lag_months'],p['boiler']['lag_months'])==(6,6)
    elif name=='no_carry':assert r['carryover'] is False
    elif name=='stock_limits':assert (p['bus']['stock'],p['boiler']['stock'])==(3,60)
    elif name=='disjoint_installs':
        assert [i for i,v in enumerate(p['bus']['capacity']) if v]==[0,2,4,12,14,16]
        assert [i for i,v in enumerate(p['boiler']['capacity']) if v]==[1,3,13,15]
        assert p['bus']['duty']==p['boiler']['duty']==[1.]*24
    else:
        assert p['boiler']['participation']==[.5]*24 and p['bus']['participation']==[1.]*24
        assert [i for i,v in enumerate(p['bus']['duty']) if v==0]==[5,6,7,17,18,19]
        assert p['boiler']['duty']==[1.]*24
    assert r['provenance']['conversation_assumptions']
    assert json.loads(exports(s['result'])['json'])==s['result']


@pytest.mark.parametrize('name',['earmarks','performance_branch','shared_source','nonincrease','existing_stock'])
def test_unsupported_or_incomplete_first_question_is_not_silently_calculated(name):
    s=ask(None,BASE+CASES[name]);assert not s['result'] and PUBLIC not in s['clarification']['choices']
    assert s['fields']['pathway_draft']['literal_issues']
    s=ask(s,'버스 효과 지연6개월')
    assert not s['result'] and s['fields']['pathway_draft']['literal_issues']
    s=ask(s,PUBLIC);assert not s['result']


def test_unscoped_multi_policy_timing_asks_scope_and_keeps_other_annual_budgets():
    s=ask(None,BASE+'효과 지연6개월')
    assert not s['result'] and any('버스 효과 지연6개월'==c for c in s['clarification']['choices'])
    s=ask(s,'버스 효과 지연6개월');s=ask(s,PUBLIC)
    assert s['result'],s['clarification']
    r=s['result']['document']['request'];p={x['id']:x for x in r['policies']}
    assert p['bus']['lag_months']==6 and p['boiler']['lag_months']==0 and r['budget_krw'][12]==200000000


def test_future_performance_dialogue_branches_budgets_without_changing_execution_participation():
    s=ask(None,BASE+CASES['performance_branch'])
    s=ask(s,'2027년12월 참여율70%미만이면 2028년1월부터 전체 예산50%')
    assert not s['result'] and '미래 가정값' in s['clarification']['prompt']
    s=ask(s,'2027년12월 참여율60%로 가정');s=ask(s,PUBLIC)
    assert s['result'],s['clarification']
    low=deepcopy(s['result']);d=low['document'];r=d['request']
    assert d['branch_events'][0]['triggered'] and d['branch_events'][0]['basis']=='scenario'
    assert d['monthly'][12]['budget_krw']==100000000 and r['observations'][0]['value']==60
    assert all(p['participation']==[1.]*24 for p in r['policies'])
    s=ask(s,'2027년12월 참여율80%로 가정')
    assert s['result'],s['clarification']
    high=s['result']['document'];assert not high['branch_events'][0]['triggered']
    assert high['monthly'][12]['budget_krw']==200000000
    for pid in high['orders']:assert high['orders'][pid][:12]==d['orders'][pid][:12]
    assert s['history'][-1]['result']==low


def test_existing_cohort_is_added_only_after_age_and_used_activity_are_explicit():
    s=ask(None,BASE+CASES['existing_stock'])
    s=ask(s,'기존 버스 장치10대, 준공 후12개월, 기사용 주행량50000km')
    s=ask(s,PUBLIC);assert s['result'],s['clarification']
    p=next(p for p in s['result']['document']['request']['policies'] if p['id']=='bus')
    assert p['existing']==[dict(quantity=10,age_months=12,activity_used=50000.)]
    assert '기존' in exports(s['result'])['html']


def test_nonincrease_scope_is_preserved_and_unknown_species_does_not_become_zero():
    s=ask(None,BASE+CASES['nonincrease']);s=ask(s,'SOx 매월 최소0kg');s=ask(s,PUBLIC)
    assert not s['result'] and 'SOx 효과 근거' in s['clarification']['prompt']
    r=s['fields']['pathway_request']
    assert r['goal']=='NOx' and len(r['targets'])==24 and all(t['species']=='SOx' and t['minimum_kg']==0 for t in r['targets'])
    s=ask(s,'버스를 후보에서 제외')
    assert not s['result'] and '보일러의 SOx 효과 근거' in s['clarification']['prompt']
    assert [p['id'] for p in s['fields']['pathway_request']['policies']]==['boiler']
    assert len(s['fields']['pathway_request']['targets'])==24


def test_budget_conflict_is_not_cleared_by_an_unrelated_timing_reply():
    s=ask(None,BASE+' 첫해2억원')
    assert not s['result'] and '두 금액' in s['clarification']['prompt']
    s=ask(s,'버스 효과 지연6개월')
    assert not s['result'] and '두 금액' in s['clarification']['prompt']
    s=ask(s,'첫해1억원');s=ask(s,PUBLIC)
    assert s['result'],s['clarification']


@pytest.mark.parametrize('name,choice,note',[('earmarks','용도별 제약은 충족 판정에서 제외하고 합산 예산만 별도 검토','용도 지정 예산'),
    ('shared_source','공통 배출원 조건을 제외하고 독립 배출원 가정으로 별도 검토','공통 배출원 중복')])
def test_explicit_partial_scope_stays_prominent_in_result_and_report(name,choice,note):
    s=ask(None,BASE+CASES[name]);s=ask(s,choice);s=ask(s,PUBLIC)
    assert s['result'],s['clarification']
    assert note in s['result']['summary'] and '충족 판정에서 제외' in s['result']['summary']
    assert any(note in line for line in s['result']['limitations'])
    assert '이번 충족 판정에서 제외한 원문 조건' in exports(s['result'])['html']


def test_fresh_plan_does_not_inherit_previous_policy_clocks_or_budgets():
    s=ready('different_lags');old=deepcopy(s['result'])
    s=ask(s,'새 질문 서울 강남구에서2029년3월부터1년간 첫해5천만원으로 보일러를 단계적으로 지원해줘.')
    s=ask(s,PUBLIC);assert s['result'],s['clarification']
    r=s['result']['document']['request']
    assert r['start']=='2029-03' and r['budget_krw'][0]==50000000 and len(r['policies'])==1
    assert r['policies'][0]['lag_months']==0 and s['history'][-1]['result']==old


def test_complete_correction_replaces_bad_value_instead_of_appending_forever():
    s=ready('different_lags');old=deepcopy(s['result'])
    s=ask(s,'2027년3월 보일러 가동률120%')
    assert not s['result']
    s=ask(s,'2027년3월 보일러 가동률80%')
    assert s['result'],s['clarification']
    p={p['id']:p for p in s['result']['document']['request']['policies']}
    assert p['boiler']['duty'][2]==.8 and p['bus']['lag_months']==6
    assert s['history'][-1]['result']==old


def test_new_operation_does_not_swallow_other_changes_in_the_same_clause():
    from clicomap.assistant.pathway_edits import edit_request
    r=ready('common_lag')['result']['document']['request']
    for text in ['버스를 후보에서 제외하고 2027년3월 보일러 참여율50%',
                 '이월하지 말고 2027년3월 예산1억원',
                 '버스 수명24개월 참여율50%',
                 'NOx 감축 최대화, 버스 효과 지연6개월']:
        with pytest.raises(ValueError,match='나눠'):edit_request(r,text)


def test_invalid_initial_performance_value_does_not_save_a_constraint_free_plan():
    s=ask(None,BASE+'2027년12월 참여율70%미만이면 2028년1월부터 전체 예산50%, 2027년12월 참여율120%로 가정')
    s=ask(s,PUBLIC)
    assert not s['result'] and '0~100%' in s['clarification']['prompt']
    assert 'pathway_request' not in s['fields']
    s=ask(s,'2027년12월 참여율60%로 가정');s=ask(s,PUBLIC)
    assert s['result'] and s['result']['document']['branch_events'][0]['triggered'],s['clarification']


def test_invalid_performance_followup_is_correctable_and_can_be_cancelled():
    s=ask(None,BASE+'2027년12월 참여율70%미만이면 2028년1월부터 전체 예산50%, 2027년12월 참여율60%로 가정')
    s=ask(s,PUBLIC);assert s['result'],s['clarification']
    old=deepcopy(s['result'])
    bad=ask(s,'2027년12월 참여율120%로 가정')
    assert not bad['result'] and bad['fields']['pending_performance']
    fixed=ask(bad,'2027년12월 참여율80%로 가정')
    assert fixed['result'] and not fixed['result']['document']['branch_events'][0]['triggered']
    cancelled=ask(bad,'성과 변경 취소')
    assert cancelled['result']['document']==old['document'] and not cancelled['clarification']


def test_incomplete_month_list_is_not_skipped_when_other_parameters_are_valid():
    s=ask(None,BASE+'버스는 매년1월과3월5월에만 설치. 보일러 효과 지연2개월.')
    assert not s['result'] and '설치 월 조건' in s['clarification']['prompt']
    s=ask(s,'버스는 매년1·3·5월에만 설치');s=ask(s,PUBLIC)
    assert s['result'],s['clarification']
    p={p['id']:p for p in s['result']['document']['request']['policies']}
    assert p['boiler']['lag_months']==2
    assert [i for i,v in enumerate(p['bus']['capacity']) if v]==[0,2,4,12,14,16]


def test_missing_rate_value_and_period_need_a_reply_instead_of_the_default_100pct():
    s=ask(None,BASE+'보일러 참여율을 높여줘.')
    assert not s['result'] and '참여율의 적용 정책' in s['clarification']['prompt']
    s=ask(s,'보일러 전체기간 참여율70%');s=ask(s,PUBLIC)
    assert s['result'],s['clarification']
    assert next(p for p in s['result']['document']['request']['policies'] if p['id']=='boiler')['participation']==[.7]*24


def test_species_case_is_normalized_but_co2_is_not_aliased_to_co():
    s=ask(None,BASE+'sox는 증가하면 안 돼')
    assert 'SOx' in s['clarification']['prompt']
    s=ask(s,'sox 전체기간 누적 최소0kg');s=ask(s,PUBLIC)
    assert not s['result'] and s['fields']['pathway_request']['targets'][0]['species']=='SOx'
    s=ask(None,BASE+'CO2는 증가하면 안 돼')
    assert not s['result'] and 'CO2 제약을 CO로 바꾸지' in s['clarification']['prompt']


def test_single_policy_does_not_choose_last_of_two_different_unscoped_timings():
    s=ask(None,BASE.replace('버스와 보일러','보일러')+'효과 지연6개월, 효과 지연2개월')
    assert not s['result'] and '서로 다른 값' in s['clarification']['prompt']
    s=ask(s,'둘째해3억원');assert '서로 다른 값' in s['clarification']['prompt']
    s=ask(s,'보일러 효과 지연3개월');s=ask(s,PUBLIC)
    assert s['result'] and s['result']['document']['request']['policies'][0]['lag_months']==3


def test_repeated_rates_in_a_long_clause_keep_the_nearest_month_for_each_value():
    s=ask(None,BASE+'버스2027년3월 가동률50%하고2027년4월 버스 가동률50%')
    s=ask(s,PUBLIC);assert s['result'],s['clarification']
    p=next(p for p in s['result']['document']['request']['policies'] if p['id']=='bus')
    assert p['duty']==[.5 if i in (2,3) else 1. for i in range(24)]


def test_invalid_initial_setting_reasks_before_offering_the_public_calculation():
    s=ask(None,BASE+'보일러 전체기간 참여율120%')
    assert not s['result'] and PUBLIC not in s['clarification']['choices']
    assert '허용 범위' in s['clarification']['prompt']
    s=ask(s,'버스 효과 지연6개월')
    assert not s['result'] and '허용 범위' in s['clarification']['prompt']
    s=ask(s,'보일러 전체기간 참여율80%');s=ask(s,PUBLIC)
    assert s['result'],s['clarification']


def test_reconfirmed_future_branch_retains_observation_context_and_comparison_options():
    from clicomap.assistant.pathway_conversation import calculate
    from municipal_support import context
    s=ask(None,BASE+'2027년12월 참여율70%미만이면 2028년1월부터 전체 예산50%, 2027년12월 참여율60%로 가정')
    s=ask(s,PUBLIC);r=deepcopy(s['fields']['pathway_request']);r['comparisons']=['zero_lag']
    s=calculate(s,r,context());before=deepcopy(s['result'])
    s=ask(s,'2027년12월 참여율120%로 가정');assert not s['result']
    s=ask(s,'2027년12월 참여율80%로 가정')
    assert s['result'],s['clarification']
    assert s['result']['observation_context']==before['observation_context']
    assert s['fields']['pathway_request']['comparisons']==['zero_lag']
