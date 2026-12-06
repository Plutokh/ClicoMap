import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.data_access.indoor_schedule import load_indoor_schedule
from clicomap.planning.community_air import above
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS=[dict(code='41410',name='경기도 군포시')]
INTRO='경기 군포시입니다. 경로당 여러 곳에 정화설비와 창호 개선을 검토합니다. '
FIRST=INTRO+'공급업체가 제시한 CADR이 같고 전력은 다를 때 어떤 조건에서 효율 차이가 나나요?'
ENERGY='A안 유효 CADR 5m³/min. A안 소비전력 50W. B안 소비전력 25W. 하루 이용 시간 6시간. 전력량 요율 200원/kWh.'
ROOM=('실내 체적 100m³. 초기 실내 PM2.5 20µg/m³. 외기 PM2.5 50µg/m³. 평상시 실내 PM2.5 발생률 300µg/h. '
      '실내 PM2.5 침착률 0.2회/h. A안 외기교환율 0.5회/h. A안 외기입자 통과율 80%. 창호 조건 동일.')
SOURCES='실외 유입과 실내 발생을 구분해주세요.'
DELAY='필터 교체를 두 달 늦추면 이용시간 평균 노출이 어느 정도 늘 수 있어요?'
AGED='지연 필터 유효 CADR 120m³/h. 고농도 판정 기준 15µg/m³. 같은 조건으로 계산할 이용일 40일.'
EVENTS='실내에서 먼지를 만드는 청소나 조리 시간도 측정에 따로 표시해야 하나요?'
PERIODS=('청소 시작까지 60분, 청소 지속시간 60분, 청소 추가 PM2.5 발생률 6000µg/h. '
         '조리 시작까지 1.5시간, 조리 지속시간 1시간, 조리 추가 PM2.5 발생률 3000µg/h.')
JOINT='실내 평균, 고농도 시간, 필터 비용을 함께 보여주세요.'
COST='CA-7000WS의 한국소비자원 필터 비용 적용.'


def walk(*questions,state=None,with_reference=True,**opts):
    resources=dict(regions=REGIONS)
    if with_reference:
        resources['indoor']=load_indoor_schedule()
    for q in questions:
        state=respond(state,q,resources,today='2026-11-23',**opts)
    return state


def proof(state):
    r=validate_result(state['result'])
    assert method_for(r)=='community_air'
    inputs,steps,outputs=build(r)
    assert inputs and len(steps)==len(outputs)
    if r['metrics']:
        assert all(a.expression.endswith(b.expression) for a,b in zip(steps,outputs))
    return r['document']['work'],steps


def test_equal_cadr_and_different_power_keep_same_concentration_at_same_window():
    s=walk(FIRST,ENERGY,ROOM,SOURCES,with_reference=False)
    data,_=proof(s)
    assert data['arms']['a']==data['arms']['b']
    assert data['energy']['a']['efficiency']==6000
    assert data['energy']['b']['efficiency']==12000
    assert [x['value'] for x in s['result']['metrics']]==pytest.approx([5.16191866,.7742878,.9009009],abs=2e-5)
    assert sum(data['arms']['a']['contribution'].values())==data['arms']['a']['integral']
    s=walk('B안 외기교환율 0.2회/h. B안 외기입자 통과율 65%.',state=s)
    assert proof(s)[0]['arms']['b']['mean']<data['arms']['a']['mean']


def test_filter_delay_is_conditional_and_uses_exact_concentration_crossing():
    latest=walk(FIRST,ENERGY,ROOM,DELAY)
    assert latest['fields']['delay_months']==2 and 'aged' not in latest['fields']
    assert latest['clarification']['field']=='aged'
    done=walk(AGED,state=latest)
    w,steps=proof(done)
    assert w['arms']['a']['cadr']==300 and w['arms']['b']['cadr']==120
    assert w['arms']['a']['air']==w['arms']['b']['air']
    assert done['result']['metrics'][0]['value']==pytest.approx(5.9606688)
    assert done['result']['metrics'][1]['value']==pytest.approx(1430.56051)
    assert '× 40' in steps[1].expression
    assert above(0,10,1,0,10,4)==pytest.approx(6)
    assert above(20,0.13475894,0,1,5,10)==pytest.approx(0.69314718)


def test_overlap_and_public_cost_have_three_relevant_first_screen_metrics():
    s=walk(FIRST,ENERGY,ROOM,EVENTS,PERIODS,JOINT,'고농도 판정 기준 15µg/m³.',COST)
    w,steps=proof(s)
    assert w['arms']['b']['rows'][2]['active']==['청소','조리']
    assert w['arms']['b']['rows'][2]['source_force']==93
    assert w['arms']['b']['mean']==pytest.approx(10.89116)
    assert w['arms']['b']['high']==pytest.approx(1.462204)
    assert s['result']['metrics'][2]['value']==110000
    assert 'CA-7000WS' in steps[2].expression
    saved=walk('필터 1회 교체비 5만원. 평가 기간 필터 교체 횟수 3회.',state=s,with_reference=False)
    assert saved['result']['metrics'][2]['value']==150000
    assert '공표 장비·필터 비용' in exports(s['result'])['html']


def test_invalid_overlapping_overrun_and_conflicting_equal_conditions_are_atomic():
    s=walk(FIRST,ENERGY,ROOM)
    out=walk('청소 시작까지 5시간. 청소 지속시간 2시간. 청소 추가 PM2.5 발생률 600µg/h.',state=s)
    assert out['result']['seal']==s['result']['seal']
    assert '이용 시간 안' in out['messages'][-1]['content']
    out=walk('CADR 동일. A안 유효 CADR 200m³/h. B안 유효 CADR 300m³/h.',state=s)
    assert out['result']['seal']==s['result']['seal']


def test_monitoring_question_retains_own_scope_instead_of_old_energy():
    s=walk(FIRST,ENERGY,SOURCES)
    assert not s['result']['metrics'] and '외기 유입' in s['messages'][-1]['content']
    s=walk(ROOM,EVENTS,state=s)
    assert '센서 시각' in s['messages'][-1]['content']
    assert '청소·조리 관측 기록' in s['result']['tables']
