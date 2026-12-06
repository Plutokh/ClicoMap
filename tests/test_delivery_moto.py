"""Keep subsidy ceilings, contract costs and vehicle activity on independent inputs."""

import json

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.delivery_moto import CAPSS_CHOICES, CAP_CHOICE, EXTRA_INCLUDED, RENT_SPLIT, STABLE_ACTIVITY
from clicomap.reporting.calculation_record import build


REGIONS = [{'code':'27290','name':'대구광역시 달서구'}, {'code':'11560','name':'서울특별시 영등포구'},
           {'code':'26530','name':'부산광역시 사상구'}]
INTRO = '대구 달서구입니다. 배달 이륜차 대행업체가 전기이륜차 전환과 배터리 대여를 함께 요청합니다. '
COMPARE = INTRO+'대당 보조금만 지급하는 안과 배터리 구독까지 지원하는 안의 비용을 비교해주세요.'
HALF = '연간 구독료는 업체가 절반을 부담합니다.'
CAP = CAP_CHOICE.format('소형')
CONTRACT = '전환 대수 20대, 공통 평가 기간 2년, 연간 대당 배터리 구독료 80만원.'
EFFECT = INTRO+'참여 업체의 연간 주행거리가 예상보다 절반이면 감축량은 얼마나 달라져요?'
CAPSS = CAPSS_CHOICES['2018_2']
DISTANCE = '예상 연간 대체 주행거리 합계 400,000km, 대상 물질은 NOx.'
DISTANCE_EDIT = '실제 주행거리가 예상보다 25% 줄면 어떻게 돼요?'
ACTIVITY = INTRO+'업체 등록 대수와 하루 배달에 투입된 대수를 별도로 검증할 수 있나요?'
COUNT = '업체 등록 대수 32대, 하루 실제 배달 투입 18대.'
PAYER = INTRO+'지원금, 연료비, 배터리 교체비의 부담 주체를 나눠주세요.'
PAYER_INPUT = '기존 연료비는 라이더가 부담, 전환 후 충전비는 업체가 부담, 배터리 교체비는 배터리 공급사가 부담합니다.'
AMOUNTS = '공통 평가 기간 2년, 기존 차량 연간 연료비 합계 400만원, 전환 차량 연간 충전비 합계 150만원, 평가 기간 별도 배터리 교체비 합계 200만원.'
DIRECT = '부산 사상구에서 배달 오토바이 300대 전환 지원을 하면 PM2.5만 말고 질소산화물도 얼마나 줄어요?'


def ask(*texts, state=None, **options):
    for text in texts:
        state = respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)
        assert state['route']=='delivery_moto'
    return state


def work(state):
    return state['result']['document']['work']


def test_announced_plan_and_selected_ceiling_do_not_supply_contract_values():
    initial = ask(COMPARE,HALF)
    assert initial['fields']['private_pct']==50
    assert work(initial)['grant_a'] is None and work(initial)['operator_rent'] is None
    assert '415 + 279 = 694 대' in [row.expression for row in build(initial['result'])[1]]
    chosen = ask(CAP,CONTRACT,state=initial)
    assert (work(chosen)['purchase_a'],work(chosen)['purchase_b'])==(46_000_000,32_000_000)
    assert work(chosen)['operator_rent']==16_000_000 and work(chosen)['public_total_b'] is None
    assert chosen['pending_recheck']['keys']==['city_balance']
    complete = ask(RENT_SPLIT,state=chosen)
    assert [row['value'] for row in complete['result']['metrics']]==[46_000_000,48_000_000,16_000_000,2_000_000]
    changed = ask('업체 부담 75%.',state=complete)
    assert work(changed)['public_total_b']==40_000_000 and work(changed)['public_gap']==-6_000_000
    assert changed['fields']['rent']==800_000 and changed['fields']['count']==20
    assert validate_result(json.loads(exports(changed['result'])['json']))==changed['result']


