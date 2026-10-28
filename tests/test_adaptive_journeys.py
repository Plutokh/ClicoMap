"""Regressions from diverse municipal analyst conversations, without live credentials."""
import json
import pytest

from clicomap.assistant.conversation import new_state,respond
from clicomap.assistant.portfolio_parse import CONFIRM,MENU
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.interpretation import create as trace_create
from clicomap.reporting.municipal_brief import create,validate,exports
from clicomap.reporting.result_purpose import resolve
from clicomap.planning.municipal_context import unavailable
from calendar_support import resources

TODAY='2026-10-28'
Q='서울 강남구에서 예산1억원으로 3년 NOx를 가장 많이 줄이는 정책을 추천해줘. 버스최대3대, 보일러최대60대'


def ask(state,text,r):return respond(state,text,r,today=TODAY)


def ready(question=Q):
    r=resources();s=ask(new_state(),question,r)
    assert s['result'] is None and CONFIRM in s['clarification']['choices'],s['clarification']
    s=ask(s,CONFIRM,r);assert s['result'],s['clarification']
    return s,r


def test_fixed_requested_quantity_is_not_an_optimized_affordable_subset():
    s,r=ready('서울 강남구에서 3년 버스3대와 보일러60대를 설치하면 각각 NOx가 얼마나 줄어? 예산5천만원')
    doc=s['result']['document'];assert doc['model']=='fixed_execution_effects_v1'
    plan=next(p for p in doc['candidates'] if p['id']==doc['requested_plan_id'])
    assert plan['quantities']==[3,60] and plan['public_cost_krw']==83_325_000
    assert plan['constraint_statuses']['budget']['overrun_krw']==33_325_000 and doc['best_ids']==[]
    assert [p['quantity'] for p in doc['policy_contributions']]==[3,60]
    s=ask(s,'예산 안에서 가장 많이 줄이는 정책 조합으로 다시 최적화해줘',r)
    if s['result'] is None and CONFIRM in s['clarification']['choices']:s=ask(s,CONFIRM,r)
    assert s['result']['document']['model']=='municipal_policy_portfolio_v1'
    assert 'bus_quantity' not in s['fields'] and 'boiler_quantity' not in s['fields']
    assert s['result']['document']['candidates'][0]['public_cost_krw']<=50_000_000


def test_invalid_period_retains_new_budget_but_never_reuses_old_period_silently():
    s,r=ready();s=ask(s,'기간1.3년으로 바꿔',r)
    assert not s['result'] and 'years' in s['pending_recheck']['keys']
    s=ask(s,'예산5천만원',r)
    assert not s['result'] and s['fields']['budget_million']==50
    s=ask(s,'같은 조건으로 다시 계산해줘',r);assert not s['result']
    s=ask(s,'기간1년으로',r)
    assert s['result'] and s['result']['document']['request']['end']=='2027-10-27'
    assert s['result']['document']['request']['budget_krw']==50_000_000


@pytest.mark.parametrize('invalid_period',['1.3년','6~12개월'])
def test_same_sentence_valid_budget_survives_invalid_period_and_replays(invalid_period):
    s,r=ready();s=ask(s,f'예산5천만원으로 기간{invalid_period}로 바꿔줘',r)
    assert not s['result'] and s['fields']['budget_million']==50
    assert 'years' in s['pending_recheck']['keys']
    s=ask(s,'3년',r);result=s['result'];assert result,s['clarification']
    assert result['document']['request']['budget_krw']==50_000_000
    assert '예산5천만원' in result['adapter_request']['question']
    assert result['document']['candidates'][0]['quantities']==[3,4]
    review=create(result,unavailable('11680','합성 관측 없음'),trace_create(result,s['extraction']))
    assert validate(json.loads(exports(review)['json']))==review


@pytest.mark.parametrize('period,expected_end',[('6개월','2027-04-27'),('1년6개월','2028-04-27')])
def test_new_budget_and_supported_month_period_recalculate_without_reusing_the_old_year(period,expected_end):
    s,r=ready();s=ask(s,f'예산5천만원으로 기간{period}로 바꿔줘',r)
    assert s['result'],s['clarification']
    req=s['result']['document']['request']
    assert req['end']==expected_end and req['budget_krw']==50_000_000
    assert not {'years','days'}&s['fields'].keys()


