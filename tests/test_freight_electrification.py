"""Exercise the port fleet journey, reference scopes and replayable equations."""

import json

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.planning.freight_electrification import GRID_CHOICE, ROAD_CHOICE
from clicomap.reporting.calculation_record import build


REGIONS = [{'code':'41220','name':'경기도 평택시'}, {'code':'52130','name':'전북특별자치도 군산시'}]
INTRO = '경기 평택시입니다. 항만 화물차 중 하루 주행거리가 긴 차를 먼저 전기차로 바꾸려고 합니다. '
COMPARE = '120대 모두 동일하게 지원하는 안과 주행거리가 긴 30대부터 바꾸는 안의 감축을 비교해주세요.'
DAYS = '한 대가 실제로 운행하는 날은 연 220일입니다.'
DISTANCE = '전체 차량의 대당 평균 주행거리 100km, 장거리군 대당 평균 주행거리 200km.'
ROAD = ROAD_CHOICE.format(category='특수차 견인차')
SPEED = '평균차속 50km/h.'
INDIRECT = '차량에서 줄어든 NOx와 발전에서 생긴 간접 배출을 구분해주세요.'
POWER = '충전 전력 소비 원단위 1.3kWh/km.'
GRID = GRID_CHOICE.format(plant='보령기력')
LOGISTICS = '충전 대기 때문에 대당 하루 운행이 한 번씩 줄면 물류 영향도 보고 싶어요.'
EVIDENCE = '자동차 등록의 차종과 실제 통행 자료를 맞출 때 표본 범위를 확인해주세요.'


def ask(*texts,state=None,**options):
    for text in texts:
        state = respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)
        assert state['route']=='freight_electrification'
    return state


def work(state):
    return state['result']['document']['work']


def started():
    return ask(INTRO+COMPARE,DAYS,DISTANCE)


def test_compare_uses_actual_operating_days_and_keeps_both_denominators():
    start = ask(INTRO+COMPARE)
    assert start['pending_recheck']['keys']==['days']
    days = ask(DAYS,state=start)
    assert '120 × 220 = 26,400 대·일/년' in [row.expression for row in build(days['result'])[1]]
    assert days['pending_recheck']['keys']==['full_km','priority_km']
    known = ask(DISTANCE,state=days)
    assert work(known)['arms']['full']['distance']==2_640_000
    assert work(known)['arms']['priority']['distance']==1_320_000
    assert ROAD in known['clarification']['choices']
    chosen = ask(ROAD,state=known)
    assert chosen['pending_recheck']['keys']==['speed']
    assert work(chosen)['arms']['priority']['direct'] is None
    calculated = ask(SPEED,state=chosen)
    result = calculated['result']
    assert work(calculated)['arms']['priority']['direct']==pytest.approx(355.9631796)
    assert result['metrics'][2]['value']==50
    proof = build(result)
    assert '1,320,000 × (42.7393 × 50^(-1.2949)) ÷ 1,000 ≈ 355.96318 kg/년' in [row.expression for row in proof[1]]
    package = exports(result)
    assert validate_result(json.loads(package['json']))==result
    assert '42.7393 × 50^(-1.2949)' in package['html']
    assert {field.key:basis for field,_,basis in checklist(calculated,REGIONS)}['common_nox'].startswith('공개 CAPSS')


def test_direct_indirect_and_charge_loss_use_distinct_service_boundaries():
    prior = ask(ROAD,SPEED,INDIRECT,POWER,state=started())
    assert GRID in prior['clarification']['choices']
    electrical = ask(GRID,state=prior)
    before = work(electrical)['arms']['priority']
    assert before['upstream']==pytest.approx(96.044776)
    assert before['net']==pytest.approx(before['direct']-before['upstream'])
    assert any('0.054 ÷ (1 − 3.52%)' in row.expression for row in build(electrical['result'])[1])
    logistics = ask(LOGISTICS,state=electrical)
    after = work(logistics)['arms']['priority']
    assert after['direct']==before['direct'] and after['net']==before['net']
    assert after['gross_loss']==6600 and after['unserved'] is None
    assert [row.label for row in build(logistics['result'])[0]] == ['대상과 연간 운행일','충전 대기와 대체 운행']
    ordinary = ask('기존 대당 하루 운행 횟수 6회.',state=logistics)
    assert ordinary['fields']['initial_trips']==6 and ordinary['fields']['lost_trips']==1
    assert work(ask('연간 210일 운행합니다.',state=ordinary))['arms']['priority']['gross_loss']==6300
    tonnes = ask('미충족 화물량도 알려줘.', '대체 배차 비중 60%. 운행 1회당 평균 화물량 15톤.',state=logistics)
    assert work(tonnes)['arms']['priority']['lost_tonnes']==39600
    assert '2,640 × 15 = 39,600 t/년' in [row.expression for row in build(tonnes['result'])[1]]
    assert work(ask('우선 전환 대수 40대.',state=tonnes))['arms']['priority']['gross_loss']==8800


