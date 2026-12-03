from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.dashboard.policy_workbench import context_facts
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports
from clicomap.reporting.market_electrification import summary_columns


REGIONS = {'regions': [{'code':'26110','name':'부산광역시 중구'}]}
OPENING = '부산 중구입니다. 시장 노점의 가스와 숯 연료를 전기로 바꾸는 시범을 검토합니다. '
COST = OPENING+'노점 25곳에 인입공사를 해주는 안과 이동식 배터리를 대여하는 안을 비교해주세요.'
DAYS = OPENING+'야시장 개장일을 여름철 30일에서 45일로 늘리면 연간 비용과 감축이 어떻게 바뀌어요?'
LEDGER = OPENING+'연료 구매 영수증을 실제 노점별 사용량으로 써도 되나요?'
EMISSIONS = OPENING+'사용 전력의 배출과 시장 골목의 직접 배출을 분리해서 보고 싶어요.'
SEPARATE = '월 전기 기본요금은 별도입니다.'
COST_INPUTS = ('노점당 인입 견적 50만원, 노점당 하루 배터리 임차료 1만2천원, 노점당 하루 공급 전력량 4kWh, '
               '충전비 별도, 충전 효율 80%, 공통 전기 단가 160원/kWh.')
EMISSIONS_INPUTS = ('PM2.5, 노점당 하루 LPG 0.6kg, 노점당 하루 숯 0.3kg. LPG 연소 계수 0.05g/kg, '
                    '숯 배출계수 5g/kg, 소비단 전기 배출계수 0.1g/kWh, 연료 대체율 100%.')


def run(*questions, use_llm=False, config=None):
    state=None
    for text in questions:
        state=send(state,text,use_llm=use_llm,config=config)
    return state


def send(state,text,**kwargs):
    return respond(state,text,REGIONS,today='2026-11-23',**kwargs)


def work(state):
    return state['result']['document']['trace']


@pytest.mark.parametrize(('question','focus','field'), [
    (COST,'cost','days'),(DAYS,'days','sites'),(LEDGER,'ledger','ledger_fuel'),(EMISSIONS,'emissions','sites'),
])
def test_original_journeys_separate_intents(question,focus,field):
    state=run(question)
    assert state['route']=='market_electrification'
    assert state['fields']['focus']==focus and state['fields']['region']=='26110'
    assert state['clarification']['field']==field
    if focus=='cost':
        assert ('전환 노점 수','25 곳') in context_facts(state,REGIONS['regions'])


def test_fixed_cost_and_rental_cost_change_differently_with_opening_days():
    before=run(COST,SEPARATE,'30일입니다.',COST_INPUTS)
    current=work(before)['present']
    assert (current['wire_first'],current['battery_first'])==(12_980_000,9_600_000)
    assert (current['delivered'],current['charged'])==(3000,3750)
    assert not before.get('clarification')
    after=send(before,'개장일을 45일로 바꿔줘.')
    assert after['fields']['earlier_days']==30 and not after.get('clarification')
    assert (work(after)['present']['wire_first'],work(after)['present']['battery_first'])==(13_220_000,14_400_000)
    assert work(after)['change']=={'wire_first':240_000,'battery_first':4_800_000}
    result=after['result']
    validate_result(result)
    columns=summary_columns(result,record(result))
    assert all([row.label for row in column]==[row.label for row in columns[0]] for column in columns)
    assert '13,220,000 − 12,980,000 = 240,000 원' in {row.expression for row in columns[1]}
    assert '설치·운영비' in exports(result)['html']
    tampered=deepcopy(result)
    tampered['metrics'][0]['value'] += 1
    with pytest.raises(ValueError):
        validate_result(tampered)


def test_basic_fee_uses_contract_months_and_charging_in_rent_is_counted_once():
    state=run(COST,SEPARATE,'30일입니다.',COST_INPUTS,'월 기본요금 포함.')
    assert state['clarification']['field']=='wire_monthly' and state['view_request']=='대화'
    state=send(state,'임차료에 충전비 포함. 인입안 전체 월 기본요금 10만원, 인입안 계약 2개월.')
    current=work(state)['present']
    assert current['battery_first']==9_000_000
    assert current['wire_first']==13_180_000
    state=send(state,'인입안 계약 3개월.')
    assert work(state)['present']['wire_first']==13_280_000
    assert state['fields']['days']==30


def test_receipts_are_not_used_as_fuel_without_inventory_and_other_draws():
    state=run(LEDGER,'LPG입니다.','500kg입니다.')
    assert work(state)['ledger']=={'purchased':500,'used':None,'average':None}
    assert state['clarification']['field']=='opening' and state['view_request']=='대화'
    state=send(state,'시작 재고 80kg, 종료 재고 90kg, 반품량 15kg, 다른 용도 사용량 45kg, 장부 집계 노점 수 25곳.')
    assert work(state)['ledger']=={'purchased':500,'used':430,'average':17.2}
    assert '500 + 80 − 90 − 15 − 45 = 430 kg' in {row.expression for row in record(state['result'])[1]}
    later=send(state,'장부 연료 숯입니다.')
    assert 'purchases' not in later['fields'] and not later.get('result')


def test_different_emission_locations_have_separate_totals_and_a_species_change_clears_factors():
    case=run(EMISSIONS,'노점 25곳, 개장일 30일, 노점당 하루 공급 전력량 4kWh, 충전 효율 80%.',EMISSIONS_INPUTS)
    actual=work(case)['present']
    assert [actual[key] for key in ('avoided','remaining','wired_grid','battery_grid')]==pytest.approx([1.1475,0,.3,.375])
    after=send(case,'PM10')
    assert all(key not in after['fields'] for key in ('lpg_factor','charcoal_factor','grid_factor'))
    assert work(after)['present']['avoided'] is None
    assert after['clarification']['field']=='lpg_factor'


def test_provider_acceptance_is_grounded_and_a_failed_update_retains_closed_record(monkeypatch):
    valid=True

    def request(prompt,payload,schema,**kwargs):
        candidates=payload['source_inputs']
        assert all(item['quote'] in payload['question'] for item in candidates)
        return {'input_ids':[item['id'] for item in candidates] if valid else []}

    monkeypatch.setattr(provider,'request_json',request)
    config=provider.Connection('https://api.groq.com/openai/v1','demo-model','example-key')
    state=run(COST,SEPARATE,'30일입니다.',COST_INPUTS,use_llm=True,config=config)
    assert applied_ai_inputs(state)==6
    valid=False
    after=send(state,'개장일 45일.',use_llm=True,config=config)
    assert after['extraction']['interpreter']=='llm_rejected'
    assert after['fields']['days']==30 and after['result']['seal']==state['result']['seal']
