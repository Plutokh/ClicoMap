"""Multi-vessel shore power through natural language, typed inputs and calculation records."""

from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'26440','name':'부산광역시 강서구'}]
INTRO = '부산 강서구입니다. 같은 부두에서 컨테이너선과 관공선이 다른 시간대에 정박합니다. '
RANK = INTRO+'육상전력을 어디에 먼저 연결하면 정박 중 NOx를 많이 줄일까요?'
MODELED = ('컨테이너선 연간 계획 접안 100회/년, 계획 대비 참여율 100%, 회당 접안시간 8시간, '
           '접안 후 대기 1시간, 접속 준비 0.5시간, 접속 해제 0.5시간, 대체 전기부하 500kW, 선내 전기생산 NOx 계수 10g/kWh. '
           '관공선 연간 계획 접안 80회, 참여율 100%, 회당 실제 접속시간 4시간, '
           '대체 전기부하 400kW, 선내 전기생산 NOx 계수 12g/kWh.')
CHANGE = '컨테이너선 참여가 계획의 40%에 그치면 관공선 쪽이 더 유리해지나요?'
TARIFF = '주간 전력 단가 190원/kWh, 야간 전력 단가 100원/kWh. 컨테이너선 회당 야간 접속시간 2시간, 관공선 회당 야간 접속시간 4시간.'


def ask(text, state=None, **options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)


def result(state):
    return validate_result(state['result'])


def metrics(state):
    return [row['value'] for row in result(state)['metrics']]


def test_participation_flips_rank_and_proof_reuses_existing_conditions():
    first = ask(RANK)
    assert first['route']=='shore_priority' and first['fields']['separate_windows']
    assert not result(first)['metrics']
    assert first['pending_recheck']['keys']==['container__plan','container__share','container__kw','container__hours']
    before = ask(MODELED,first)
    assert metrics(before)==[3000,1536]
    changed = ask(CHANGE,before)
    assert metrics(changed)==[1200,1536]
    assert changed['fields']['container__share']==40 and changed['fields']['agency__share']==100
    doc = result(changed)['document']
    assert doc['work']['leaders']==['agency']
    assert doc['work']['break_even']['container']['share']==pytest.approx(51.2)
    assert '둘 다 이용' in result(changed)['summary']
    assert '호환' in result(changed)['summary']
    assert method_for(result(changed))=='shore_priority'
    inputs, equations, outputs = build(result(changed))
    assert '100회 × 40% · 6h × 500kW · 10 g/kWh' in [row.expression for row in inputs]
    assert '(100 × 40% × 6 × 500) × 10 ÷ 1,000 = 1,200 kg/년' in [row.expression for row in equations]
    assert '1,536 kg/년' in [row.expression for row in outputs]
    assert 'busanpa.com' in exports(result(changed))['html']


def test_timing_never_subtracts_an_actual_connection_twice():
    start = ask(INTRO+'정박 시간에 대기 시간과 실제 전력 연결 시간을 함께 넣어도 되나요?')
    assert '다시 빼지 않습니다' in result(start)['summary']
    before = ask(MODELED,start)
    assert metrics(before)==[6,4]
    actual = ask('컨테이너선 회당 실제 접속시간 5시간.',before)
    assert metrics(actual)==[5,4]
    assert '5 h/회 · 실제 공급 기록으로 입력' in [row.expression for row in build(result(actual))[1]]
    held = ask('컨테이너선 회당 실제 접속시간 7시간.',actual)
    assert held['fields']==actual['fields'] and held['result']==actual['result']
    assert '접안시간을 넘습니다' in held['clarification']['prompt']
    unresolved = ask('컨테이너선 선내 전기생산 NOx 계수 3g/kWh 축으로 바꿔줘.',actual)
    assert unresolved['fields']==actual['fields']


