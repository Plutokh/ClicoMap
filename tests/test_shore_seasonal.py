import json

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'28110','name':'인천광역시 중구'}, {'code':'26140','name':'부산광역시 서구'}]
INTRO = '인천 중구입니다. 국제여객선이 겨울과 여름에 서로 다른 정박 일정을 가집니다. '
WINTER = INTRO+'겨울만 육상전력을 지원하는 경우와 연중 지원을 비교해주세요.'
COUNT_BASIS = '선박 수보다 이용 횟수가 더 정확합니다.'
ACTIVITY = ('겨울 이용 횟수 30회, 회당 실제 접속시간 8시간, 접속 중 평균 전기부하 500kW입니다. '
            '겨울 외 기간 이용 횟수 70회, 회당 실제 접속시간 6시간, 접속 중 평균 전기부하 400kW입니다.')
NOX = '선내 전기 생산 NOx 계수 8g/kWh, 소비단 전력 NOx 계수 1.5kg/MWh입니다.'
THRESHOLD = INTRO+'전기요금이 160원에서 220원/kWh가 되면 절감이 뒤집히는 접속시간을 구해주세요.'
PRICES = '선내 발전 회피단가 200원/kWh, 연간 추가 고정비 1천만원, 접속 중 평균 전기부하 500kW입니다.'
RECONCILE = INTRO+'월별 선박 접안 원장과 전력 청구서를 어떻게 맞추나요?'
BILL = '접속 원장 전력량 합계 300MWh, 전력량 청구서 합계 290MWh입니다.'
EQUIPMENT = INTRO+'동일 선박을 여러 번 이용해도 장비 투자비는 한 번만 반영해서 보여주세요.'
INVESTMENT = '중복을 뺀 신규 장비 수 2대, 장비당 초기 투자비 2억원, 연간 육상전력 이용 횟수 120회입니다.'


def ask(text,state=None,**kwargs):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**kwargs)


def test_seasonal_approach_uses_activity_and_retains_known_values_on_tariff_free_followup():
    state = ask(WINTER)
    assert state['fields']['intent']=='seasonal'
    assert state['pending_recheck']['keys']==['winter_kwh']
    assert '129항차' in state['result']['summary']
    state = ask(COUNT_BASIS,state)
    assert state['fields']['uses_calls'] and 'winter_calls' not in state['fields']
    result = ask(ACTIVITY,state)['result']
    assert result['document']['results']=={'겨울 육상전력량':120_000,
        '겨울 외 기간 육상전력량':168_000,'연중 지원 육상전력량':288_000}
    _,equations,outputs = build(result)
    assert equations[0].expression=='30 × 8 × 500 = 120,000 kWh'
    assert outputs[-1].expression=='288,000 kWh'
    assert method_for(result)=='shore_seasonal'
    assert '인천항만공사' in exports(result)['html']
    assert validate_result(json.loads(exports(result)['json']))==result


def test_direct_energy_overrides_reconstruction_and_nox_uses_same_grid_boundary():
    state = ask(ACTIVITY,ask(WINTER))
    state = ask(NOX,state)
    result = state['result']
    assert result['document']['results']['겨울 지원 순NOx 감축']==780
    assert result['document']['results']['연중 지원 순NOx 감축']==1872
    assert '(8 − 1.5)' in next(row.expression for row in build(result)[1] if '연중 지원 순NOx' in row.label)
    direct = ask('겨울 사용 전력량 100MWh로 바꿔줘.',state)
    assert direct['result']['document']['results']['연중 지원 육상전력량']==268_000
    repeated = ask('겨울 이용 횟수 30회예요.',direct)
    assert repeated['fields']==direct['fields']
    assert repeated['result']['document']['results']==direct['result']['document']['results']
    update = ask('겨울 이용 횟수 20회로 바꿔줘.',direct)
    assert 'winter_kwh' not in update['fields']
    assert update['result']['document']['results']['연중 지원 육상전력량']==248_000
    resupplied = ask('겨울 이용 횟수 20회, 겨울 사용 전력량 90MWh입니다.',direct)
    assert resupplied['fields']['winter_kwh']==90_000
    assert resupplied['result']['document']['results']['연중 지원 육상전력량']==258_000
    summer = ask('여름만 12회였어요.',ask(WINTER))
    assert '겨울 외 기간 전체' in summer['clarification']['prompt']
    assert 'rest_calls' not in summer['fields']
    changed_region = ask('부산 서구입니다.',state)
    assert changed_region['fields']=={'intent':'seasonal','region':'부산광역시 서구'}
    assert not changed_region['result']['metrics']


