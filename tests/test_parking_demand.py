import json

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build


REGIONS = [{'code':'27260','name':'대구광역시 수성구'},{'code':'11500','name':'서울특별시 강서구'}]
SCOPE = '대구 수성구 공영주차장 요금 인상을 검토합니다. '
INVENTORY = SCOPE+'무료 환승주차를 늘리는 안과 비교해주세요.'
DISTANCE = SCOPE+'인근 골목으로 주차가 20% 이동하면 공회전과 차량 이동 배출이 어떻게 달라질까요?'
VERIFICATION = SCOPE+'주차 회전율에서 도로 통행 변화까지 검증하려면 무엇이 필요한가요?'
ECONOMICS = SCOPE+'시 수입 증가와 대기편익을 경제성 표에서 따로 보여주세요.'


def ask(*turns,state=None):
    for turn in turns:
        state = respond(state,turn,{'regions':REGIONS},today='2026-11-22')
        assert state['route']=='parking_demand',(turn,state['route'])
    return state


def metric(state,label):
    return next(row['value'] for row in state['result']['metrics'] if row['label']==label)


def test_locations_and_observation_months_are_never_guessed():
    state = ask(INVENTORY,'공영주차장 2곳만 대상입니다.')
    assert state['fields']['site_count']==2
    assert '2곳의 주차장 이름' in state['clarification']['prompt']
    assert not state['result']['metrics']
    state = ask('만촌역 1·2번 주차장이요.',state=state)
    assert [item['공개 현황 주차면'] for item in state['result']['document']['observation']['assets']]==[9,10]
    assert not state['result']['metrics']
    assert '월별 표본 없음' in state['result']['summary']
    validate_result(json.loads(json.dumps(state['result'],ensure_ascii=False)))


def test_observations_use_weighted_hours_and_keep_partial_year_visible():
    state = ask('대구 수성구 범어공영주차장 공개 가동률을 알려줘.')
    result = state['result']
    assert result['kind']=='parking_demand'
    assert metric(state,'범어공영주차장 가동률') == pytest.approx(53.83044978)
    assert '439,747.4 ÷ 816,912 × 100' in build(result)[1][0].expression
    assert '30분 600원' in exports(result)['html']
    assert '등록 요금 참고' in exports(result)['html']
    state = ask('2026년만 보여줘.',state=state)
    assert state['fields']['window']==['2026-01','2026-12']
    assert '8/12개월' in state['result']['summary']
    state = ask('2025년 1월만',state=state)
    assert not state['result']['metrics']
    assert '해당 기간 표본 없음' in state['result']['summary']


def test_displacement_uses_explicit_denominator_and_scope_and_edits_only_named_condition():
    start = ask(DISTANCE)
    assert start['fields']['share']==20
    assert '기준이 되는 입차' in start['clarification']['prompt']
    state = ask('1개월 동안 기준 입차 1,000건. NOx.',
                '대당 추가 주행거리 1.5km, 대당 추가 공회전 3분. 주행 배출계수 0.8g/km, 공회전 배출계수 6g/h.',state=start)
    assert state['clarification'] is None
    assert metric(state,'골목으로 이동한 차량통행')==200
    assert metric(state,'추가 주행 NOx')==pytest.approx(.24)
    assert metric(state,'추가 공회전 NOx')==pytest.approx(.06)
    assert metric(state,'골목 이동에 따른 추가 NOx')==pytest.approx(.3)
    assert len(build(state['result'])[1])==4
    state = ask('공회전은 없어.',state=state)
    assert metric(state,'골목 이동에 따른 추가 NOx')==pytest.approx(.24)
    assert '공회전 배출계수' not in {row['label'] for row in state['result']['inputs']}
    state = ask(to_question(checklist(state,REGIONS),{'share':10}),state=state)
    assert metric(state,'골목 이동에 따른 추가 NOx')==pytest.approx(.12)
    state = ask('PM10으로 봐줘.',state=state)
    assert '주행 배출계수' in state['clarification']['prompt']
    assert not any(row['label'].endswith('NOx') for row in state['result']['metrics'])


def test_verification_and_city_cash_keep_distinct_boundaries():
    state = ask(VERIFICATION,'같은 시설·도로·요일·시간대로 맞췄습니다.',
                '시행 전 운영 주차면 10면, 시행 후 운영 주차면 20면, 시행 전 관측 일수 5일, 시행 후 관측 일수 5일. '
                '시행 전 실제 입차 100건, 시행 후 실제 입차 150건, 시행 전 도로 교통량 1000대, 시행 후 도로 교통량 900대.')
    assert metric(state,'회전율 변화')==-.5
    assert metric(state,'같은 시간창의 일평균 도로 교통량 변화')==-20
    assert '대조구간' in state['result']['summary']
    state = ask('전후 도로는 동일하지만 관측 시간대가 다릅니다.',state=state)
    assert state['fields']['matched'] is False
    assert not state['result']['metrics']
    state = ask(ECONOMICS,'한 달 동안 전 지자체 귀속 징수액 100만원, 후 지자체 귀속 징수액 130만원, 추가 운영비 10만원.',state=state)
    assert metric(state,'지자체 재정 순변화')==200000
    assert all(row['label']!='별도 입력한 대기편익' for row in state['result']['metrics'])
    state = ask('별도로 산정한 대기편익 50만원.',state=state)
    assert metric(state,'별도 입력한 대기편익')==500000
    assert metric(state,'지자체 재정 순변화')==200000
