from copy import deepcopy

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'52130','name':'전북특별자치도 군산시'},{'code':'26440','name':'부산광역시 강서구'}]
INTRO = '전북 군산시입니다. 야드트랙터 22대와 컨테이너 지게차 16대가 야간 교대로 운행합니다. '
OPEN = INTRO+'지게차 전동화와 트랙터 공회전 단속을 같은 예산에서 비교해주세요.'
PRICES = '전동화 첫해 공공지출 8천만원, 단속 첫해 공공지출 2천만원.'
FORK = 'NOx 기준, 대상 지게차 연간 연료 12,000L/년, 지게차 NOx 연료 배출계수 10g/L.'
IDLE = ('단속 대상 트랙터 연간 합산 공회전 1,000시간/년. 공회전 시간 감축률 50%. '
        '트랙터 공회전 NOx 배출계수 100g/시간.')
WORK = '야간 하역 물량이 30% 줄면 전동화 효과와 전기료를 어떻게 다시 봐야 하나요?'
POWER = ('대상 지게차 연료·충전량이 하역량에 비례한다고 가정. 롱비치 8K 전기 지게차 참고값 적용. '
         '대상 지게차 연간 합산 작업일 1,200대·일/년. 충전기 입력 대비 배터리 유효효율 90%, 전력량 요금 단가 180원/kWh.')
GRANT = '부산항 2026년 공고에서 국산 전기 야드트랙터 2대를 지원받고 장비 도입비가 대당 4억원이면 보조금 얼마예요?'


def ask(text,state=None,**options):
    return respond(state,text,{'regions':REGIONS},today=options.pop('today','2026-11-22'),**options)


def result(state):
    return validate_result(state['result'])


def work(state):
    return result(state)['document']['work']


def priced():
    return ask(PRICES,ask('1억원입니다.',ask(OPEN)))


def full():
    return ask(IDLE,ask(FORK,priced()))


def test_annual_fleet_activity_is_not_multiplied_by_inventory_count():
    opened = ask(OPEN)
    assert opened['fields']['fork_count']==16 and opened['fields']['yard_count']==22
    assert opened['pending_recheck']['keys']==['budget']
    operator = ask('운전시간은 업체별로 따로 있어요.',opened)
    assert operator['fields']['per_operator'] and '업체별 장비 ID' in result(operator)['summary']
    state = full()
    assert [work(state)[key] for key in ('direct','idle')]==[120,50]
    assert work(state)['plans'][-1]['balance']==0 and work(state)['best']==[['fork','idle']]
    assert method_for(result(state))=='cargo_equipment'
    inputs,equations,outputs = build(result(state))
    assert any('12,000 L/년' in row.expression for row in inputs)
    assert any('1,000 × 50% × 100 ÷ 1,000 = 50 kg/년' in row.expression for row in equations)
    assert '120 kg/년' in [row.expression for row in outputs]
    reduced = ask('첫해 공공예산 9천만원으로 바꿔줘.',state)
    assert work(reduced)['best']==[['fork']]
    assert work(reduced)['plans'][-1]['balance']==-10_000_000


def test_workload_assumption_and_replacing_battery_proxy_with_meter_input():
    pending = ask(WORK,full())
    assert pending['pending_recheck']['keys']==['scale_with_cargo']
    assert work(pending)['energy'] is None and work(pending)['direct'] is None
    estimated = ask(POWER,pending)
    model = work(estimated)
    assert [model[key] for key in ('energy','bill','direct','idle')]==pytest.approx([7000,1260000,84,50])
    assert 'escholarship.org' in exports(result(estimated))['html']
    assert any('(7.5 × 1,200 ÷ 90%) × (100% − 30%)' in row.expression for row in build(result(estimated))[1])
    measured = ask('대상 지게차 연간 충전기 계량 12,000kWh/년.',estimated)
    assert work(measured)['energy']==pytest.approx(8400)
    assert 'escholarship.org' not in exports(result(measured))['html']


def test_post_workload_meter_input_is_not_scaled_twice_and_tariff_edits_keep_it():
    pending = ask(WORK,full())
    measured = ask('하역량 감소 후 대상 지게차 충전기 계량은 연 8.4MWh예요.',pending)
    assert measured['fields']['charger_after']==8400 and 'charger_kwh' not in measured['fields']
    assert work(measured)['energy']==8400 and work(measured)['direct'] is None
    assert measured['pending_recheck']['keys']==['fuel_cut']
    partial = ask('10%입니다.',measured)
    assert partial['pending_recheck']['keys']==['tariff']
    cost = ask('전기료를 200원/kWh로 바꿔줘.',partial)
    assert (work(cost)['energy'],work(cost)['direct'],work(cost)['bill'])==(8400,108,1_680_000)
    assert '사용자 제공 8,400 kWh/년' in [row.expression for row in build(result(cost))[1]]
    assert any(row.expression=='8,400 kWh/년 · 사용자 제공' for row in build(result(cost))[0])


def test_independent_workload_responses_and_net_supply_are_shown_with_their_own_operands():
    earlier = ask(POWER,ask(WORK,full()))
    cases = ask('야간 하역량은 30% 줄지만 지게차 연료는 10%, 충전량은 15%만 줄어요.',earlier)
    assert (work(cases)['energy'],work(cases)['direct'],work(cases)['idle'])==(8500,108,50)
    net = ask('발전 배출까지 포함한 순NOx, 소비단 전력 NOx 배출계수 1.5kg/MWh로 봐줘.',cases)
    assert work(net)['net']==95.25
    _, equations, outputs = build(result(net))
    assert any('(100% − 15%)' in step.expression for step in equations)
    assert '108 − 8,500 × 1.5 ÷ 1,000 = 95.25 kg/년' in [step.expression for step in equations]
    assert '95.25 kg/년' in [row.expression for row in outputs]
    edited = ask('야간 하역량 감소율 40%로 바꿔줘.',net)
    assert 'fuel_cut' not in edited['fields'] and 'charge_cut' not in edited['fields']
    assert work(edited)['energy']==6000 and work(edited)['net']==63
    assert '이전 하역량 조건' in edited['messages'][-1]['content']


