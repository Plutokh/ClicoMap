"""Full question/clarification/calculation transitions, not adapter-only stubs."""
from pathlib import Path
import json
import pytest
from clicomap.assistant.conversation import new_state,respond
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.assistant.conversation_models import validate_result
from fiscal_support import resources,selected

ROOT=Path(__file__).resolve().parents[1]
QUESTIONS=json.loads((ROOT/'data/evaluations/2026-10-29/funding_holdouts.json').read_text('utf-8'))['questions']
NUMERIC={'F01','F02','F03','F10','F11','F14','F19'}


def ask(s,q,r):return respond(s,q,r,today='2026-10-29')


@pytest.mark.parametrize('item',QUESTIONS,ids=lambda q:q['id'])
def test_twenty_frozen_fiscal_questions_reach_the_actual_conversation_boundary(item):
    r=resources();s=ask(new_state(),item['question'],r)
    if CONFIRM in (s.get('clarification') or {}).get('choices',[]):s=ask(s,CONFIRM,r)
    if item['id'] not in NUMERIC:
        assert not s['result'] and s['clarification']
        for followup in (CONFIRM,'NOx 우선'):
            s=ask(s,followup,r);assert not s['result']
        return
    assert s['result'] and s['result']['kind']=='calendar',s['clarification']
    result=s['result'];assert validate_result(result)==result;doc=result['document'];p=selected(doc)
    assert doc['model']=='earmarked_calendar_policy_v1'
    if item['id'] in ('F01','F02'):assert p['quantities']==[1,33] and p['public_cost_krw']==35_575_000
    if item['id']=='F02':assert doc['request']['budget_krw'] is None and p['constraint_flags']['budget']=='not_set'
    if item['id'] in ('F03','F11'):assert p['quantities'][1]==0
    if item['id']=='F14':assert p['quantities']==[0,83]
    if item['id'] in ('F10','F19'):assert p['quantities']==[3,4]
    assert all(x['status']=='pass' for x in p['resource_ledger'])


def test_per_policy_funds_survive_budget_period_region_and_generic_consent_updates():
    r=resources();s=ask(new_state(),QUESTIONS[0]['question'],r);s=ask(s,CONFIRM,r)
    for text in ['예산6천만원','기간을2년으로 바꿔줘','같은 조건으로 서울 관악구','NOx 우선',CONFIRM]:
        s=ask(s,text,r)
        assert s['fields']['vehicle_fund_krw']==30_000_000 and s['fields']['boiler_fund_krw']==20_000_000
        if s['result']:
            doc=s['result']['document'];assert all(x['status']=='pass' for x in selected(doc)['resource_ledger'])


@pytest.mark.parametrize('text',['전용 가능하지 않아.','전용 가능한지 확인해줘.','전용 가능해도 목적별 한도는 유지해줘.','“전용 가능해”는 예시야.'])
def test_nonaffirmative_transfer_after_confirmation_does_not_release_caps(text):
    r=resources();s=ask(new_state(),QUESTIONS[0]['question'],r);s=ask(s,CONFIRM,r);s=ask(s,text,r)
    assert s['fields']['vehicle_fund_krw']==30_000_000 and s['fields']['boiler_fund_krw']==20_000_000
    s=ask(s,CONFIRM,r)
    if s['result']:assert selected(s['result']['document'])['quantities']==[1,33]


def test_affirmative_transfer_and_later_retraction_have_distinct_records_and_reconfirmation():
    r=resources();s=ask(new_state(),QUESTIONS[0]['question'],r);s=ask(s,CONFIRM,r)
    s=ask(s,'서로 전용할 수 있어.',r)
    if not s['result'] and CONFIRM in s['clarification']['choices']:s=ask(s,CONFIRM,r)
    assert s['result'],s['clarification']
    assert selected(s['result']['document'])['quantities']==[3,4]
    assert s['fields']['advisory_vehicle_fund_krw']==30_000_000 and 'vehicle_fund_krw' not in s['fields']
    s=ask(s,'아니야, 전용할 수 없어.',r);assert not s['result'] and '실제 한도' in s['clarification']['prompt']
    s=ask(s,CONFIRM,r);assert not s['result']
    s=ask(s,'차량 예산3천만원과 보일러 예산2천만원을 각각 지켜줘.',r)
    assert s['result'] and selected(s['result']['document'])['quantities']==[1,33]


@pytest.mark.parametrize('noun,expected',[('LNG 보일러 지원을 해서',[0,83]),('버스 PMNOx 장치를 지원해서',[3,0]),('보일러 사업으로만',[0,83])])
def test_positive_technology_focus_never_adds_an_unrequested_policy(noun,expected):
    r=resources();s=ask(new_state(),'서울 강남구에서3년간 예산5천만원으로 '+noun+' NOx를 가장 많이 줄여줘.',r)
    s=ask(s,CONFIRM,r);assert s['result'],s['clarification']
    assert selected(s['result']['document'])['quantities']==expected


def test_reincluding_a_policy_releases_focus_but_keeps_fiscal_and_physical_conditions():
    r=resources();s=ask(new_state(),'서울 강남구에서3년간 예산5천만원으로 LNG 보일러 지원을 해서 NOx를 가장 많이 줄여줘.',r)
    s=ask(s,CONFIRM,r);assert selected(s['result']['document'])['quantities']==[0,83]
    s=ask(s,'버스도 포함해줘.',r);s=ask(s,CONFIRM,r)
    assert s['result'] and s['fields']['execution_focus']=='both' and selected(s['result']['document'])['quantities']==[3,4]


def test_a_short_budget_answer_keeps_the_six_month_question_and_reaches_calculation():
    r=resources();s=ask(new_state(),'서울 강남구에서6개월간 NOx를 줄일 정책 조합을 추천해줘',r)
    assert s['pending_recheck']['keys']==['budget_million']
    s=ask(s,'5천만원',r);assert s['fields']['budget_million']==50 and s['fields']['period_months']==6
    assert CONFIRM in s['clarification']['choices'];s=ask(s,CONFIRM,r)
    assert s['result'] and s['result']['document']['request']['end']=='2027-04-28'


def test_fiscal_update_does_not_replace_a_previously_named_traffic_restriction_mechanism():
    r=resources();s=ask(new_state(),'서울 강남구에서 이틀간 차량 운행제한을 평가해줘. NOx10% 감축, 예산2천만원.',r)
    s=ask(s,'차량 전용 예산1천만원까지만 가능해.',r)
    assert s['route']=='comparison' and s['fields']['policy']=='vehicle_restriction'
    assert not s['result'] and '현재 정책 경로' in s['clarification']['prompt']
