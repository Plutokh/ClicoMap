"""Applicant counts require a typed, meaningful reply before calendar effects."""
from copy import deepcopy
import pytest
from clicomap.assistant.conversation import new_state,respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.portfolio_parse import CONFIRM
from fiscal_support import resources

CASES=[
    ('서울 강남구에서6개월 예산1억원으로 보일러만 NOx 감축량 최대. 보일러 최대100대이고 신청40가구입니다.','boiler_capacity'),
    ('서울 강남구에서3년 예산1억원으로 보일러만 NOx 감축량 최대. 보일러 최대100대 가능하지만 신청40가구입니다.','boiler_capacity'),
    ('서울 강남구에서6개월간 보일러만으로 NOx 최소1kg을 가장 적은 공공지원금으로 달성해줘. 보일러 최대100대이고 신청40가구입니다.','boiler_capacity'),
    ('서울 강남구에서6개월간 보일러100대를 교체할 때 효과를 알려줘. 신청40가구입니다.','boiler_quantity'),
]


def ask(s,text,r):return respond(s,text,r,today='2026-10-29')


@pytest.mark.parametrize('question,key',CASES)
@pytest.mark.parametrize('bare',[False,True])
def test_calendar_and_fiscal_optimization_and_fixed_quantity_accept_a_bound_reply(question,key,bare):
    r=resources();s=ask(new_state(),question,r)
    assert s['result'] is None and s['pending_recheck']['keys']==[key]
    assert s['pending_recheck']['origin']=='model_missing_input'
    choices=s['clarification']['choices'];assert choices
    before=deepcopy(s)
    s=ask(s,'40' if bare else choices[0],r)
    assert s['fields'][key]==40 and s['fields']['uptake_basis']=='confirmed_execution'
    assert s['fields']['boiler_applicants']==40
    s=ask(s,CONFIRM,r);assert s['result'],s['clarification']
    doc=s['result']['document'];assert doc['request'][key]==40
    assert all(p['quantities'][1]<=40 for p in doc['candidates'])
    assert validate_result(s['result'])==s['result']
    assert before['result'] is None and before['fields']['uptake_basis']=='needs_recheck'


def test_plan_hypothesis_does_not_turn_applicants_into_actual_installations():
    r=resources();s=ask(new_state(),CASES[-1][0],r)
    choice=next(x for x in s['clarification']['choices'] if '100대' in x)
    s=ask(s,choice,r);s=ask(s,CONFIRM,r)
    assert s['result'] and s['result']['document']['request']['boiler_quantity']==100
    assert s['fields']['boiler_applicants']==40 and s['fields']['uptake_basis']=='planned_scenario'


def test_new_application_count_requires_new_eligibility_confirmation():
    r=resources();s=ask(new_state(),CASES[0][0],r)
    s=ask(s,'40',r);s=ask(s,CONFIRM,r);assert s['result']
    s=ask(s,'보일러 신청이20가구로 바뀌었어요',r)
    assert s['result'] is None and s['pending_recheck']['keys']==['boiler_capacity']
    assert s['fields']['boiler_capacity']==40 and s['fields']['boiler_applicants']==20
    s=ask(s,'20',r);assert s['result'],s['clarification']
    assert s['result']['document']['request']['boiler_capacity']==20
    assert all(p['quantities'][1]<=20 for p in s['result']['document']['candidates'])