def test_a_fuel_reduction_uses_a_fuel_factor_and_does_not_reuse_an_intensity_inventory():
    higher_detail = ask('하역량 톤당 배출을 보고 싶어요. 해당 하역량 100,000톤/년. 같은 물동량의 부두 기준 직접배출 300kg/년.',full())
    workload = ask(WORK,higher_detail)
    assert workload['fields']['mode']=='workload' and work(workload)['after'] is None
    shaft = ask('NOx 기준. 대상 지게차 연간 합산 가동 1,200시간/년, 기존 지게차 대당 정격출력 100kW, 기존 지게차 평균 부하율 50%, 지게차 NOx 축일 배출계수 2g/kWh축.',ask(WORK,ask(OPEN)))
    adjusted = ask('지게차 연료는 10%, 충전량은 15%만 줄어요. 대상 지게차 연간 충전기 계량 10MWh/년. 전기료 200원/kWh.',shaft)
    assert work(adjusted)['energy']==8500 and work(adjusted)['direct'] is None
    assert adjusted['pending_recheck']['keys']==['fork_fuel','fork_fuel_factor']


def test_live_intake_prefers_equipment_labels_for_complete_multi_clause_inputs(monkeypatch):
    from clicomap.assistant import provider

    def confirm(instructions,payload,schema,**kwargs):
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    options = dict(use_llm=True,config=object())
    fork = ask(FORK,priced(),**options)
    assert fork['extraction']['applied_fields']=={'fork_fuel':12000,'fork_fuel_factor':10,'species':'NOx'}
    both = ask(IDLE,fork,**options)
    assert both['extraction']['applied_fields']=={'idle_hours':1000,'idle_cut':50,'idle_factor':100,'species':'NOx'}
    assert work(both)['best']==[['fork','idle']]


def test_public_load_factor_and_switching_pollutants_needs_new_factors():
    pending = priced()
    structured = to_question(checklist(pending,REGIONS),{'load_proxy':'epa','species':'NOx','fork_kw':100,'fork_hours':2000,'fork_shaft_factor':3})
    state = ask(structured,pending)
    assert work(state)['load']==.59 and work(state)['direct']==354
    corrected = ask('기존 지게차 평균 부하율 40%.',state)
    assert work(corrected)['direct']==240
    switched = ask('NOx 말고 PM2.5 기준으로 봐줘.',ask(IDLE,corrected))
    assert work(switched)['direct'] is None and work(switched)['idle'] is None
    assert switched['fields']['fork_hours']==2000 and 'fork_shaft_factor' in switched['pending_recheck']['keys']


def test_inventory_and_terminal_intensity_maintain_boundaries():
    query = INTRO+'연료 구매량과 장비별 사용시간으로 실제 연료 감축을 검증할 수 있나요?'
    book = ask(query)
    unverified = ask('기초 연료 재고 100L. 기간 내 연료 구매량 1,000L. 기말 연료 재고 230L. 같은 범위 장비 일지 사용량 860L.',book)
    assert work(unverified)['used'] is None
    verified = ask('같은 기간·장비의 연료 원장이며 반출입이나 타 장비 주유 없음.',unverified)
    assert work(verified)=={'used':870,'gap':10}
    intensity = ask('하역량 톤당 배출을 보고 싶어요. 해당 하역량 100,000톤/년. 같은 물동량의 부두 기준 직접배출 300kg/년.',full())
    assert [work(intensity)[key] for key in ('total','intensity','after')]==[170,1.7,130]
    assert result(intensity)['tables']['부두 전체 배출과 하역량당 배출'][-1]['직접 배출(g/톤)']==1.3
    wrong = ask('같은 물동량의 부두 기준 직접배출 20kg/년.',intensity)
    assert wrong['result']==intensity['result'] and '부두 기준 배출보다 큽니다' in wrong['clarification']['prompt']


def test_busan_cap_keeps_different_ports_and_notice_dates_separate():
    ambiguous = ask('부산항 2026년 공고로 국산 전기 야드트랙터 2대, 장비 도입비 4억원이면 보조금은 얼마죠?')
    assert work(ambiguous)['public'] is None and ambiguous['pending_recheck']['keys']==['grant_unit']
    state = ask(GRANT)
    assert work(state)=={'unit_public':150000000,'public':300000000,'private':500000000,'private_with_charger':None}
    charged = ask('민간 충전설비 설치 비용 7천만원.',state)
    assert work(charged)['private_with_charger']==570000000
    assert '제2026-216호' in exports(result(charged))['html']
    assert '2 × min(400,000,000 × 50%, 150,000,000) = 300,000,000 원' in [row.expression for row in build(result(charged))[1]]
    elsewhere = ask('군산항입니다.',charged)
    assert work(elsewhere)['public'] is None and 'grant_unit' not in elsewhere['fields']
    by_city = ask('지역은 군산시입니다.',charged)
    assert work(by_city)['public'] is None
    previous = ask(GRANT,today='2026-10-31')
    assert '제2026-163호' in exports(result(previous))['html']
    assert '제2026-216호' not in exports(result(previous))['html']
    assert work(ask(GRANT,today='2026-06-20'))['public'] is None
    damaged = deepcopy(result(state))
    damaged['metrics'][0]['value']=0
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(damaged)