def test_price_and_two_cost_books_do_not_change_local_emissions():
    changed = ask(CHANGE,ask(MODELED,ask(RANK)))
    missing = ask('한밤에는 외부 전력 단가가 낮아요.',changed)
    assert missing['pending_recheck']['keys']==['day_price','night_price']
    priced = ask(TARIFF,missing)
    assert metrics(priced)==[19_200_000,12_800_000]
    assert result(priced)['document']['work']['rows']['agency']['local']==1536
    cash = ask('선사의 연료 절감과 항만공사의 설비 지출을 두 줄로 구분해주세요.',priced)
    assert cash['pending_recheck']['keys']==['port_capex','port_opex','container__fuel_price','agency__fuel_price']
    cash_values = ('컨테이너선 회피 연료비 단가 300원/kWh, 관공선 회피 연료비 단가 220원/kWh. '
                   '항만공사 설비비 1억원, 항만공사 연간 운영비 4,000,000원/년.')
    complete = ask(cash_values,cash)
    assert metrics(complete)==[16_800_000,15_360_000,100_000_000]
    assert '항만공사 지출은 100,000,000원(초기) · 4,000,000원/년' in result(complete)['summary']
    assert '80,000 × 190 + 40,000 × 100' in exports(result(complete))['html']
    net = ask('이번에는 순NOx 감축을 비교해줘.',complete)
    assert not result(net)['metrics'] and net['pending_recheck']['keys']==['grid']
    net = ask('공통 소비단 전력 NOx 계수 2g/kWh입니다.',net)
    assert metrics(net)==[960,1280]
    ranked = ask('다시 우선순위를 알려줘.',net)
    assert metrics(ranked)==[960,1280] and ranked['fields']['ranking']=='net'


def test_measured_annual_kwh_needs_a_measured_night_split_and_explicit_scenario_switch():
    before = ask(MODELED,ask(RANK))
    actual = ask('컨테이너선 실제 연간 육상전력 사용량 90,000kWh/년.',before)
    assert metrics(actual)==[900,1536]
    assert '사용자 제공 실적' in build(result(actual))[0][0].expression
    held = ask('컨테이너선 참여율 40%.',actual)
    assert held['result']==actual['result'] and '연간 실적 제외' in held['clarification']['prompt']
    price = ask(TARIFF,actual)
    assert price['pending_recheck']['keys']==['container__night_actual']
    night = ask('실제 연간 야간 사용량 30,000kWh/년.',price)
    assert metrics(night)==[14_400_000,12_800_000]
    switched = ask('컨테이너선 연간 실적 제외. 참여율 40%. 직접 NOx 우선순위를 알려줘.',night)
    assert metrics(switched)==[1200,1536]
    assert 'container__actual' not in switched['fields'] and 'container__night_actual' not in switched['fields']


def test_structured_retry_and_provider_failure_do_not_assign_one_values_to_two_ships(monkeypatch):
    opening = ask(RANK)
    edit = to_question(checklist(opening,REGIONS),{'container__plan':100,'container__share':40,'container__kw':500,
                                                  'container__hours':6})
    partial = ask(edit,opening)
    assert partial['fields']['container__plan']==100 and 'agency__plan' not in partial['fields']
    assert partial['pending_recheck']['keys']==['container__factor']
    baseline = ask(MODELED,opening)
    ambiguous = ask('참여율 40%로 바꿔줘.',baseline)
    assert ambiguous['result']==baseline['result'] and ambiguous['fields']==baseline['fields']
    def refuse(*args,**kwargs):
        raise provider.ProviderError('output_incomplete')
    monkeypatch.setattr(provider,'request_json',refuse)
    rejected = ask(CHANGE,baseline,use_llm=True,config=object())
    assert rejected['extraction']['interpreter']=='llm_rejected'
    assert rejected['result']==baseline['result'] and rejected['fields']==baseline['fields']
    tampered = deepcopy(result(baseline))
    tampered['metrics'][0]['value'] = 0
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(tampered)


