"""Support-count questions and their next questions retain the user's meaning."""
import pytest
from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.capacity_intake import REFERENCE,DESIGN_UNIT,FINANCIAL_ONLY,PUBLIC_EFFECT_COST
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.assistant.portfolio_parse import MENU
from fiscal_support import resources

QUESTION='서울 강남구에서 저소득층 보일러 교체에5천만원을 쓰려는데 몇 가구를 지원할 수 있나요?'


def ask(s,text,r):return respond(s,text,r,today='2026-10-29')


def ready(question=QUESTION):
    r=resources();s=ask(new_state(),question,r)
    choice=next(c for c in s['clarification']['choices'] if c in (REFERENCE,DESIGN_UNIT))
    s=ask(s,choice,r);assert s['result'],s['clarification']
    assert s['result']['kind']=='capacity';validate_result(s['result'])
    return s,r


def test_novice_count_does_not_invent_horizon_goal_or_physical_defaults():
    s,r=ready();doc=s['result']['document']
    assert doc['conditional_quantity_upper']==83 and '83가구분' in s['messages'][-1]['content']
    assert not {'years','days','annual_gas_m3','minimum_tonnes','portfolio_goal','daily_km'}&s['fields'].keys()
    assert doc['request']['budget_krw']==50_000_000
    s=ask(s,'예산1억원으로 바꿔줘',r)
    assert s['result']['document']['conditional_quantity_upper']==166


@pytest.mark.parametrize('question,upper',[
    ('서울 강남구 보일러 한 대당 지원금을50만원으로 설계하면1억원으로 몇 대 지원할 수 있나요?',200),
    ('서울 강남구 보일러 교체에 총예산5천만원, 보일러 전용2천만원이면 몇 가구까지 지원하죠?',33),
    ('서울 강남구 보일러 신청이40가구인데 예산5천만원으로 몇 집이나 도울 수 있나요?',83),
    ('서울 강남구 보일러 지원 적격 가구는40가구로 확인했어요.5천만원이면 몇 가구를 지원하죠?',40),
    ('서울 강남구 보일러 지원 예산0원이면 몇 가구 가능한가요?',0),
])
def test_native_count_roles(question,upper):
    s,r=ready(question);assert s['result']['document']['conditional_quantity_upper']==upper


def test_plan_is_not_replaced_and_current_program_is_not_verified_by_design_consent():
    s,r=ready('서울 강남구 보일러 지원계획은100가구이고 예산5천만원이에요. 몇 가구 지원이 가능한가요?')
    p=s['result']['document']['requested_plan'];assert p['quantity']==100 and p['required_support_krw']==60_000_000
    assert p['fund_gaps'][0]['gap_krw']==10_000_000
    s,r=ready('서울 강남구에서 지금 신청 가능한 보일러 지원사업으로 몇 가구를 지원할 수 있나요? 예산은5천만원이에요.')
    assert not s['result']['document']['current_program_verified'] and '신규 사업' in s['question']


@pytest.mark.parametrize('question',[
    '서울 강남구 보일러 지원 예산-5천만원이면 몇 가구 가능한가요?',
    '서울 강남구 보일러 지원 예산3천~5천만원이면 몇 가구 가능한가요?',
    '서울 강남구 보일러와 단열을 함께5천만원으로 몇 가구 지원할 수 있나요?',
    '포천시 노후 화물차 저감장치 지원에5천만원이면 몇 대 할 수 있나요?',
    '서울 강남구 구비만5천만원인데 보일러 국비 매칭을 받으면 몇 가구 가능한가요?',
])
def test_invalid_other_technology_or_unresolved_funds_never_become_boiler_count(question):
    r=resources();s=ask(new_state(),question,r);assert not s['result']
    s=ask(s,CONFIRM,r);assert not s['result']


def test_uncertain_unit_reply_updates_unit_not_total_budget():
    r=resources();s=ask(new_state(),'서울 강남구 보일러 대당60만원인데 맞는지는 모르겠어요. 예산5천만원으로 몇 가구 지원하나요?',r)
    assert not s['result'] and s['pending_recheck']['keys']==['unit_support_krw']
    s=ask(s,'50만원',r);assert s['fields']['unit_support_krw']==500000 and s['fields']['budget_million']==50
    s=ask(s,DESIGN_UNIT,r);assert s['result']['document']['conditional_quantity_upper']==100


