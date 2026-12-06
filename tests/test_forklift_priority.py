"""Verify equal-budget allocation, evidence boundaries and measured engine inputs."""

import json

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.planning.forklift_priority import FUEL_SCOPE, LOAD_CHOICE, PUBLIC_CHOICE, TIER_CHOICES, UNCHANGED, UNIFORM, WELL_MIXED, assess
from clicomap.reporting.calculation_record import build


REGIONS = [{'code':'48120','name':'경상남도 창원시'}]
INTRO = '경남 창원시입니다. 부품공장에 경유 지게차 20대가 있고 일부 작업장은 야외입니다. '
COMPARE = INTRO+'먼저 실내 장비만 전동화하는 경우와 같은 예산으로 야외 장비부터 바꾸는 경우를 비교해주세요.'
POOLED = '장비별 연료사용량은 없고 부서 총량만 있습니다.'
BUDGET = '실내 지게차 15대, 두 안의 공통 개조 예산 2억 5천만원.'
FUEL = '부서 연간 경유 사용량 20,000L, 경유 사용량 배출계수 20g/L, 대상 물질 NOx.'
SHARE = '실내 지게차 연료 비중 60%.'
HOURS = INTRO+'매일 가동이 3시간에서 7시간으로 늘어난 장비만 교체하면 감축이 얼마나 달라져요?'
ENGINE = '기존 엔진 대당 정격출력 50kW, 실측 평균 엔진 축출력 24kW, 가동시간이 바뀐 교체 장비 4대, 연간 가동일 200일.'
TIER = TIER_CHOICES['Tier-3']
POWER = INTRO+'산업장비 엔진 출력과 실제 부하 측정이 다를 때 무엇을 넣어야 하나요?'
LOAD = '평균 엔진 부하율 60%.'
BOUND = INTRO+'작업장 노출과 도시 배출을 각각 어느 단계까지 계산할 수 있는지 보여주세요.'
ROOM = '대상 물질 PM2.5, 실내 발생 감소량 0.04g/h, 작업장 체적 1000m³, 시간당 실외공기 교환율 2회/h.'
CITY = '실내 연간 발생 감축량 0.08kg/년, 야외 연간 직접 감축량 20kg/년, 실내 발생의 연간 유출률 40%.'


def ask(*texts,state=None,**options):
    for text in texts:
        state=respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)
        assert state['route']=='forklift_priority'
    return state


def work(state):
    return state['result']['document']['work']


def test_total_fuel_scope_and_conservation_bounds_before_uniform_assumption():
    state=ask(COMPARE,POOLED,BUDGET,PUBLIC_CHOICE,FUEL)
    arms=work(state)['portfolio']['arms']
    assert arms['indoor']['picks']=={'indoor':7,'outdoor':0}
    assert arms['outdoor']['picks']=={'indoor':2,'outdoor':5}
    assert arms['outdoor']['used']==239_036_000 and arms['indoor']['left']==10_964_000
    assert state['pending_recheck']['keys']==['fuel_only'] and arms['outdoor']['kg'] is None
    confirmed=ask(FUEL_SCOPE,state=state)
    assert [r['value'] for r in confirmed['result']['metrics']]==[0,400,0,400]
    split=ask(SHARE,state=confirmed)
    assert [r['value'] for r in split['result']['metrics']]==[0,240,160,400]
    assumed=ask(UNIFORM,state=split)
    assert [r['value'] for r in assumed['result']['metrics']]==[112,192,7,7]
    assert '야외 우선안의 직접 감축량이 더 큽니다' in assumed['result']['summary']
    result=assumed['result']
    assert validate_result(json.loads(exports(result)['json']))==result
    assert result['tables']['창원 공고 범위'][0]['시 전체 예정(대)']==9


def test_all_selected_mixed_zones_cannot_double_the_same_department_fuel():
    fields=dict(fleet=20,indoor=15,outdoor=5,budget=500_000_000,indoor_cost=20_000_000,outdoor_cost=20_000_000,
                fuel=20000,fuel_only=True,fuel_factor=20,species='NOx')
    arms=assess(fields)['portfolio']['arms']
    assert arms['outdoor']['kg']==[400,400] and arms['indoor']['kg']==[0,400]
    invalid=ask('야외 지게차 8대.',state=ask(COMPARE,POOLED,BUDGET))
    assert '중복 없이 전체' in invalid['clarification']['prompt']


def test_duration_change_uses_measured_power_and_capss_only_when_selected():
    start=ask(HOURS,UNCHANGED,ENGINE)
    assert work(start)['activity']['ratio']==pytest.approx(7/3)
    assert work(start)['activity']['factor'] is None
    chosen=ask(TIER,state=start)
    assert [r['value'] for r in chosen['result']['metrics']][:3]==pytest.approx([212.544,495.936,283.392])
    expected='24 × 7 × 4 × 200 × 3.69 ÷ 1,000 = 495.936 kg/년'
    assert expected in [row.expression for row in build(chosen['result'])[1]]
    assert {spec.key:(value,status) for spec,value,status in checklist(chosen,REGIONS)}['shaft_factor']==(3.69,'CAPSS NOx 축일 참고값')
    power=ask(POWER,LOAD,state=chosen)
    assert [r['value'] for r in power['result']['metrics']]==[24,30]
    alternate=ask(LOAD_CHOICE,state=power)
    assert work(alternate)['activity']['power']==24 and work(alternate)['activity']['proxy']==24
    assert 'load' not in alternate['fields']
    assert {spec.key:(value,status) for spec,value,status in checklist(alternate,REGIONS)}['load']==(48,'CAPSS 건설장비 대표 부하율 대용값')
    restored=ask(LOAD,state=alternate)
    assert 'capss_load' not in restored['fields'] and work(restored)['activity']['proxy']==30
    switched=ask('대상 물질 PM2.5.',state=chosen)
    assert work(switched)['activity']['factor'] is None and switched['fields']['after_h']==7


def test_workplace_room_average_and_annual_city_mass_follow_different_inputs():
    state=ask(BOUND,ROOM,CITY)
    assert work(state)['boundaries']['concentration'] is None
    assert work(state)['boundaries']['city']==pytest.approx(20.032)
    complete=ask(WELL_MIXED,state=state)
    assert work(complete)['boundaries']['concentration']==20
    equations=[r.expression for r in build(complete['result'])[1]]
    assert '0.04 × 1,000,000 ÷ 2,000 = 20 µg/m³' in equations
    assert '20 + 0.032 = 20.032 kg/년' in equations
    changed=ask('시간당 실외공기 교환율 4회/h.',state=complete)
    assert work(changed)['boundaries']['concentration']==10 and work(changed)['boundaries']['city']==work(complete)['boundaries']['city']


def test_provider_uses_only_verbatim_inputs_and_preserves_a_verified_record(monkeypatch):
    from clicomap.assistant import provider

    def accept(_,payload,_schema,**_kwargs):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accept)
    state=ask(COMPARE,POOLED,use_llm=True,config=object())
    assert state['interpreter']=='compatible_llm' and state['extraction']['applied_fields']=={'pooled_fuel':True}
    monkeypatch.setattr(provider,'request_json',lambda *_args,**_kwargs:{'input_ids':[]})
    held=ask(BUDGET,state=state,use_llm=True,config=object())
    assert held['result']==state['result'] and held['fields']==state['fields'] and held['extraction']['interpreter']=='llm_rejected'
