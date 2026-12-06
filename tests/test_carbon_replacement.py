import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.reporting.calculation_record import build as calculation_record


REGIONS=[{'code':'31110','name':'울산광역시 중구'},{'code':'41570','name':'경기도 김포시'}]
RESOURCES={'regions':REGIONS}
INTRO='울산 중구입니다. 공공 차고지 도장 공정에 활성탄 흡착기를 달려고 합니다. '
COST='활성탄을 분기마다 바꾸는 안과 반기마다 바꾸는 안의 운영비를 비교해주세요.'
SATURATED='흡착제가 포화된 10일간 배출이 원래 수준으로 돌아온다면 순감축은 얼마나 줄어요?'
FRACTIONS='평가 기간 도료 내 VOC 100kg, 공기방출분율 60%, 포집률 80%, 정상 장치 제거율 90%.'


def reply(previous, text):
    state=respond(previous,text,RESOURCES)
    result=validate_result(json.loads(json.dumps(state['result'],sort_keys=True)))
    if result['metrics']:
        a,b,c=calculation_record(result)
        assert [r.label for r in a]==[r.label for r in b]==[r.label for r in c]
    return state


def test_first_year_counts_and_reference_scope():
    state=reply(None,INTRO+COST)
    assert state['clarification']['field']=='delay'
    state=reply(state,'첫해 3개월은 흡착기 설치 전입니다.')
    a,b=state['result']['document']['work']['plans'].values()
    assert a['changes']==[7,10] and b['changes']==[10]
    assert state['clarification']['field']=='replacement'
    assert set(state['clarification']['choices'])=={'김포 도장업체 1회 교체비 예시 적용'}
    state=reply(state,'김포 도장업체 1회 교체비 예시 적용')
    assert state['fields']['place']=='울산광역시 중구'
    assert [r['value'] for r in state['result']['metrics']]==[3_000_000,1_500_000]
    assert any(spec.key=='replacement' and status.startswith('공개 참고') for spec,_,status in checklist(state,REGIONS))
    state=reply(state,'설치 전 기간 6개월로 변경해줘.')
    assert [r['value'] for r in state['result']['metrics']]==[1_500_000,0]
    state=reply(state,'1회 교체비 120만원, 초기 여재 충전비 70만원, 가동 월 고정 운영비 10만원.')
    assert [r['value'] for r in state['result']['metrics']]==[1_200_000,2_500_000,0,1_300_000]
    state=reply(state,'김포 도장업체 1회 교체비 예시 적용')
    assert [r['value'] for r in state['result']['metrics']]==[1_500_000,2_800_000,0,1_300_000]


def test_no_replacement_if_period_ends_before_installation():
    state=reply(None,INTRO+COST)
    state=reply(state,'첫해 12개월은 흡착기 설치 전입니다.')
    assert state['clarification'] is None
    assert all(v['value']==0 for v in state['result']['metrics'])
    change=reply(state,'설치 전 기간을 13개월로 바꿔줘.')
    assert change['result']==state['result']


def test_equal_saturation_days_do_not_force_equal_emissions():
    state=reply(None,INTRO+SATURATED)
    assert state['fields']['saturated_days']==10
    assert state['fields']['saturated_efficiency']==0
    state=reply(state,FRACTIONS)
    assert state['clarification']['field']=='saturated_mass'
    assert any(r['label']=='포화 없는 비교의 대기 방출량' for r in state['result']['metrics'])
    state=reply(state,'실제 가동일 100일, 가동일마다 같은 VOC량 가정 적용.')
    assert [r['value'] for r in state['result']['metrics']]==pytest.approx([4.32,38.88,21.12])
    state=reply(state,'포화 기간 도료 내 VOC 30kg입니다.')
    assert [r['value'] for r in state['result']['metrics']]==pytest.approx([12.96,30.24,29.76])
    assert not any(r['label']=='포화 기간 질량 배분' for r in state['result']['inputs'])
    changed=reply(state,'포화 기간 장치 제거율 20%로 바꿔줘.')
    assert [r['value'] for r in changed['result']['metrics']]==pytest.approx([10.08,33.12,26.88])
    changed=reply(changed,'가동일마다 같은 VOC량 가정 적용')
    assert [r['value'] for r in changed['result']['metrics']]==pytest.approx([3.36,39.84,20.16])


def test_efficiency_is_weighted_by_measured_inlet():
    state=reply(None,INTRO+'신품 흡착효율과 연말 실측효율 중 어느 값을 연간 계산에 써야 하나요?')
    assert state['clarification']['field']=='periods' and not state['result']['metrics']
    state=reply(state,'장치 유입 VOC 80kg, 실측 제거율 90%. 장치 유입 VOC 20kg, 실측 제거율 60%.')
    assert state['result']['metrics'][0]['value']==84


def test_control_fraction_keeps_uncaptured_emissions():
    state=reply(None,INTRO+'배출분율과 제거율을 각각 적용해 중복 계산을 피하는 과정을 보여주세요.')
    state=reply(state,FRACTIONS)
    assert [r['value'] for r in state['result']['metrics']]==pytest.approx([60,43.2,16.8])
    assert len(calculation_record(state['result'])[1])==3
