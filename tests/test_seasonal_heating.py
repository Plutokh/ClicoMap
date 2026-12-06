import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS=[dict(code='28245',name='인천광역시 계양구')]
INTRO='인천 계양구입니다. 체육관이 방학과 학기 중에 다른 시간으로 난방합니다. '
COMPARE=INTRO+'방학에 기존 보일러를 유지하고 학기 중만 저녹스 보일러를 쓰면 어느 정도 줄어요?'
ONE='보일러 두 대 중 하나만 교체합니다.'
SCHEDULE=('학기 난방일 120일. 학기 하루 난방시간 5시간. 방학 난방일 30일. 방학 하루 난방시간 4시간. '
          '학기 신형 보일러 공급열 비중 70%.')
HEAT=('유효 열손실률 4kW/℃. 학기 실내 설정온도 20℃. 학기 평균 외기온도 5℃. '
      '방학 실내 설정온도 16℃. 방학 평균 외기온도 0℃. 신형 보일러 1대 가용출력 45kW.')
GAS=('총발열량 기준, 기존 보일러 열효율 80%, 신형 보일러 열효율 90%, 공개 도시가스 발열량 적용. '
     '기존 보일러 출구 NOx 계수 2.5g/Nm³. 신형 보일러 출구 NOx 계수 0.6g/Nm³.')
EXTRA='야간 개방을 주 2회 추가하면 절감량과 공공요금은 얼마나 바뀌나요?'
NIGHT=('야간 개방 적용 주 20주. 야간 1회 난방시간 2시간. 야간 평균 난방부하 50kW. '
       '야간 신형 보일러 공급열 비중 60%. 2025년 9월 인천 업무난방 요율 적용.')
BILL='열량계가 없고 도시가스 고지서만 있을 때 추가로 어떤 자료가 필요해요?'
DRIVERS='사용 시간과 실내온도 조건이 결과를 바꾼 이유를 보여주세요.'


def walk(*questions,state=None,**opts):
    for q in questions:
        state=respond(state,q,{'regions':REGIONS},today='2026-11-23',**opts)
    return state


def proof(state):
    r=validate_result(state['result'])
    assert method_for(r)=='seasonal_heating'
    inputs,steps,outputs=build(r)
    assert inputs and len(steps)==len(outputs)
    if r['metrics']:
        assert all(a.expression.endswith(b.expression) for a,b in zip(steps,outputs))
    return r['document']['work'],steps


def test_partial_replacement_matches_useful_heat_and_requires_explicit_share():
    start=walk(COMPARE,ONE)
    assert start['fields']['replaced']==1 and start['fields']['units']==2
    assert start['fields']['break_share']==0 and 'share' not in start['fields']
    s=walk(SCHEDULE,HEAT,GAS,state=start)
    w,steps=proof(s)
    assert w['totals']['base']==196560 and w['totals']['old']+w['totals']['new']==183960
    assert w['profiles']['break']['new']==0
    assert s['result']['metrics'][1]['value']==pytest.approx(5.22295082)
    assert '196,560 − 183,960' in steps[0].expression
    assert 'NOx 계수와 적용 연료' in exports(s['result'])['html']


def test_additional_night_opening_can_raise_fuel_but_keep_annual_nox_reduction():
    s=walk(COMPARE,ONE,SCHEDULE,HEAT,GAS,EXTRA)
    assert s['fields']['night_weekly']==2 and s['clarification']['field']=='night_weeks'
    s=walk(NIGHT,state=s)
    w,steps=proof(s)
    assert w['profiles']['night']['hours']==80 and w['totals']['night_new']==9600
    assert s['result']['metrics'][0]['value']==-4200
    assert s['result']['metrics'][1]['value']==pytest.approx(-93609.18)
    assert '183,960 + 16,800' in steps[0].expression
    reduced=walk('야간 개방 주당 횟수 1회.',state=s)
    assert reduced['result']['metrics'][0]['value']==4200
    assert {spec.key:origin for spec,_,origin in checklist(s,REGIONS)}['price'].startswith('공개 참고')


def test_billing_divides_the_same_meter_and_does_not_infer_useful_heat():
    s=walk(INTRO+BILL,'해당 기간 고지서 사용열량 80GJ.')
    assert s['clarification']['field']=='other'
    assert not s['result']['metrics']
    s=walk('같은 기간 비난방 연료열량 28GJ.',state=s)
    assert proof(s)[0]['billing_heat']==52000
    assert '80,000 − 28,000 = 52,000 MJ' in proof(s)[1][0].expression
    assert '공급된 유효열' in exports(s['result'])['html']


def test_generic_school_heating_request_does_not_assume_a_boiler():
    state=walk('충주시에서 20년 된 학교 난방시설을 교체할 때 방학엔 사람이 적다는 점을 반영해 주세요.')
    assert state.get('route')!='seasonal_heating'


def test_temperature_and_calendar_decomposition_and_capacity_hold():
    s=walk(COMPARE,ONE,SCHEDULE,HEAT,DRIVERS)
    assert [x['value'] for x in s['result']['metrics']]==[-28800,480,-28320]
    held=walk('신형 보일러 1대 가용출력 30kW.',state=s)
    assert held['result']['seal']==s['result']['seal']
    assert '가용출력을 넘습니다' in held['messages'][-1]['content']
    assert held['fields']['new_output']==45


def test_new_references_are_labelled_and_groq_rejection_is_atomic(monkeypatch):
    state=walk(COMPARE,ONE,'별표 10 기존 NOx 계수 적용. 공개 체육시설 계약비 보여줘.')
    assert proof(state)[0]['fields']['old_ef']==3.70
    assert state['result']['tables']['공공 체육시설 비용 사례'][0]['금액(원)']==16_781_820
    assert '공공 체육시설 비용 사례' in exports(state['result'])['html']

    def reject(*args,**options):
        raise provider.ProviderError('schema_mismatch')

    monkeypatch.setattr(provider,'request_json',reject)
    held=walk('기존 보일러 출구 NOx 계수 2.5g/Nm³.',state=state,use_llm=True,config=object())
    assert held['interpreter']=='llm_rejected' and held['fields']==state['fields']
    assert held['result']['seal']==state['result']['seal']
