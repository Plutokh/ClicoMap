import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.shore_cost_boundary_question import SAME
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports


QUESTION = '평택항에서 육상전력 단가가 오르면 어느 시점부터 선사 운영비가 더 비싸져요?'
INPUTS = '청구 전력량 1,000kWh, 대체 연료량 300L, 연료 단가 1,500원/L, 가격 기준 2026년입니다.'


def ask(question,state=None,**options):
    return respond(state,question,options.pop('resources',{'regions':[]}),today='2026-11-21',**options)


def work(state):
    validate_result(state['result'])
    return state['result']['document']['work']


def ready():
    return ask(SAME,ask(INPUTS,ask(QUESTION)))


def test_annual_port_tender_is_a_separate_published_budget_and_respects_year():
    first = ask('광양항 육상전원 운영·관리 용역 공고 사업비가 궁금해요.')
    assert first['result'] is None and first['clarification']['choices']==['2025년','2026년']
    earlier = ask('2025년',first)
    assert work(earlier)=={'monthly':8_607_500}
    current = ask('2026년에는?',earlier)
    assert work(current)=={'monthly':8_965_000}
    result = current['result']
    assert result['metrics'][0]['value']==107_580_000
    assert build(result)[1][0].expression=='107,580,000 ÷ 12 = 8,965,000 원/월'
    assert 'g2b.go.kr' in exports(result)['html']
    assert '확정 계약' in result['limitations'][0]
    assert ask('인천항은?',current)['result'] is None
    unavailable = ask('2027년으로 바꿔줘',current)
    assert unavailable['result'] is None and '확인되지 않습니다' in unavailable['clarification']['prompt']
    vessel = ask(QUESTION,current)
    assert vessel['fields']=={'port':'평택항'} and not work(vessel)
    unrelated = ask('2025년 서울 강남구 차량 통행제한을 분석할까요?',current)
    assert not unrelated['fields'].get('review_tender')


def test_novice_threshold_and_current_price_without_defaults():
    first = ask(QUESTION)
    assert first['route']=='shore_cost_boundary' and first['fields']=={'port':'평택항'}
    assert not work(first) and first['pending_recheck']['keys']==['energy']
    assert build(first['result'])[2][0].label=='추가 입력'
    prospective = ask(INPUTS,first)
    assert prospective['pending_recheck']['keys']==['same_service'] and not work(prospective)
    done = ask('네',prospective)
    assert work(done)['threshold']==450
    record = build(done['result'])
    assert '450,000 ÷ 1,000 = 450 원/kWh' == record[1][-1].expression
    assert record[2][0].expression=='450 원/kWh'
    assert 'epa.gov' in exports(done['result'])['html']
    assert work(ask('그럼 420원/kWh면?',done))['difference']==-30_000
    assert work(ask('육상전력 단가 450원/kWh로 바꿔줘.',done))['difference']==0
    assert work(ask('육상전력 단가는 460원/kWh입니다.',done))['difference']==10_000


def test_usage_rate_question_does_not_turn_into_a_power_tariff_threshold():
    from shore_conversation_support import resources

    state = ask('부산 강서구에서 육상전력 사용률이 낮으면 배출을 줄이기는 하는데 얼마부터 사업성이 생겨요?',resources=resources())
    assert state.get('route')!='shore_cost_boundary'


def test_rate_and_energy_only_edits_keep_the_other_verified_costs():
    initial = ask('그럼 420원/kWh면?',ready())
    price = ask('단가가 460원/kWh이면?',initial)
    assert price['fields'] == {**initial['fields'],'tariff':460}
    assert work(price)['difference']==10_000
    fuel = ask('청구 전력량은 그대로, 연료값만 1,600원/L면?',initial)
    assert fuel['fields'] == {**initial['fields'],'fuel_rate':1600}
    assert work(fuel)['threshold']==480
    energy = ask('청구 전력량만 900kWh로 바꿔줘. 같은 선박·기간·공급 전력이야.',initial)
    assert energy['pending_recheck']['keys']==['fuel_litres']
    assert energy['fields']['fuel_rate']==1500 and energy['fields']['energy']==900 and not work(energy)
    revised = ask('270L입니다.',energy)
    assert work(revised)['difference']==-27_000
    assert '900 × 420 − 405,000 = -27,000 원' == build(revised['result'])[1][-1].expression