def test_generation_factor_needs_loss_and_direct_consumer_value_overrides_it():
    state = ask('공통 경유 NOx 계수 1.1g/km.',INDIRECT,POWER,'발전단 NOx 계수 0.4g/kWh.',state=started())
    assert state['pending_recheck']['keys']==['delivery_loss']
    assert work(state)['arms']['priority']['upstream'] is None
    with_loss = ask('송배전 손실률 20%.',state=state)
    assert work(with_loss)['grid']==.5
    edited = ask('충전 소비단 전력 NOx 계수 0.8g/kWh.',state=with_loss)
    assert work(edited)['grid']==.8
    assert work(edited)['arms']['priority']['net']<work(with_loss)['arms']['priority']['net']


def test_freight_grid_reference_replays_during_source_outage(monkeypatch):
    from clicomap.reporting import freight_electrification

    state=ask(ROAD,SPEED,INDIRECT,POWER,GRID,state=started())
    before=work(state)
    assert before['power']['plant']=='보령기력'

    def unavailable():
        raise OSError('test fixture unavailable')

    monkeypatch.setattr(freight_electrification,'references',unavailable)
    assert validate_result(json.loads(exports(state['result'])['json']))==state['result']
    changed=ask('연간 210일 운행합니다.',state=state)
    assert work(changed)['power']==before['power']
    assert work(changed)['arms']['priority']['upstream']==pytest.approx(before['arms']['priority']['upstream']*210/220)
    blocked=ask(GRID_CHOICE.format(plant='인천복합'),state=changed)
    assert blocked['result']==changed['result'] and '공표 발전 자료' in blocked['clarification']['prompt']


def test_public_gate_sample_cannot_fill_daily_km_or_vehicle_counts():
    result = ask(INTRO+EVIDENCE)['result']
    fact = build(result)
    assert '100 × 519 ÷ 757 ≈ 68.6 %' in [row.expression for row in fact[1]]
    assert '757 + 296 = 1,053 건' in [row.expression for row in fact[1]]
    assert all(row['distance'] is None for row in result['document']['work']['arms'].values())
    outside = ask(INTRO.replace('경기 평택시','전북 군산시')+EVIDENCE)
    assert outside['result']['metrics']==[]
    separate = respond(None,'군산시에서 국비를 못 받으면 전기 화물차와 항만 장비 전동화 중 어떤 사업을 남길 만한가요?',{'regions':REGIONS})
    assert separate['route']!='freight_electrification'


def test_grounding_failure_and_inconsistent_edits_do_not_replace_the_result(monkeypatch):
    from clicomap.assistant import provider

    prior = ask('공통 경유 NOx 계수 2g/km.',state=started())
    oversized = ask('우선 전환 대수 130대.',state=prior)
    assert oversized['fields']==prior['fields'] and oversized['result']==prior['result']
    assert '전체 대수 이하' in oversized['clarification']['prompt']
    seen = []

    def incomplete(_,payload,_schema,**_options):
        assert all(item['quote'] in payload['question'] for item in payload['source_inputs'])
        seen.append(payload)
        return {'input_ids':[]}

    monkeypatch.setattr(provider,'request_json',incomplete)
    held = ask(LOGISTICS,state=prior,use_llm=True,config=object())
    assert held['fields']==prior['fields'] and held['result']==prior['result']
    assert held['extraction']['interpreter']=='llm_rejected'
    assert 'validation_feedback' in seen[1]
