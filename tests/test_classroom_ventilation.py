import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports,respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.planning.classroom_ventilation import REF_CONVERSION
from clicomap.reporting.calculation_record import build as trace
from clicomap.reporting.model_implementation import method_for


REGIONS=[dict(code='27140',name='대구광역시 동구')]
INTRO='대구 동구입니다. 어린이집 세 곳의 급기 필터와 외기 공급 방식을 변경합니다. '
COMPARE=INTRO+'같은 공사비로 필터를 먼저 바꿀지 환기량을 늘릴지 건강 관련 지표로 검토해주세요.'
HIGH=INTRO+'미세먼지 높은 날에만 외기량을 줄이면 실내 CO₂가 어떻게 바뀌는지도 볼 수 있나요?'
SAMPLE=INTRO+'교실별 재실 기록과 외기 관측을 맞추려면 몇 분 단위 자료가 필요해요?'
BOUNDARY=INTRO+'실내 노출과 대기오염 배출을 다른 지표로 보고 싶어요.'
CLOCK='시설 이용자는 오전 9시부터 오후 4시까지 있습니다.'
ROOM='교실 체적 150m³. 기존 기계 외기량 300m³/h. 비여과 침기량 30m³/h.'
OPTIONS='새 급기 필터 PM2.5 제거율 80%. 환기 조정안 기계 외기량 450m³/h.'
PM_DATA=('초기 실내 PM2.5 15µg/m³. 보통 외기 PM2.5 50µg/m³. 기존 급기 필터 PM2.5 제거율 30%. '
         '침기 입자 통과율 80%. 실내 재순환 유효 CADR 0m³/h. PM2.5 침착률 0.3회/h. 실내 PM2.5 발생률 300µg/h.')
CO_START='초기 실내 CO₂ 500ppm. 외기 CO₂ 420ppm.'
CO_DATA=CO_START+' 총 실내 CO₂ 발생량 200L/h.'
CO_REF=CO_START+' 교실 재실 아동 20명. 교실 재실 성인 2명. Persily CO₂ 발생률 적용.'
HIGH_WINDOW='재실 시작 후 고농도 시작 2시간. 고농도 구간 길이 3시간. 고농도 때 기계 외기량 120m³/h.'
SAMPLING='환기 조정안 기계 외기량 450m³/h. 가장 짧은 제어·재실 변화 구간 10분. 에어코리아 시간별 자료 적용.'
POWER='기존 팬 소비전력 100W. 필터 교체안 팬 소비전력 150W. 소비단 전력 PM2.5 계수 0.1g/kWh.'


def walk(*questions,state=None,**opts):
    for q in questions:
        state=respond(state,q,{'regions':REGIONS},today='2026-11-22',**opts)
    return state


def check(state):
    r=validate_result(state['result'])
    assert method_for(r)=='classroom_ventilation'
    applied,steps,out=trace(r)
    assert applied and len(steps)==len(out) and (not r['metrics'] or len(steps)==len(r['metrics']))
    return r['document']['work'],steps,out


def test_filter_affects_supply_pm_and_does_not_remove_co2():
    start=walk(COMPARE,CLOCK,ROOM,OPTIONS)
    assert start['fields']['facilities']==3 and start['fields']['hours']==7
    assert start['fields']['occupied_window']=='09:00–16:00' and not start['result']['metrics']
    p=walk(PM_DATA,state=start)
    assert check(p)[0]['co']=={}
    state=walk(CO_DATA,state=p)
    work,steps,_=check(state)
    assert work['pm']['filter']['mean']==pytest.approx(12.17142857)
    assert work['pm']['vent']['mean']>work['pm']['base']['mean']
    assert work['co']['filter']==work['co']['base'] and work['co']['vent']['peak']<work['co']['base']['peak']
    assert '12.171429 × 7' in steps[0].expression
    assert '재실 PM2.5 구간 물질수지' in exports(state['result'])['html']


def test_chart_serializes_both_concentration_units(monkeypatch):
    import streamlit as st

    from clicomap.dashboard.worked_assessment import _classroom_chart

    rendered=[]
    monkeypatch.setattr(st,'altair_chart',lambda chart,**_:rendered.append(chart.to_dict()))
    state=walk(COMPARE,CLOCK,ROOM,OPTIONS,PM_DATA,CO_DATA)
    work=check(state)[0]
    for key,unit in (('pm','µg/m³'),('co','ppm')):
        _classroom_chart(work[key],unit)
    assert [spec['encoding']['y']['title'] for spec in rendered]==['µg/m³','ppm']
    assert all(len(spec['encoding']['tooltip'])==3 for spec in rendered)


def test_high_period_keeps_the_state_between_segments_and_honors_reference_scope():
    start=walk(HIGH,'재실 시간 7시간. '+ROOM,HIGH_WINDOW,CO_REF)
    work,steps,_=check(start)
    assert work['blocks']==((2.0,False),(3.0,True),(2.0,False))
    assert work['reference'] and work['emission']==pytest.approx((20*.0025+2*.0047)*REF_CONVERSION)
    reduced=work['co']['high']['rows']
    assert [z['flow'] for z in reduced]==[300,120,300] and reduced[1]['start']==reduced[0]['end']
    assert work['co']['high']['peak']>work['co']['base']['peak'] and '최고 증감' in steps[2].label
    assert work['pm']=={}
    day=walk('고농도인 날 재실 시간 내내 적용해 주세요.',state=start)
    assert check(day)[0]['blocks']==((7.,True),) and 'high_hours' not in day['fields']
    rejected=walk('재실 시작 후 고농도 시작 5시간. 고농도 구간 길이 3시간.',state=day)
    assert '재실 시간 안' in rejected['clarification']['prompt'] and rejected['result']==day['result']


def test_sampling_recommendation_preserves_hourly_outdoor_source():
    state=walk(SAMPLE,ROOM,SAMPLING)
    work,steps,out=check(state)
    assert work['sampled']=={'tau':18.75,'interval':2.5}
    assert steps[1].expression=='min(15, 10 ÷ 4, 18.75 ÷ 4) = 2.5 분'
    assert out[2].expression=='60 분' and '공개 참고' in {f.key:s for f,_,s in checklist(state,REGIONS)}['outside_minutes']
    changed=walk('외기 원자료 시간 간격 5분.',state=state)
    assert not changed['fields'].get('outside_hourly') and check(changed)[2][2].expression=='5 분'


def test_power_emissions_and_occupant_exposure_have_distinct_units_and_verified_revisions(monkeypatch):
    state=walk(BOUNDARY,CLOCK,ROOM,'새 급기 필터 PM2.5 제거율 80%. '+PM_DATA,POWER)
    work,_,out=check(state)
    assert [row.expression for row in out]==['132 µg·h/m³','0.35 kWh','0.035 g']
    assert work['energy']==pytest.approx({'base':.7,'filter':1.05})

    def approve(prompt,payload,schema,**opts):
        assert all(r['quote'] in payload['question'] for r in payload['source_inputs'])
        return {'input_ids':[r['id'] for r in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',approve)
    changed=walk('필터 교체안 팬 소비전력 90W.',state=state,use_llm=True,config=object())
    assert changed['interpreter']=='compatible_llm' and check(changed)[2][2].expression=='0.007 g'
    assert check(changed)[2][0].expression==out[0].expression
    rule=walk('어린이집 국가 유지기준도 보여줘.',state=changed)
    assert '35 µg/m³ 이하' in exports(rule['result'])['html']