def test_fee_scope_and_operating_fee_difference():
    initial = ask('그럼 420원/kWh면?',ready())
    scope = ask('기본료와 접속료도 포함해줘.',initial)
    assert not work(scope) and scope['pending_recheck']['keys']==['shore_other']
    supplied = ask('육상 추가 운영비 5만원, 선내 추가 운영비 1만원입니다.',scope)
    assert work(supplied)==dict(fuel=450000,ship=460000,shore_other=50000,threshold=410,shore=470000,difference=10000)
    assert build(supplied['result'])[1][-1].expression=='1,000 × 420 + 50,000 − 460,000 = 10,000 원'
    assert work(ask('추가 운영비는 포함하지 말아줘.',supplied))['threshold']==450
    negative = ask('육상 추가 운영비 50만원, 선내 추가 운영비 0원이에요.',scope)
    assert work(negative)['threshold']==-50
    assert '0원이어도' in negative['result']['summary']


def test_changed_year_energy_and_port_invalidate_only_unmatched_inputs():
    initial = ask('그럼 420원/kWh면?',ready())
    changed = ask('가격 기준 2027년으로 바꿔줘.',initial)
    assert changed['fields']['fuel_litres']==300 and 'tariff' not in changed['fields']
    assert changed['pending_recheck']['keys']==['fuel_rate'] and not work(changed)
    assert work(ask('1600원/L입니다.',changed))['threshold']==480
    new_energy = ask('청구 전력량 1,200kWh로 변경해줘.',initial)
    assert new_energy['fields']['tariff']==420 and 'same_service' not in new_energy['fields'] and not work(new_energy)
    assert new_energy['pending_recheck']['keys']==['fuel_litres']
    monthly = ask('네',ask('월간 청구 전력량 1,000kWh, 월간 대체 연료비 45만원, 가격 기준 2026년입니다.',ask(QUESTION)))
    assert work(monthly)['threshold']==450
    same_number = ask('연간 청구 전력량도 1,000kWh로 바꿔줘.',monthly)
    assert same_number['pending_recheck']['keys']==['fuel_cost'] and not work(same_number)
    new_port = ask('그럼 인천항에서는?',initial)
    assert new_port['fields']=={'port':'인천항'}
    assert new_port['pending_recheck']['keys']==['energy']


def test_mixed_period_or_year_does_not_apply_new_values():
    from copy import deepcopy

    first = ask(QUESTION)
    rates = ask('월간 청구 전력량 1,000kWh, 연간 대체 연료비 45만원입니다.',first)
    assert '같은 기간의 합계' in rates['clarification']['prompt']
    assert rates['fields']==first['fields']
    context = ask('월간 청구 전력량 1,000kWh입니다.',first)
    conflict = ask('연간 대체 연료비 45만원입니다.',context)
    assert conflict['fields']==context['fields'] and conflict['result']==context['result']
    years = ask('선내 연료비 2025년, 전력 요금 2026년을 쓸게요.',first)
    assert '같은 가격 기준연도' in years['clarification']['prompt']
    refused = ask('같은 선박·기간·공급 전력 기준이 아닙니다.',ready())
    assert refused['fields']['same_service'] is False and not work(refused)
    forged = deepcopy(ready()['result'])
    forged['document']['work']['threshold']=300
    with pytest.raises(ValueError):
        validate_result(forged)


def test_reuse_of_the_same_site_previous_fuel_cost_and_explicit_provenance():
    from shore_conversation_support import QUESTION as CURVE, resources
    from clicomap.assistant.shore_intake import CONFIRM

    r = resources()
    scenario = ask('평택항에서 '+CURVE,resources=r)
    confirmed = ask(CONFIRM,scenario,resources=r)
    source = confirmed['result']
    assert source['kind']=='shore'
    result = ask('앞서 계산한 같은 조건에서 육상전력 손익분기 단가는?',confirmed,resources=r)
    value = source['document']['results']['fuel_cost_krw']
    assert work(result)['threshold']==pytest.approx(value/1000)
    assert result['fields']['prior']['revision']==confirmed['revision']
    assert any('이전 대용 계산' in row.expression for row in build(result['result'])[0])
    other = ask('앞서 계산한 것 기준으로 인천항의 육상전력 손익분기 단가는?',confirmed,resources=r)
    assert other['fields']=={'port':'인천항'} and not work(other)