def test_total_connection_hours_are_not_multiplied_by_the_number_of_calls():
    state = ask(WINTER)
    state = ask('겨울 이용 횟수 30회, 총 접속시간 100시간, 접속 중 평균 전기부하 500kW입니다. 비겨울 20MWh입니다.',state)
    assert state['result']['document']['results']['연중 지원 육상전력량']==70_000
    assert build(state['result'])[1][0].expression=='100 × 500 = 50,000 kWh'
    assert 'winter_hours' not in state['fields']
    invalid = ask('겨울 접속시간 4시간입니다.',state)
    assert invalid['result']==state['result']
    assert '회당 평균인지' in invalid['clarification']['prompt']


def test_seasonal_charge_uses_confirmed_activity_and_changes_rates_without_overwriting_it():
    start = ask(ACTIVITY,ask(WINTER))
    prices = ask('겨울과 연중 전력량 요금도 비교해 주세요.',start)
    assert prices['pending_recheck']['keys']==['seasonal_rate']
    common = ask('160원/kWh입니다.',prices)
    assert common['result']['document']['results']['연중 지원 전력량 요금']==46_080_000
    split = ask('겨울 요금은 130원/kWh, 겨울 외 기간에는 180원/kWh로 봐줘.',common)
    costs = split['result']['document']['results']
    assert costs['겨울 지원 전력량 요금']==15_600_000
    assert costs['연중 지원 전력량 요금']==45_840_000
    assert costs['연중 지원 추가 전력량 요금']==30_240_000
    inputs,formulas,outputs = build(split['result'])
    assert inputs[1].expression=='70 × 6 × 400 → 168,000 kWh · 180 원/kWh'
    assert formulas[1].expression=='(120,000 × 130) + (168,000 × 180) = 45,840,000 원/년'
    assert outputs[2].expression=='30,240,000 원/년'
    assert {key:split['fields'][key] for key in start['fields']}==start['fields']
    assert validate_result(json.loads(exports(split['result'])['json']))==split['result']


def test_a_count_correction_preserves_an_explicit_aggregate_and_does_not_bind_summer_to_rest():
    first = ask('겨울 120MWh, 겨울 외 168MWh.',ask(WINTER))
    summer = ask('겨울 120MWh이고 여름은 사용 전력량 70MWh입니다.',first)
    assert summer['fields']['rest_kwh']==168_000
    assert '여름에만 해당하는 값' in summer['messages'][-1]['content']
    state = ask(ACTIVITY,ask(WINTER))
    state = ask('나머지 기간은 60회 이용으로 수정해줘.',state)
    assert state['fields']['rest_calls']==60 and state['fields']['winter_calls']==30
    stated = ask('겨울철 실제로 연결한 시간은 합쳐서 210시간이에요.',state)
    after = ask('겨울에는 20회 이용했어요.',stated)
    assert after['fields']['winter_calls']==20 and after['fields']['winter_total_hours']==210
    assert after['result']['document']['results']['연중 지원 육상전력량']==249_000
    assert '합산 접속시간을 유지' in after['messages'][-1]['content']
    assert '회당 실제' not in build(after['result'])[0][0].expression


def test_partial_seasonal_tariff_then_nox_focus_and_return_to_a_uniform_rate():
    first = ask(ACTIVITY,ask(WINTER))
    winter = ask('겨울 요금 130원/kWh',first)
    assert winter['pending_recheck']['keys']==['rest_rate']
    rows = checklist(winter,REGIONS)
    complete = ask(to_question(rows,{'rest_rate':180}),winter)
    assert complete['result']['document']['results']['연중 지원 전력량 요금']==45_840_000
    with_nox = ask(NOX,complete)
    focused = ask('NOx 비교 결과를 다시 보여줘.',with_nox)
    assert {item['label'] for item in focused['result']['metrics']}=={
        '연중 지원 육상전력량','겨울 지원 순NOx 감축','연중 지원 순NOx 감축'}
    assert focused['result']['document']['results']['연중 지원 전력량 요금']==45_840_000
    flat = ask('같은 전력 단가 160원/kWh로 계산해줘.',focused)
    assert not {'winter_rate','rest_rate'}&flat['fields'].keys()
    assert flat['result']['document']['results']['연중 지원 전력량 요금']==46_080_000


def test_followup_switches_purpose_and_does_not_reuse_inputs_from_another_year():
    state = ask('2026년 겨울 120MWh, 겨울 외 168MWh입니다.',ask(WINTER))
    assert state['fields']['evaluation_year']==2026 and state['result']['metrics']
    mixed = ask('2026년 겨울 70MWh와 2027년 겨울 외 200MWh를 합쳐줘.',state)
    assert mixed['result']==state['result'] and '같은 기준연도' in mixed['clarification']['prompt']
    update = ask('2027년으로 바꿔줘.',state)
    assert 'winter_kwh' not in update['fields'] and update['fields']['evaluation_year']==2027
    costs = ask('그럼 전기요금이 160원에서 220원/kWh가 되면 절감이 뒤집히는 접속시간은?',state)
    assert costs['fields']=={'region':'인천광역시 중구','intent':'threshold','price_before':160.,'price_after':220.}


