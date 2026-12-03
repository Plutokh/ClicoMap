import json

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS=[{'code':'41111','name':'경기도 수원시장안구'},{'code':'41113','name':'경기도 수원시권선구'},
         {'code':'41115','name':'경기도 수원시팔달구'},{'code':'41117','name':'경기도 수원시영통구'},
         {'code':'48123','name':'경상남도 창원시성산구'},{'code':'48121','name':'경상남도 창원시의창구'}]
INTRO='경기 수원시입니다. 버스 우선신호를 시범 적용해 노선 평균속도를 높이려 합니다. '
AVERAGES=INTRO+'같은 주행거리에서 질소산화물 배출이 얼마나 달라져요?'
PASSENGERS=INTRO+'승용차 신호 대기가 길어지는 영향까지 포함한 순감축을 볼 수 있나요?'
SENSITIVITY=INTRO+'운행 로그의 평균속도만 있고 순간 가감속이 없으면 어디까지 해석하죠?'
SCOPE='대상 노선 13번 상행. 비교 기간 2026년 10월.'
FLEET='버스는 전기와 경유가 섞여 있습니다.'
DISTANCES='전후 공통 경유 버스 VKT 600km, 전후 공통 전기 버스 VKT 400km.'
CAPSS_INPUT='경유 버스 제작연월 2020년 2월. 시행 전 경유 버스 평균속도 20km/h, 시행 후 경유 버스 평균속도 25km/h.'
IDLE='승용차 통행 1000건. 승용차 대당 추가 엔진 가동 공회전 30초. 승용차 NOx 공회전 배출계수 30g/h.'
PROFILE='시행 전 경유 버스 속도별 VKT 비중 10km/h 50%, 30km/h 50%; 시행 후 경유 버스 속도별 VKT 비중 15km/h 50%, 35km/h 50%.'
PUBLIC='창원 원이대로 S-BRT 공개 관측에서 하행 오전 첨두를 보여줘.'


def ask(*turns,state=None):
    for turn in turns:
        state=respond(state,turn,{'regions':REGIONS},today='2026-11-22')
        assert state['route']=='bus_priority',(turn,state['route'])
    return state


def metrics(state):
    return {row['label']:row['value'] for row in state['result']['metrics']}


def test_mixed_fleet_uses_activity_not_vehicle_mix_and_reviewed_curve():
    state=ask(AVERAGES,FLEET)
    assert state['fields']['mixed'] is True
    assert 'before_diesel' not in state['fields']
    state=ask(SCOPE,state=state)
    assert state['result']['tables']['공개 노선 인가 참고'][0]['왕복 인가거리(km)']==34.3
    assert 'before_diesel' not in state['fields']
    state=ask(DISTANCES,CAPSS_INPUT,state=state)
    result=state['result']
    factor=lambda v:600*112.1229*v**-1.6393*1.06/1000
    assert metrics(state)['경유 버스 NOx 감축']==pytest.approx(factor(20)-factor(25))
    assert result['document']['work']['phases']['before']['factor_rows'][0]['id']=='capss7-071'
    assert {row['전기 직접 NOx(kg)'] for row in result['tables']['연료별 주행·배기관 배출']}=={0}
    assert '112.1229 × 20^-1.6393' in build(result)[1][0].expression
    assert '국가미세먼지정보센터' in exports(result)['html']
    validate_result(json.loads(json.dumps(result,ensure_ascii=False)))


def test_passenger_idle_can_reverse_bus_reduction_and_edits_one_input():
    state=ask(PASSENGERS,SCOPE,DISTANCES,CAPSS_INPUT,IDLE)
    assert metrics(state)['승용차 추가 공회전 NOx']==pytest.approx(.25)
    assert metrics(state)['버스·승용차 공회전 반영 순감축']<0
    state=ask(to_question(checklist(state,REGIONS),{'car_idle_seconds':12}),state=state)
    assert metrics(state)['승용차 추가 공회전 NOx']==pytest.approx(.1)
    assert metrics(state)['버스·승용차 공회전 반영 순감축']>0
    assert state['fields']['after_speed']==25
    state=ask('추가 공회전은 없습니다.',state=state)
    assert metrics(state)['버스·승용차 공회전 반영 순감축']==metrics(state)['경유 버스 NOx 감축']


def test_speed_distribution_changes_factor_and_mean_is_not_a_drive_cycle():
    state=ask(SENSITIVITY,SCOPE,DISTANCES,CAPSS_INPUT)
    old=metrics(state)['경유 버스 NOx 감축']
    assert '가속·감속과 공회전을 따로 판정하기 어렵습니다' in state['result']['summary']
    state=ask(PROFILE,state=state)
    rows=state['result']['tables']['평균속도와 속도대별 민감도']
    assert [row['거리 가중 평균속도(km/h)'] for row in rows]==[20,25]
    assert all(row['구간별 합계 − 평균 적용(kg)']>0 for row in rows)
    assert metrics(state)['경유 버스 NOx 감축']>old
    assert '50% × 10^-1.6393' in build(state['result'])[1][0].expression
    next_state=ask('시행 후 경유 버스 속도별 VKT 비중 15km/h 40%, 35km/h 50%.',state=state)
    assert '100%' in next_state['clarification']['prompt']
    assert next_state['fields']['after_bins']==state['fields']['after_bins']


def test_public_reference_survives_lookup_without_rebinding_suwon_plan():
    state=ask(AVERAGES,SCOPE,DISTANCES,CAPSS_INPUT)
    old=state['result']['metrics']
    state=ask(PUBLIC,state=state)
    assert method_for(state['result'])=='bus_priority_observations'
    assert metrics(state)['버스 속도 변화']==5.3
    assert metrics(state)['일반차 속도 변화']==-7.2
    assert state['fields']['place']=='경기도 수원시'
    state=ask('수원 우선신호 계산으로 돌아가.',state=state)
    assert state['result']['metrics']==old


def test_unsupported_model_year_requires_explicit_factors_without_extrapolation():
    state=ask(AVERAGES,SCOPE,DISTANCES,CAPSS_INPUT,'경유 버스 제작연월 2022년 2월.')
    assert not metrics(state)
    assert '현장 계수' in state['result']['summary']
    state=ask('시행 전 경유 버스 NOx 배출계수 1.2g/km, 시행 후 경유 버스 NOx 배출계수 1g/km.',state=state)
    assert metrics(state)['경유 버스 NOx 감축']==pytest.approx(.12)
    state=ask('시행 후 경유 버스 평균속도 27km/h.',state=state)
    assert 'after_factor' not in state['fields']
    assert '경유 버스 NOx 감축' not in metrics(state)