def test_valid_budget_survives_same_sentence_invalid_count_until_repaired():
    s,r=ready();s=ask(s,'예산5천만원으로 바꾸고 버스 최대-3대',r)
    assert not s['result'] and s['fields']['budget_million']==50 and s['pending_recheck']
    s=ask(s,'버스 최대3대',r)
    assert s['result']['document']['request']['budget_krw']==50_000_000
    review=create(s['result'],unavailable('11680','합성 관측 없음'),trace_create(s['result'],s['extraction']))
    assert validate(json.loads(exports(review)['json']))==review


def test_secondary_species_display_keeps_primary_optimization_objective():
    s,r=ready();before=s['result']['document']['candidates'][0]['quantities']
    s=ask(s,'NOx를 가장 많이 줄이는 것이 중요하고 CO 효과도 함께 알려줘',r)
    assert s['result']['document']['request']['goal']=='NOx'
    assert s['result']['document']['candidates'][0]['quantities']==before
    assert len(s['result']['document']['candidates'][0]['minimum_reductions'])==9


@pytest.mark.parametrize('question',[
    '서울 강남구에서 3년 전체 사업비 예산1억원으로 NOx 최대 정책 조합 추천',
    '서울 강남구에서 3년 예산1억원으로 NOx 최대 정책 조합 추천, 연간운영비500만원',
])
def test_unconnected_financial_boundary_is_reconfirmed_not_discarded(question):
    r=resources();s=ask(new_state(),question,r)
    assert not s['result'] and '합산 공공지원금 예산으로 검토' in s['clarification']['choices']
    s=ask(s,'합산 공공지원금 예산으로 검토',r)
    assert CONFIRM in s['clarification']['choices']
    s=ask(s,CONFIRM,r);assert s['result']
    assert s['result']['document']['request']['budget_scope']=='public_support_reserve'


@pytest.mark.parametrize('technology',['전기버스','LPG 보일러','히트펌프'])
def test_unsupported_technology_is_not_substituted_with_connected_factors(technology):
    r=resources();s=ask(new_state(),f'서울 강남구에서 3년 예산1억원 NOx 우선 정책조합, {technology} 설치를 비교해줘',r)
    assert not s['result'] and MENU in s['clarification']['choices']


def test_bare_budget_reply_requires_currency_unit():
    s,r=ready();s=ask(s,'예산을 줄여줘',r);assert not s['result']
    s=ask(s,'50',r);assert not s['result'] and '단위' in s['clarification']['prompt']
    for partial in ('5천','오천'):
        s=ask(s,partial,r);assert not s['result'] and s['route']=='portfolio' and s['fields']['region']=='11680'
    s=ask(s,'5천만원',r)
    assert s['result']['document']['request']['budget_krw']==50_000_000


@pytest.mark.parametrize('phrase',['가장 적은 공공지원금','최소 공공지원금','가장 적은 비용'])
def test_plain_language_minimum_funding_is_not_maximum_reduction(phrase):
    s,_=ready(f'서울 강남구에서 예산1억원, 3년 동안 NOx를 최소100kg 줄이는 {phrase} 대안을 찾아줘. 버스최대3대 보일러최대60대')
    doc=s['result']['document']
    assert doc['request']['mode']=='min_cost' and resolve(s['result'])['purpose']=='target'
    assert doc['candidates'][0]['quantities']==[1,0] and doc['candidates'][0]['public_cost_krw']==15_775_000


def test_purpose_followups_reorder_evidence_without_changing_request_parameters():
    s,r=ready();expected=s['result']['document']['request'].copy();expected.pop('question')
    for text,purpose in [('감축량만 정확히 보여줘','effects'),('이전 관측을 보여줘','evidence'),('왜 이 정책이 더 나아?','comparison')]:
        s=ask(s,text,r);result=s['result'];assert result,s['clarification']
        actual=result['document']['request'].copy();actual.pop('question')
        assert actual==expected and resolve(result)['purpose']==purpose
        trace=trace_create(result,s['extraction']);review=create(result,unavailable('11680','시험 관측 없음'),trace)
        packet=exports(review);restored=json.loads(packet['json'])
        assert validate(restored)==review and exports(restored)==packet
        assert '질문 해석' in packet['html'] and '질문해석·계산전달' in packet['csv'].decode('utf-8-sig')
        assert validate_result(result)==result