def test_relative_question_uses_only_the_selected_factor_for_absolute_effect():
    initial = ask(EFFECT)
    assert [row['value'] for row in initial['result']['metrics']]==[-50]
    assert work(initial)['actual_effect'] is None and initial['fields']['distance_pct']==50
    chosen = ask(CAPSS,DISTANCE,state=initial)
    assert work(chosen)['factor']==.03 and work(chosen)['factor_reference']
    assert [row['value'] for row in chosen['result']['metrics']]==[12,6,-6,200_000]
    assert '200,000 × (0.03 − 0) ÷ 1,000 = 6 kg/년' in [row.expression for row in build(chosen['result'])[1]]
    edited = ask(DISTANCE_EDIT,state=chosen)
    assert edited['fields']['distance_pct']==75 and [row['value'] for row in edited['result']['metrics']]==[12,9,-3,300_000]
    unsafe = ask('대상 물질 NOx, 기존 이륜차 PM2.5 배출계수 0.005g/km.',state=edited)
    assert unsafe['result']==edited['result'] and '대상 배출 물질에 적용할 값을 하나로' in unsafe['clarification']['prompt']
    material = ask('대상 물질은 PM2.5.',state=chosen)
    assert work(material)['factor']==.00276 and work(material)['actual_effect']==pytest.approx(.552)
    refs = {spec.key:(value,status) for spec,value,status in checklist(material,REGIONS)}
    assert refs['factor']==(.00276,'휘발유 이륜차 CAPSS 대용값')
    explicit = ask('기존 이륜차 PM2.5 배출계수 0.005g/km.',state=material)
    assert work(explicit)['actual_effect']==1 and not work(explicit)['factor_reference']


def test_unspecified_cost_comparison_does_not_turn_into_emission_change():
    prior = ask(COMPARE,HALF,CONTRACT)
    state = ask('구독료가 예상보다 절반이면 어떤가요?',state=prior)
    assert 'distance_pct' not in state['fields']
    assert state['fields']['rent_pct']==50 and work(state)['operator_rent']==8_000_000
    assert state['result']['adapter_request']['fields']['view']=='compare'


def test_daily_verified_fleet_rate_does_not_expand_to_annual_distance():
    state = ask(ACTIVITY,COUNT)
    assert not work(state)['usage'] and state['pending_recheck']['keys']==['aligned']
    result = ask(STABLE_ACTIVITY,state=state)
    assert work(result)['usage']==56.25 and work(result)['actual_km'] is None
    assert '18 ÷ 32 × 100 = 56.25 %' in [row.expression for row in build(result['result'])[1]]
    mismatch = ask('하루 실제 배달 투입 35대.',state=result)
    assert mismatch['result']==result['result'] and '등록 대수를 넘습니다' in mismatch['clarification']['prompt']


def test_payers_are_contract_inputs_and_included_replacement_is_not_double_counted():
    state = ask(PAYER)
    assert state['pending_recheck']['keys']==['fuel_payer','replacement_payer']
    assert '계약 확인 필요' in str(state['result']['tables']['비용 부담 주체'])
    choices = checklist(state,REGIONS)
    assert to_question(choices,{'fuel_payer':'rider'})=='기존 연료비 라이더 부담'
    complete = ask(PAYER_INPUT,AMOUNTS,state=state)
    assert work(complete)['obligations']==[
        {'key':'fuel','amount':8_000_000,'payer':'라이더'}, {'key':'electricity','amount':3_000_000,'payer':'업체'},
        {'key':'replacement','amount':2_000_000,'payer':'배터리 공급사'},
    ]
    included = ask(EXTRA_INCLUDED,state=complete)
    assert work(included)['obligations'][-1]=={'key':'included','amount':0,'payer':'구독 계약에 포함'}
    contradictory = ask('평가 기간 별도 배터리 교체비 합계 200만원.',state=included)
    assert contradictory['result']==included['result'] and '구분해 주세요' in contradictory['clarification']['prompt']


