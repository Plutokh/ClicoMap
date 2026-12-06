"""Keep annual travel, grant accounting and model-year evidence distinct."""

import json

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.planning.school_bus_transition import CAPSS_CHOICE, LPG_CHOICE, YEAR_CHOICE
from clicomap.reporting.calculation_record import build


REGIONS = [{'code':'28177','name':'인천광역시 미추홀구'}, {'code':'11560','name':'서울특별시 영등포구'}]
INTRO = '인천 미추홀구입니다. 통학버스 교체 보조를 시범적으로 추진합니다. '
COMPARE = '같은 예산으로 LPG 교체 35대와 전기차 교체 15대를 비교해주세요.'
LOG = '연간 주행거리는 학교가 제공한 기록이에요.'
TRAVEL = '대당 연간 주행거리 16,000km.'
FACTORS = '경유 NOx 계수 2g/km, LPG NOx 계수 0.3g/km.'
VACATION = '방학 운행을 빼면 각 차종의 연간 효과가 얼마나 달라지나요?'
VACATION_DISTANCE = '대당 방학 주행거리 2,000km.'
COSTS = '보조금과 차량 구매 총비용을 별도 열로 보여주세요.'
PRICES = 'LPG 대당 구매가 4천500만원, 전기차 대당 구매가 9500만원, 전기차 대당 보조금 3500만원.'
BUDGET = '공공 보조금 기준. 예산 한도 6억원.'
YEAR = '배출계수 연식이 차량 실제 제작 연도와 다른 경우 어떤 기준을 써야 하나요?'
CAPSS = CAPSS_CHOICE.format(size='중형')


def ask(*texts,state=None,**options):
    for text in texts:
        state = respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)
        assert state['route']=='school_bus_transition'
    return state


def work(state):
    return state['result']['document']['work']


def test_source_acknowledgement_preserves_scope_and_requires_a_number():
    start = ask(INTRO+COMPARE)
    assert start['pending_recheck']['keys']==['annual_km']
    assert [row['value'] for row in start['result']['metrics']]==[24,1]
    assert '35 − 11 = 24 대' in [row.expression for row in build(start['result'])[1]]
    marked = ask(LOG,state=start)
    assert work(marked)['travel']['annual_km'] is None
    ambiguous = ask('전체 차량 연간 주행거리 560,000km.',state=marked)
    assert ambiguous['fields']==marked['fields'] and '전체 합계' in ambiguous['clarification']['prompt']
    travelled = ask(TRAVEL,state=marked)
    assert {spec.key:(value,status) for spec,value,status in checklist(travelled,REGIONS)}['annual_km']==(16000,'사용자가 학교 기록으로 명시한 거리')
    complete = ask(FACTORS,state=travelled)
    assert work(complete)['arms']['lpg']['effects']['annual_km']==952
    assert work(complete)['arms']['ev']['effects']['annual_km']==480
    assert complete['pending_recheck']['keys']==['budget']


def test_vacation_exclusion_replays_exact_substitution_and_keeps_record_consistent():
    state = ask(INTRO+COMPARE,TRAVEL,FACTORS,VACATION)
    assert state['pending_recheck']['keys']==['vacation_km']
    assert work(state)['travel']['term_km'] is None
    invalid = ask('대당 방학 주행거리 18,000km.',state=state)
    assert invalid['fields']==state['fields'] and '일치해야' in invalid['clarification']['prompt']
    final = ask(VACATION_DISTANCE,state=state)
    assert work(final)['travel']['term_km']==14000
    assert [metric['value'] for metric in final['result']['metrics']]==[833,420,119,60]
    result = final['result']
    assert '35 × 14,000 × (2 − 0.3) ÷ 1,000 = 833 kg/년' in [row.expression for row in build(result)[1]]
    package = exports(result)
    assert validate_result(json.loads(package['json']))==result
    assert '14,000' in package['html']


def test_same_budget_can_use_grant_or_total_purchase_without_mixing_them():
    with_prices = ask(INTRO+COMPARE,COSTS,PRICES)
    assert with_prices['pending_recheck']['keys']==['lpg_grant']
    by_grant = ask(LPG_CHOICE,BUDGET,state=with_prices)
    lpg,ev = work(by_grant)['arms'].values()
    assert (lpg['purchase'],lpg['subsidy'],lpg['out_of_pocket'],lpg['balance'])==(1_575_000_000,105_000_000,1_470_000_000,495_000_000)
    assert (ev['purchase'],ev['subsidy'],ev['balance'])==(1_425_000_000,525_000_000,75_000_000)
    by_purchase = ask('차량 구매 총액 기준',state=by_grant)
    assert work(by_purchase)['arms']['ev']['balance']==-825_000_000
    assert '입력 예산 초과' in by_purchase['result']['summary']
    table = by_purchase['result']['tables']['구매비와 보조금'][0]
    assert table['차량 구매 총액(원)']==1_575_000_000 and table['공공 보조금(원)']==105_000_000


def test_capss_choice_only_applies_matching_model_year_cohorts():
    prior = ask(INTRO+COMPARE,TRAVEL,CAPSS)
    assert prior['pending_recheck']['keys']==['speed']
    matched = ask('평균차속 30km/h.', '실제 제작연도 2019년, 배출계수 적용연식 2018년.',state=prior)
    assert not work(matched)['year_conflict']
    assert work(matched)['factors']['diesel']==pytest.approx(42.7393*30**-1.2949)
    assert work(matched)['factors']['lpg']==pytest.approx(.1246*30**-.441)
    assert any('0.1246 × 30^(-0.441)' in row.expression for row in build(matched['result'])[1])
    conflict = ask('실제 제작연도 2014년.',state=matched)
    assert work(conflict)['year_conflict'] and work(conflict)['arms']['lpg']['effects']['annual_km'] is None
    guidance = ask(INTRO+YEAR)
    assert '두 연도가 같은 표 구간' in guidance['result']['summary']
    assert not guidance['result']['metrics']
    manual = ask(INTRO+COMPARE,TRAVEL,FACTORS,'실제 제작연도 2019년, 배출계수 적용연식 2018년.')
    verified = ask(YEAR_CHOICE,state=manual)
    assert work(verified)['arms']['lpg']['effects']['annual_km']==952


def test_provider_rejection_and_nonlocal_reference_leave_prior_scope(monkeypatch):
    from clicomap.assistant import provider

    prior = ask(INTRO+COMPARE,TRAVEL,FACTORS)
    outside = ask(INTRO.replace('인천 미추홀구','서울 영등포구')+COMPARE,COSTS,PRICES)
    assert LPG_CHOICE not in outside['clarification']['choices']
    assert not any(row['label'].startswith('인천') for row in outside['result']['inputs'])
    seen = []

    def incomplete(_,payload,_schema,**_options):
        assert all(item['quote'] in payload['question'] for item in payload['source_inputs'])
        seen.append(payload)
        return {'input_ids':[]}

    monkeypatch.setattr(provider,'request_json',incomplete)
    held = ask(VACATION,state=prior,use_llm=True,config=object())
    assert held['fields']==prior['fields'] and held['result']==prior['result']
    assert held['extraction']['interpreter']=='llm_rejected' and 'validation_feedback' in seen[1]
