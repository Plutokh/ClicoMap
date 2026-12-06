"""Check the public stop-event boundary and policy follow-ups in one transit dialogue."""

import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.transit_evidence import TABLE


REGIONS = [{'code':'41130','name':'경기도 성남시'}]
INTRO = '경기 성남시입니다. 급행버스 증차와 환승 할인에 각각 예산을 쓸 수 있습니다. '
COMPARE = INTRO+'1년 9억원에서 어느 쪽이 승용차 통행을 많이 대체하는지 평가해주세요.'
SPLIT = '출퇴근과 주말 통행을 구분해주세요.'
PROFILE = ('버스 증차 평일 출퇴근 승용차 대체 차량통행 8000건, 평일 그 외 1000건, 주말 500건. '
           '환승 할인 평일 출퇴근 승용차 대체 차량통행 4000건, 평일 그 외 1900건, 주말 1100건. '
           '증차안 지출 9.5억원, 할인안 지출 7.8억원.')
REVISION = '증차안 지출 8.5억원으로 바꿔줘.'
EMISSION = '교통수요 변화와 버스가 추가 배출한 양을 각각 보여주세요.'
BUS = ('NOx. 증차안 평균 회피거리 9km/건, 추가 버스 운행 횟수 480회, 추가 버스 운행당 거리 12.5km/회, '
       '승용차 배출계수 0.5g/km, 버스 배출계수 8g/km.')
FARE = '환승 할인안 평균 회피거리 8km/건, 추가 버스 운행 횟수 0회, 승용차 배출계수 0.5g/km.'
PUBLIC = INTRO+'승차 태그 자료로 줄어든 승용차 통행을 그대로 확인할 수 있나요?'
SHARE = INTRO+'환승 할인 이용자의 절반이 이미 대중교통 이용자라면 감축효과는 얼마나 달라지나요?'


def ask(*turns,state=None,**options):
    for turn in turns:
        state = respond(state,turn,{'regions':REGIONS},today='2026-11-22',**options)
        assert state['route']=='transit_demand',(turn,state['route'])
    return state


def test_published_events_show_sample_gaps_and_roundtrip_without_booking_trips():
    state = ask(PUBLIC)
    result = json.loads(json.dumps(state['result'],ensure_ascii=False))
    validate_result(result)
    assert result['kind']=='transit_evidence'
    assert [row['value'] for row in result['metrics']]==[799,804]
    assert result['tables'][TABLE][-1]=={'시간대':'주말','분류 기준':'표본 없음','정류장 도착':None,'정류장 출발':None}
    assert not any(key.startswith(('trip_','emission_','cost_')) for key in state['fields'])
    assert [row.expression for row in build(result)[1]]==['312 + 487 = 799 건','310 + 494 = 804 건']
    follow = ask('대체 통행 건수 비교로 돌아가서 평가 기간은 1년입니다.',state=state)
    assert '승용차에서 전환한' in follow['clarification']['prompt']
    assert 'trip_fare_total' not in follow['fields']


def test_budget_scope_excludes_over_limit_plan_and_cost_edit_keeps_demand():
    state = ask(COMPARE,SPLIT,PROFILE)
    result = state['result']
    validate_result(result)
    assert result['document']['totals']=={'bus':9500,'fare':7000}
    assert result['document']['budget']['best']==['fare']
    assert build(result)[1][-2].expression=='900,000,000 − 950,000,000 = -50,000,000 원'
    new_input = to_question(checklist(state,REGIONS),{'cost_bus':850000000})
    adjusted = ask(new_input,state=state)
    assert adjusted['result']['document']['budget']['best']==['bus']
    assert adjusted['result']['document']['totals']==result['document']['totals']
    assert adjusted['result']['document']['budget']['rows']['bus']['unit_cost']==pytest.approx(850e6/9500)
    ambiguous = ask('증차안 지출 8.5억원 말고 7억원.',state=adjusted)
    assert ambiguous['fields']['cost_bus']==850e6
    assert '최종 값' in ambiguous['clarification']['prompt']
    exclude = ask('할인안 지출 10억원, 증차안 지출 12억원.',state=adjusted)
    assert exclude['result']['document']['budget']['status']=='none'


def test_emission_reuses_confirmed_trips_and_updates_operations_with_same_coefficients():
    pending = ask(COMPARE,SPLIT,PROFILE,EMISSION,BUS)
    assert '환승 할인' in pending['clarification']['prompt']
    state = ask(FARE,state=pending)
    result = json.loads(json.dumps(state['result'],ensure_ascii=False))
    validate_result(result)
    assert result['document']['results']['bus']['net']==-5.25
    assert result['document']['results']['fare']['net']==28
    assert not any(key.endswith('_km') and key.split('_')[-2] in ('car','bus') for key in state['fields'])
    displayed={spec.key:(value,status) for spec,value,status in checklist(state,REGIONS)}
    assert displayed['emission_bus_car_km']==(85500,'계산값 · 전환 차량통행 × 건당 거리')
    assert displayed['emission_fare_bus_km']==(0,'계산값 · 추가 운행 0회')
    assert displayed['emission_fare_bus_factor']==(None,'선택 입력 · 주행 0km')
    assert '480 × 12.5 = 6,000 km' in build(result)[1][0].expression
    after = ask('증차안 추가 버스 운행 횟수 400회로 바꿔줘.',state=state)
    assert after['result']['document']['results']['bus']['net']==2.75
    assert after['fields']['emission_bus_car_factor']==.5
    assert '추가 운행 0회 = 0 km' in build(after['result'])[1][1].expression


def test_share_follow_up_uses_survey_assumption_without_taking_public_event_counts():
    state = ask(SHARE,'평가 기간은 1년입니다.','이용 인통행 12000건, 승용차 평균 탑승 인원 1.2명/대.')
    assert state['result']['document']['results']['displaced']==[0,5000.0]
    state = ask('나머지 중 승용차 전환 비중 30~60%.',state=state)
    assert state['result']['document']['results']['displaced']==[1500,3000]
    state = ask('40%예요.',state=state)
    assert state['result']['document']['results']['displaced']==2000
    assert state['fields']['shift_existing']==50