@pytest.mark.parametrize('outcome',['건강편익은','주민 건강편익도'])
def test_no_health_request_is_not_a_health_optimization(outcome):
    s,r=ready(f'서울 강남구 보일러 지원 가능 가구 수만 보고 싶어요. {outcome} 필요 없고 예산5천만원입니다.')
    assert s['fields'].get('decision_context')!='health' and s['result']['document']['conditional_quantity_upper']==83


def test_effect_followup_uses_declared_scenario_and_checks_a_real_period():
    s,r=ready();s=ask(s,'그83가구를 지원하면 NOx는 얼마나 줄어요?',r)
    assert not s['result'] and s['fields']['quantity_mode']=='effects_requested'
    assert s['fields']['boiler_quantity']==83 and '평가' in s['clarification']['prompt']
    s=ask(s,'6개월 동안',r);s=ask(s,CONFIRM,r)
    assert s['result'],s['clarification']
    assert s['result']['kind']=='calendar' and s['result']['document']['request']['boiler_quantity']==83
    assert s['result']['document']['request']['bus_quantity']==0


def test_ambiguous_previous_quantity_asks_plan_or_budget_bound():
    s,r=ready('서울 강남구 보일러 지원계획은100가구이고 예산5천만원이에요. 몇 가구 지원이 가능한가요?')
    s=ask(s,'그만큼 지원하면 NOx 효과는 얼마나 돼요?',r)
    assert not s['result'] and s['pending_recheck']['origin']=='capacity_effect_quantity'
    assert len(s['clarification']['choices'])==2
    s=ask(s,'83',r);assert s['fields']['boiler_quantity']==83 and s['fields']['execution_mode']=='fixed'


def test_other_objective_is_retained_after_financial_only_view():
    r=resources();s=ask(new_state(),'서울 강남구에서 건강편익을 우선하는 보일러 지원 사업을 검토해줘',r)
    s=ask(s,QUESTION,r);assert s['fields']['decision_context']=='health' and not s['result']
    s=ask(s,FINANCIAL_ONLY,r);s=ask(s,REFERENCE,r)
    assert s['result']['kind']=='capacity' and s['fields']['decision_context']=='health'
    s=ask(s,'그83가구의 NOx 효과를 계산해줘',r)
    assert not s['result'] and s['fields']['decision_context']=='health'


def test_financial_only_followup_retains_explicitly_referenced_municipality():
    from clicomap.assistant.interpretation import create,validate
    r=resources();s=ask(new_state(),'서울 강남구 보일러 교체 사업의 건강영향을 검토해줘',r)
    s=ask(s,'그럼 같은 지역에서 보일러 교체에 예산5천만원이면 몇 가구를 지원하나요?',r)
    assert s['fields']['region']=='11680' and s['fields']['decision_context']=='health'
    s=ask(s,FINANCIAL_ONLY,r);s=ask(s,REFERENCE,r)
    assert s['result']['document']['conditional_quantity_upper']==83
    trace=create(s['result'],s['extraction'])
    assert validate(trace,s['result'])==trace and len(trace['steps'])==3


def test_support_count_with_requested_health_impact_stays_in_health_intake():
    r=resources();s=ask(new_state(),'서울 강남구에서 보일러 예산5천만원으로 몇 가구를 지원하고 주민 건강영향도 볼 수 있을까요?',r)
    assert s['route']=='regional_iam' and not s['result']


def test_user_unit_cost_is_not_silently_used_or_replaced_in_effect_engine():
    s,r=ready('서울 강남구 보일러 대당 지원금을50만원으로 설계하면1억원으로 몇 가구 지원할 수 있나요?')
    s=ask(s,'그200가구를 지원하면 NOx는 얼마나 줄어요?',r)
    assert not s['result'] and PUBLIC_EFFECT_COST in s['clarification']['choices']
    s=ask(s,PUBLIC_EFFECT_COST,r)
    assert 'unit_support_krw' not in s['fields'] and s['fields']['boiler_quantity']==200


