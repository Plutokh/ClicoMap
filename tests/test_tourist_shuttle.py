import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.reporting.calculation_record import build as record_for
from clicomap.reporting.model_implementation import method_for
from clicomap.reporting.tourist_shuttle import build, columns


REGIONS = {'regions':[{'code':'26350','name':'부산광역시 해운대구'}, {'code':'26710','name':'부산광역시 기장군'}]}
OPEN = '부산 해운대구입니다. 관광 성수기에 셔틀을 운행해서 승용차를 덜 들어오게 하고 싶습니다. 주말만 무료 셔틀과 매일 유료 셔틀의 비용과 감축을 비교해주세요.'
FUEL = '셔틀은 12인승 전기차입니다.'
SEASON = '2027년, 7~8월입니다.'
DEMAND = '실제 승객 정원 11명, 하루 편도 운행 8회. 무료안 성수기 하루 수요 120인통행, 유료안 성수기 하루 수요 80인통행. 비수기 수요가 성수기의 25%입니다.'
ROAD = '탑승 중 승용차 대체 비중 40%, 승용차 평균 탑승 2명/대, 대체 차량통행당 회피 거리 6km, 승용차 직접 배기관 NOx 배출계수 0.8g/km.'
COST = '무료안 연 고정비 200만원, 무료안 운행일당 변동비 25만원, 유료안 연 고정비 400만원, 유료안 운행일당 변동비 30만원, 유료안 실수취 평균 운임 1,500원.'
PAUSE = '비수기 수요가 성수기의 25%라면 연중 운행보다 어느 시점에 쉬는 게 좋은가요?'
CHECK = '승객 집계와 기존 주차장 이용량으로 실제 전환을 검증할 수 있나요?'
MATCHED = '같은 기간·요일·시간대·집계 기준입니다.'
COUNTS = '대상 주차장 시행 전 입차 500대, 대상 주차장 시행 후 입차 400대, 대조 주차장 시행 전 입차 300대, 대조 주차장 시행 후 입차 250대.'


def walk(*turns, state=None, **options):
    for text in turns:
        state=respond(state,text,REGIONS,**options)
    return state


def work(state):
    return state['result']['document']['work']


def test_shuttle_capacity_and_cost_match_the_first_record():
    state=walk(OPEN,FUEL,SEASON)
    fields=state['fields']
    assert fields['listed_seats']==12 and 'seats' not in fields
    assert '운전자를 뺀 실제 승객 정원' in state['clarification']['prompt']
    state=walk(DEMAND,ROAD,COST,state=state)
    assert not state['clarification']
    free, paid=(work(state)['arms'][key] for key in ('free','paid'))
    assert free['capacity']==88
    assert (free['days'],free['peak_days'],free['boarding'],free['net'])==(104,18,4164,28000000)
    assert (paid['days'],paid['peak_days'],paid['boarding'],paid['net'])==(365,62,11020,96970000)
    assert free['saved']==pytest.approx(3.99744)
    assert paid['saved']==pytest.approx(10.5792)
    result=state['result']
    assert len(result['tables']['월별 탑승과 순감축'])==24
    assert any('4,164 × 40% ÷ 2 × 6 = 4,996.8 km' in row['대입식과 결과'] for row in result['tables']['단계별 수치 대입'])
    _,expressions,values=columns(result)
    assert '2,000,000 + 104 × 250,000 − 0 = 28,000,000 원' in [row.expression for row in expressions]
    assert '10.5792 kg' in [row.expression for row in values]
    assert method_for(result)=='tourist_shuttle'
    assert '10.5792 kg' in [row.expression for row in record_for(result)[2]]
    validate_result(json.loads(json.dumps(result)))


def test_offseason_correction_updates_the_tradeoff_without_overwriting_fixed_cost():
    state=walk(OPEN,FUEL,SEASON,DEMAND,ROAD,COST,PAUSE)
    assert work(state)['arms']['pause']['net']==15160000
    assert work(state)['arms']['pause']['saved']==pytest.approx(4.7616)
    assert [row['value'] for row in state['result']['metrics']]==pytest.approx([81810000,5.8176])
    state=walk('비수기 수요를 25%에서 35%로 바꿔줘.',state=state)
    assert state['fields']['off']==35
    assert work(state)['arms']['paid']['boarding']==13444
    assert work(state)['arms']['pause']['gross_fixed']==4000000
    assert [row['value'] for row in state['result']['metrics']]==pytest.approx([78174000,8.14464])
    assert '월별 탑승과 순감축' in state['result']['tables']


def test_public_visits_and_same_scope_parking_are_independent_of_reduction():
    state=walk(OPEN,FUEL,SEASON,DEMAND,ROAD,COST,CHECK,COUNTS)
    assert not state['result']['metrics']
    assert sum(row['개장기간 방문객(명)'] for row in state['result']['tables']['해운대 개장기간 방문객'])==9994915
    state=walk(MATCHED,'유효 탑승 조사 200인통행, 조사 중 승용차 대체 50인통행.',state=state)
    assert [row['value'] for row in state['result']['metrics']]==[25,50]
    assert method_for(state['result'])=='tourist_shuttle_validation'
    assert state['fields']['car_share']==40
    assert not any(row['label']=='탑승 중 승용차 대체 비중' for row in state['result']['inputs'])
    state=walk('설문 비중을 두 대안에 적용해주세요.',state=state)
    assert state['fields']['car_share']==25 and state['fields']['survey_basis']==[50,200]
    assert any('자체 조사값' in row['basis'] for row in state['result']['inputs'])
    state=walk('월별 예상 이용자 수와 순감축량을 한 그래프로 보고 싶어요.',state=state)
    assert state['result']['document']['mode']=='scenario'


def test_use_public_calendar_only_within_its_actual_place_and_year():
    state=walk(OPEN,FUEL,'2025년 공개 개장기간을 성수기 대용으로 적용해주세요.')
    assert state['fields']['year']==2025
    rows=work(state)['arms']
    assert rows['paid']['peak_days']==86 and rows['free']['peak_days']==26
    statuses={field.key:status for field,_,status in checklist(state,REGIONS['regions'])}
    assert all(statuses[key].startswith('공개 참고 적용') for key in ('year','peak'))
    state=walk('평가연도 2027년으로 변경해줘.',state=state)
    assert not work(state)['arms'] and work(state)['missing']==('peak',)
    state=walk('부산 기장군으로 바꿔줘.',state=state)
    assert '해운대 개장기간 방문객' not in state['result']['tables']
    assert state['fields'].get('place')=='부산광역시 기장군' and 'year' not in state['fields']


def test_gas_and_electric_are_counted_at_the_same_tailpipe_boundary():
    fields=dict(place='부산광역시 해운대구',year=2027,peak=[7],seats=10,runs=10,off=0,
                free_peak=100,paid_peak=100,car_share=10,occupancy=2,car_km=1,species='NOx',factor=1,
                electric=False,run_km=2,bus_factor=1)
    result=build(fields,'paid and free')
    assert result['document']['work']['arms']['paid']['saved']==pytest.approx((3100*.1/2-365*20)/1000)
    with pytest.raises(ValueError,match='순수 전기'):
        build({**fields,'electric':True},'changed incompatible factor')