def test_break_even_does_not_divide_by_a_nonpositive_saving():
    state = ask(THRESHOLD)
    assert state['fields']['price_before']==160 and state['fields']['price_after']==220
    result = ask(PRICES,state)['result']
    assert result['document']['results']=={'기준 요금 손익분기':500,'변경 요금 손익분기':'회수 불가'}
    assert build(result)[1][0].expression=='10,000,000 ÷ [500 × (200 − 160)] = 500 시간/년'
    state = ask(PRICES,state)
    state = ask('변경 전기 단가 190원/kWh입니다. 연간 접속 가능시간 1,000시간이에요.',state)
    assert state['result']['document']['results']['변경 요금 손익분기']==2_000
    assert '접속 가능시간 초과' in state['result']['summary']
    zero = ask('변경 전기요금 200원/kWh, 연간 추가 고정비 0원입니다.',state)
    assert zero['result']['document']['results']=={'기준 요금 손익분기':0,'변경 요금 손익분기':'모든 시간에서 동일'}


@pytest.mark.parametrize('keep',('나머지는 그대로','나머지는 그대로 유지해줘','모든 다른 조건은 그대로 유지해줘','그 외는 유지해주세요'))
def test_relative_tariff_edit_keeps_other_inputs(keep):
    state = ask(PRICES,ask(THRESHOLD))
    answer = ask(f'변경 전기 단가를 절반으로 줄이고 {keep}.',state)
    assert answer['fields']=={**state['fields'],'price_after':110}
    assert answer['result']['document']['results']['변경 요금 손익분기']==pytest.approx(10_000_000/(500*90))


def test_billing_discrepancy_requires_same_meter_and_boundaries():
    state = ask(BILL,ask(RECONCILE))
    assert state['pending_recheck']['keys']==['same_meter']
    assert not state['result']['metrics']
    fields = checklist(state,REGIONS)
    assert to_question(fields,{'same_meter':'confirmed'})=='같은 계량기와 검침기간입니다'
    confirmed = ask('같은 계량기와 검침기간입니다.',state)
    assert confirmed['result']['document']['results']=={'원장 − 청구 전력량':10_000}
    assert '300,000 − 290,000 = 10,000 kWh' in build(confirmed['result'])[1][0].expression
    assert ask('네, 둘 다 같아요.',state)['result']['metrics']==confirmed['result']['metrics']
    edit = ask('전력량 청구서 합계 310MWh입니다.',confirmed)
    assert not edit['result']['metrics']
    assert edit['pending_recheck']['keys']==['same_meter']
    update = ask('동일한 계량기와 같은 검침기간입니다.',edit)
    assert update['result']['document']['results']=={'원장 − 청구 전력량':-10_000}
    mismatch = ask('검침기간이 달라요.',update)
    assert not mismatch['result']['metrics']
    withdrawn = ask('같은 계량기와 검침기간이 아닙니다.',update)
    assert not withdrawn['result']['metrics'] and withdrawn['fields']['same_meter'] is False


def test_equipment_is_counted_once_even_if_use_increases():
    state = ask(INVESTMENT,ask(EQUIPMENT))
    assert state['result']['document']['results']=={'일회 초기 투자비':400_000_000}
    assert build(state['result'])[1][0].expression=='2 × 200,000,000 = 400,000,000 원'
    assert ask('연간 이용 횟수 300회로 변경.',state)['result']['metrics']==state['result']['metrics']
    assert '연간 육상전력 이용 횟수 300 회' in build(ask('연간 이용 횟수 300회로 변경.',state)['result'])[0][0].expression


def test_provider_confirmation_uses_candidate_quotes_and_keeps_calculation_if_rejected(monkeypatch):
    calls = []

    def request_json(_,payload,schema,**kwargs):
        candidates = payload['source_inputs']
        assert all(row['quote'] in payload['question'] for row in candidates)
        assert schema['properties']['input_ids']['maxItems']==len(candidates)
        calls.append(candidates)
        return {'input_ids':[row['id'] for row in candidates]}

    monkeypatch.setattr(provider,'request_json',request_json)
    state = ask(WINTER,use_llm=True,config=object())
    assert state['extraction']['interpreter']=='compatible_llm'
    state = ask(ACTIVITY,state,use_llm=True,config=object())
    assert len(calls[-1])==6 and state['result']['document']['results']['연중 지원 육상전력량']==288_000

    def reject(*args,**kwargs):
        raise provider.ProviderError('timeout')

    monkeypatch.setattr(provider,'request_json',reject)
    rejected = ask('겨울 이용 횟수 10회로 바꿔줘.',state,use_llm=True,config=object())
    assert rejected['result']==state['result']
    assert rejected['fields']==state['fields']
    assert rejected['extraction']['interpreter']=='llm_rejected'