@pytest.mark.parametrize('question',[
    '서울 강남구에서 예산1억원으로 버스 장치와 보일러를 몇 대씩 지원할 수 있나요?',
    '서울 강남구에서 보일러는 제외하고 버스 장치에 예산1억원이면 몇 대 지원할 수 있나요?',
    '서울 강남구에서 가구당 보일러2대에 지원금5천만원이면 몇 가구 지원할 수 있나요?',
])
def test_other_policy_counts_and_multiple_units_per_household_need_their_own_scope(question):
    r=resources();s=ask(new_state(),question,r)
    assert not s['result'];s=ask(s,REFERENCE,r);assert not s['result']


def test_generic_supported_menu_does_not_choose_boiler_count_for_a_truck_question():
    r=resources();s=ask(new_state(),'포천시 화물차 저감장치에 예산5천만원이면 몇 대 지원할 수 있나요?',r)
    assert not s['result'];s=ask(s,MENU,r)
    assert not s['result'] and '물량' in s['clarification']['prompt']


@pytest.mark.parametrize('unit',['2','10','두'])
def test_multiple_boilers_per_household_are_not_reported_as_the_same_household_count(unit):
    r=resources();s=ask(new_state(),'서울 강남구에서 가구당 보일러'+unit+'대에 예산5천만원이면 몇 가구 지원할 수 있나요?',r)
    assert not s['result'];s=ask(s,REFERENCE,r)
    assert not s['result'] and '가구' in s['clarification']['prompt']


def test_percentage_reply_is_not_a_declared_installation_count():
    s,r=ready('서울 강남구 보일러 지원계획100가구이고 예산5천만원으로 몇 가구 가능한가요?')
    s=ask(s,'그만큼 지원하면 NOx는 얼마나 줄어요?',r)
    s=ask(s,'40%',r)
    assert not s['result'] and s['fields'].get('boiler_quantity') is None
    assert '비율' in s['clarification']['prompt']
    s=ask(s,'40',r)
    assert s['fields']['boiler_quantity']==40 and s['fields']['execution_mode']=='fixed'


def test_followup_application_plan_eligibility_and_unit_price_need_not_repeat_the_whole_question():
    s,r=ready();s=ask(s,'신청40가구이고 지원 계획은100가구예요',r)
    assert s['result'],s['clarification']
    d=s['result']['document'];assert d['request']['applicant_quantity']==40 and d['requested_plan']['quantity']==100
    assert d['conditional_quantity_upper']==83 and d['requested_plan']['fund_gaps'][0]['gap_krw']==10_000_000
    s=ask(s,'적격 상한은40가구입니다',r)
    assert s['result']['document']['conditional_quantity_upper']==40
    s=ask(s,'대당 지원금50만원으로 바꿔줘',r)
    assert s['result'],s['clarification']
    assert s['result']['document']['rate']['value_krw']==500000
    assert s['result']['document']['request']['budget_krw']==50_000_000


@pytest.mark.parametrize('text,key,reply',[
    ('대당60만원과 대당50만원 중 어느 것으로 바꿀지 모르겠어요','unit_support_krw','50만원'),
    ('지원 계획은100가구에서200가구로 바꿀게요','boiler_quantity','200'),
    ('신청40가구에서30가구로 변경됐어요','boiler_applicants','30'),
    ('적격 상한을 바꿔줘','boiler_capacity','40'),
])
def test_contextual_ambiguous_or_missing_replacement_keeps_a_typed_pending_question(text,key,reply):
    s,r=ready();s=ask(s,text,r)
    assert not s['result'] and s['pending_recheck']['keys']==[key]
    s=ask(s,REFERENCE,r);assert not s['result']
    s=ask(s,reply,r);assert s['fields'][key]==(500000 if key=='unit_support_krw' else int(reply))
    if not s['result']:s=ask(s,DESIGN_UNIT,r)
    assert s['result'],s['clarification']


def test_current_program_question_does_not_reuse_previous_design_permission():
    s,r=ready();s=ask(s,'현재 공고에 남아 있는 실제 지원 물량을 알려줘',r)
    assert not s['result'] and s['fields']['quantity_basis']=='current_program_requested'
    assert REFERENCE in s['clarification']['choices']
    s=ask(s,REFERENCE,r)
    assert s['result'] and not s['result']['document']['current_program_verified']