def test_nonlocal_reference_and_provider_partial_output_keep_previous_snapshot(monkeypatch):
    from clicomap.assistant import provider

    outside = ask(COMPARE.replace('대구 달서구','서울 영등포구'))
    invalid = ask(CAP,state=outside)
    assert outside['fields']==invalid['fields'] and '대상 지역을 대구' in invalid['clarification']['prompt']
    sent = []

    def accept(_, payload, _schema, **_options):
        sent.append(payload)
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accept)
    verified = ask(COMPARE,HALF,use_llm=True,config=object())
    assert verified['interpreter']=='compatible_llm' and verified['extraction']['applied_fields']=={'private_pct':50}
    assert len(sent)==2
    monkeypatch.setattr(provider,'request_json',lambda *_args,**_kw: {'input_ids':[]})
    held = ask(CAP,state=verified,use_llm=True,config=object())
    assert held['fields']==verified['fields'] and held['result']==verified['result'] and held['extraction']['interpreter']=='llm_rejected'


def test_direct_emission_followup_keeps_region_count_and_both_pollutants():
    initial = ask(DIRECT)
    assert initial['fields']==dict(view='direct',place='부산광역시 사상구',count=300,pollutants=['PM2.5','NOx'])
    assert initial['pending_recheck']['keys']==['electric'] and not initial['result']['metrics']
    choice = to_question(checklist(initial,REGIONS),{'electric':'confirmed'})
    assert choice=='전기 이륜차로 전환'
    electric = ask('전기 이륜차예요.',state=initial)
    assert electric['fields']=={**initial['fields'],'electric':True}
    assert ask('네, 맞아요.',state=initial)['fields']==electric['fields']
    assert electric['pending_recheck']['keys']==['replacement_km','factor_pm25','factor_nox']

    per_vehicle = ask('대당 연간 실제 대체 주행거리 12,000km.',CAPSS,state=electric)
    assert [m['value'] for m in per_vehicle['result']['metrics']]==pytest.approx([9.936,108])
    checklist_values = {spec.key:(value,status) for spec,value,status in checklist(per_vehicle,REGIONS)}
    assert checklist_values['factor_pm25']==(.00276,'휘발유 이륜차 CAPSS 대용값')
    assert checklist_values['factor_nox']==(.03,'휘발유 이륜차 CAPSS 대용값')
    assert checklist_values['pollutants'][0]=='PM2.5 · NOx'
    assert '(300 × 12,000) × (0.00276 − 0) ÷ 1,000 = 9.936 kg/년' in [
        row.expression for row in build(per_vehicle['result'])[1]]

    revised = ask('기존 이륜차 질소산화물 배출계수 0.04g/km로 바꿔 주세요.',state=per_vehicle)
    assert [m['value'] for m in revised['result']['metrics']]==pytest.approx([9.936,144])
    assert [row['reference'] for row in work(revised)['direct_emissions']]==[True,False]
    assert validate_result(json.loads(exports(revised['result'])['json']))==revised['result']


def test_direct_emission_uses_single_distance_basis_and_withholds_other_powertrain():
    case = ask(DIRECT,'전기 이륜차예요.', '연간 실제 대체 주행거리 합계 2,400,000km.',CAPSS)
    assert [m['value'] for m in case['result']['metrics']]==pytest.approx([6.624,72])
    conflict = ask('연간 실제 대체 주행거리 합계 1,000km, 대당 연간 실제 대체 주행거리 2,000km.',state=case)
    assert conflict['result']==case['result'] and '거리 기준을 하나' in conflict['clarification']['prompt']
    alternative = ask('전기 이륜차가 아니라 저배출 휘발유 모델이에요.',state=case)
    assert not alternative['result']['metrics'] and alternative['pending_recheck']['keys']==['electric']
