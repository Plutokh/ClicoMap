import json

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'30200','name':'대전광역시 유성구'},{'code':'31110','name':'울산광역시 중구'}]
INTRO = '대전 유성구에서 출퇴근 버스 배차 간격을 줄이고 사업장 자전거를 지원하려고 합니다. '
COMPARE = INTRO+'두 대안을 같은 예산으로 비교해줘.'
WEATHER = INTRO+'비 오는 날 자전거 이용이 줄면 월별 성과가 얼마나 달라져?'
SURVEY = INTRO+'승용차에서 전환한 사람과 도보에서 전환한 사람을 조사에서 어떻게 나누나요?'
EMISSION = INTRO+'바뀐 통행거리와 도로 배출을 연결하는 식을 보여줘.'
COHORT = '자전거 이용자는 공단 종사자만 대상으로 합니다.'
REFERENCE = '타슈 2024년 평균 운영경비를 대용으로 적용. 자전거 이용 6000회.'
SCOPE = '1년 동안 운영비 기준입니다. 공통 예산 1,000만원. 버스 증차 지출 800만원.'
DEMAND = '증차로 대체한 승용차 통행 800건, 자전거로 대체한 승용차 통행 950건.'
JULY = '2025년 7월 근무일 20일, 비 온 날 5일, 비 없는 날 하루 이용 100건, 비 온 날 유지율 50%.'
PROXY = '2025년 7월 대전 133 관측소 월~금 근무일 대용으로 적용해줘. 비 없는 날 하루 이용 100건, 비 온 날 유지율 50%.'
COUNTS = '유효 조사 통행 1000인통행, 승용차에서 전환한 통행 280인통행, 도보에서 전환한 통행 410인통행.'
DISTANCE = '1개월 동안의 통행이야. NOx. 자전거안만. 승용차 평균 탑승 인원 1.4명, 건당 회피거리 4km, 승용차 배출계수 0.6g/km.'


def ask(*turns,state=None,**options):
    for turn in turns:
        state=respond(state,turn,{'regions':REGIONS},today='2026-11-22',**options)
        assert state['route']=='commute_cycling',(turn,state['route'])
    return state


def metrics(state):
    return {row['label']:row['value'] for row in state['result']['metrics']}


def test_cap_compares_fixed_plans_and_awaits_opt_in_to_city_mean():
    state=ask(COMPARE,COHORT,SCOPE)
    assert state['fields']['cohort']=='공단 종사자'
    assert state['result']['document']['work']['comparison'][1]['지출(원)'] is None
    state=ask(REFERENCE,DEMAND,state=state)
    assert state['result']['document']['work']['best']==['bike']
    assert metrics(state)['사업장 자전거 운영비 대용']==5_220_000
    assert '6,000 × 870 = 5,220,000 원' in build(state['result'])[1][1].expression
    assert '대전 전역 대여' in exports(state['result'])['html']
    state=ask('사업장 자전거 지출 1,200만원으로 바꿔줘.',state=state)
    assert state['result']['document']['work']['best']==['bus']
    assert state['fields']['bike_replaced']==950
    assert '사업장 자전거 운영비 대용' not in metrics(state)


def test_reference_operating_cost_needs_an_operating_budget_scope():
    state=ask(COMPARE,'1년 동안 공통 예산 1,000만원. 버스 증차 지출 800만원.',REFERENCE,DEMAND)
    assert '공통 비용 범위' in state['clarification']['prompt']
    assert not state['result']['document']['work']['complete_budget']
    assert metrics(state)['사업장 자전거 운영비 대용']==5_220_000
    state=ask(to_question(checklist(state,REGIONS),{'operating_scope':'운영비 기준'}),state=state)
    assert state['result']['document']['work']['best']==['bike']


def test_changing_target_group_keeps_budget_but_rechecks_costs_and_trips():
    state=ask(COMPARE,SCOPE,REFERENCE,DEMAND,COHORT)
    assert state['fields']['budget']==10_000_000
    assert state['fields']['period']=='1년'
    assert 'bike_replaced' not in state['fields']
    assert not state['result']['document']['work']['complete_budget']


def test_rain_uses_month_scoped_inputs_and_keeps_gaps_as_bounds():
    state=ask(WEATHER,PROXY)
    result=state['result']
    assert method_for(result)=='commute_cycling_weather'
    obs=result['document']['work']['active']['observed']
    assert obs=={'days':23,'wet':5,'dry':4,'unknown':14,'weekdays':True}
    assert metrics(state)=={'모두 비가 없을 때 이용':2300,'강수 반영 하한':1350,'강수 반영 상한':2050}
    validate_result(json.loads(json.dumps(result,ensure_ascii=False)))
    state=ask(JULY,state=state)
    assert metrics(state)['강수 반영 월 이용']==1750
    state=ask('8월은 근무일 21일, 비 온 날 2일, 비 없는 날 하루 이용 110건, 비 온 날 유지율 50%.',state=state)
    assert metrics(state)['강수 반영 월 이용']==2200
    state=ask('7월 유지율만 바꿀게. 비 온 날 유지율 30%.',state=state)
    assert metrics(state)['강수 반영 월 이용']==1650
    assert [row['강수 반영 하한'] for row in state['result']['document']['work']['monthly']]==[1650,2200]
    state=ask('비 온 날 30일.',state=state)
    assert '넘을 수' in state['clarification']['prompt']
    assert state['fields']['monthly']['2025-07']['wet_days']==5


def test_previous_modes_and_exhaust_keep_walk_and_bus_distinct():
    state=ask(SURVEY,COUNTS)
    assert method_for(state['result'])=='commute_cycling_survey'
    assert metrics(state)=={'승용차에서 바뀐 통행 비중':28.0,'도보에서 바뀐 통행 비중':41.0}
    assert state['result']['document']['work']['survey'][-1]['확인한 통행']==310
    state=ask('1개월 동안의 조사. 배출에 어떻게 이어지는지 보여줘. NOx. 자전거안만. '
              '승용차 평균 탑승 인원 1.4명, 건당 회피거리 4km, 승용차 배출계수 0.6g/km.',state=state)
    assert metrics(state)=={'자전거안 회피 승용차 거리':800.0,'자전거안 회피 NOx':.48}
    assert method_for(state['result'])=='commute_cycling_emissions'
    state=ask('두 대안 모두 배출을 계산. 증차안 회피 승용차 주행 1200km, 추가 버스 주행 100km, 버스 배출계수 8g/km.',state=state)
    assert metrics(state)['증차안 순감축 NOx']==pytest.approx(-.08)
    state=ask('PM10으로 평가해줘.',state=state)
    assert not metrics(state)
    assert '배출계수' in state['clarification']['prompt']


def test_structured_month_value_flows_through_same_intake():
    state=ask(WEATHER,JULY)
    question=to_question(checklist(state,REGIONS),{'wet_retained':40})
    state=ask(question,state=state)
    assert metrics(state)['강수 반영 월 이용']==1700
