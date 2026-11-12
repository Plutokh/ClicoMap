from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.exhaust_balance import PUBLISHED, RELATIVE, VENTILATION
from portfolio_support import resources


FIRST = ('전남 나주시입니다. 계사 일부에 환기 덕트를 추가하고 배출가스를 처리하려 합니다. '
         '여름에 환기량이 두 배가 되면 농도가 낮아져도 배출 총량이 늘 수 있나요?')
CASE = '평창 산란계사 PM10 계절별 공개자료 보여줘'


def ask(text,state=None):
    catalogue=resources()
    catalogue['regions']=[*catalogue['regions'],dict(code='51760',name='강원특별자치도 평창군'),
                          dict(code='46170',name='전라남도 나주시'),dict(code='45180',name='전북특별자치도 정읍시')]
    return respond(state,text,catalogue,today='2026-11-12',use_llm=True,config=object())


def test_doubled_ventilation_answers_the_real_question_before_llm(monkeypatch):
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:pytest.fail('this scenario is decided from the input ratios'))
    state=ask(FIRST)
    result=state['result']
    validate_result(result)
    assert result['kind']=='exhaust_balance'
    assert result['document']['mode']=='relative' and result['document']['reference_region'] is None
    assert result['adapter_request']['fields']['flow_ratio']==2
    assert '50%' in result['summary'] and '가동시간이 달라지면' in result['summary']
    assert result['metrics'][0]['value']==50
    assert not any(metric['label']=='기간 총배출량' for metric in result['metrics'])


def test_rate_and_total_change_separately_on_followups():
    first=ask(FIRST)
    rate=ask('순농도 30% 감소로 봐줘',first)
    assert [m['value'] for m in rate['result']['metrics']]==[50,140]
    total=ask('가동시간 20% 감소도 적용해줘',rate)
    assert [m['value'] for m in total['result']['metrics']]==[62.5,140,112]
    assert '기간 총배출량은 기준의 112%' in total['result']['summary']
    assert total['result']['tables'][RELATIVE][-1]['기준 대비 (%)']==112
    assert len(total['history'])==2
    half=ask('순농도는 기준의 50%, 가동시간은 같아요.',total)
    assert [m['value'] for m in half['result']['metrics']]==[50,100,100]


def test_ambiguous_multiplier_holds_the_previous_rate():
    state=ask('환기량 2배 증가로 계산해줘',ask(FIRST))
    assert not state['result']
    assert '기준의 몇 배' in state['clarification']['prompt']
    assert state['fields']['flow_ratio']==2
    waiting=ask('순농도 30% 감소로 봐줘',state)
    assert waiting['result'] is None and waiting['fields']['concentration_ratio']==.7
    updated=ask('환기량은 기준의 3배로 할게요.',state)
    assert updated['result']['metrics'][0]['value']==33.33333333


def test_published_case_distinguishes_concentration_derived_factor_and_raw_flow():
    result=ask(CASE)['result']
    validate_result(result)
    assert result['document']['reference_region']=='51760'
    assert [row['농도'] for row in result['tables'][PUBLISHED]]==[332.1,391.6,346.4,223.7]
    assert [row['배출계수'] for row in result['tables'][PUBLISHED]]==[.025,.006,.016,.062]
    assert [metric['value'] for metric in result['metrics']]==[-42.88,933.33]
    assert result['tables'][VENTILATION][-1]['첫째(cfm)']=='121.600'
    report=exports(result)
    assert all(word in report['html'] for word in ('PMC12715440','연율','121.600','순배출'))
    damaged=deepcopy(result)
    damaged['tables'][PUBLISHED][-1]['배출계수']=.006
    with pytest.raises(ValueError,match='일치하지 않습니다'):
        validate_result(damaged)


def test_cases_and_location_or_date_limits_are_explicit():
    start=ask(CASE)
    new=ask('PM2.5로 겨울과 봄을 비교해줘',start)
    assert '50.4 → 62.8' in new['result']['summary']
    assert '0.0011 → 0.0027' in new['result']['summary']
    for prompt in ('2025년 계사 관측을 보여줘','전북 정읍시 계사 관측을 보여줘','나주 그 지역 계사 실측도 보여줘'):
        no_case=ask(prompt,new)
        assert no_case['result'] is None
        assert '평창의 2021~2022년' in no_case['clarification']['prompt']


def test_absolute_stack_inputs_keep_the_existing_result():
    result=ask('공장 집진기 교체 전후 먼지가 18에서 7mg/㎥가 됐어요. 전후 유량도 달라요. 연간 감축량은 어떻게 구하죠?')
    assert result['route']=='stack_mass'