def test_natural_question_and_participation_paraphrase_show_the_rank_boundary():
    opening = ask('부산 강서구에서 컨테이너선과 관공선 중 어느 배에 육상전력을 먼저 공급하면 NOx가 더 줄어들까?')
    assert opening['route']=='shore_priority'
    before = ask(MODELED,opening)
    unrelated = ask('컨테이너선은 계획한 접안의 40%가 오후에 들어와요.',before)
    assert unrelated['fields']==before['fields']
    after = ask('컨테이너선은 계획한 접안의 40%만 연결할 수 있어요. 관공선은 그대로 두면 어느 쪽이 먼저인가요?',before)
    assert metrics(after)==[1200,1536] and result(after)['document']['work']['leaders']==['agency']
    inputs,steps,outputs = build(result(after))
    assert '3,000 kg/년' in [row.expression for row in inputs]
    assert '1,536 ÷ 3,000 × 100 = 51.2%' in [row.expression for row in steps]
    assert '51.2%' in [row.expression for row in outputs]


def test_unscoped_share_preserves_the_number_through_vessel_and_basis_answers(monkeypatch):
    before = ask(MODELED,ask(RANK))
    scope = ask('참여율 40%로 바꿔줘.',before)
    assert metrics(scope)==metrics(before) and scope['fields']==before['fields']
    assert scope['clarification']['choices']==['컨테이너선','관공선']

    def select_all(instructions,payload,schema,**options):
        assert payload['source_inputs'][0]['previous_user_quote']=='참여율 40%로 바꿔줘.'
        assert payload['source_inputs'][0]['quote']=='컨테이너선에요.'
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',select_all)
    confirmed = ask('컨테이너선에요.',scope,use_llm=True,config=object())
    assert metrics(confirmed)==[1200,1536]
    assert confirmed['extraction']['applied_fields']=={'container__share':40}

    denominator = ask('컨테이너선은 그대로 두고 공공 선박 쪽은 접속률 70%로 바꿔줘.',confirmed)
    assert '계획한 접안 횟수' in denominator['clarification']['prompt']
    assert denominator['fields']==confirmed['fields']
    final = ask('접안 횟수 기준입니다',denominator)
    assert metrics(final)==[1200,1075.2]
    assert final['fields']['container__share']==40 and final['fields']['agency__share']==70


def test_time_of_use_price_corrections_preserve_activity_and_switch_to_flat_rate():
    before = ask(CHANGE,ask(MODELED,ask(RANK)))
    priced = ask(TARIFF,before)
    edited = ask('밤에는 120원/kWh로 올려줘.',priced)
    assert metrics(edited)==[20_000_000,15_360_000] and edited['fields']['day_price']==190
    corrected = ask('야간 요금을 120원/kWh 말고 80원/kWh로 바꿔줘.',edited)
    assert metrics(corrected)==[18_400_000,10_240_000]
    split = ask('낮 요금 220원/kWh, 심야는 90원/kWh로 바꿔줘.',corrected)
    assert metrics(split)==[21_200_000,11_520_000]
    flat = ask('요금은 밤낮 구분 없이 150원/kWh야.',split)
    assert not {'day_price','night_price'}&flat['fields'].keys()
    final = ask('150원/kWh 아니고 160원/kWh로 정정.',flat)
    assert metrics(final)==[19_200_000,20_480_000]
    assert result(final)['document']['work']['rows']['agency']['local']==1536
    assert '120,000 × 160 = 19,200,000 원/년' in [row.expression for row in build(result(final))[1]]


def test_replacing_a_vessel_keeps_other_vessel_inputs_and_rechecks_time_overlap():
    before = ask(MODELED,ask(RANK))
    replaced = ask('관공선 대신 여객선과 비교해줘.',before)
    assert replaced['fields']['ships']==['container','ferry']
    assert all(replaced['fields'][key]==value for key,value in before['fields'].items() if key.startswith('container__'))
    assert not any(key.startswith('agency__') for key in replaced['fields'])
    assert 'separate_windows' not in replaced['fields'] and '여객선' in replaced['clarification']['prompt']
    assert not result(replaced)['document']['work']['leaders']
