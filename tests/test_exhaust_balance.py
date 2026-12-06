from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.exhaust_balance import PUBLISHED, RELATIVE, VENTILATION
from portfolio_support import resources


FIRST = ('전남 나주시입니다. 계사 일부에 환기 덕트를 추가하고 배출가스를 처리하려 합니다. '
         '여름에 환기량이 두 배가 되면 농도가 낮아져도 배출 총량이 늘 수 있나요?')
CASE = '평창 산란계사 PM10 계절별 공개자료 보여줘'
PARTIAL = '계사 순농도를 30% 낮추면 배출 총량이 얼마나 바뀌나요?'


def ask(text,state=None,**options):
    catalogue=resources()
    catalogue['regions']=[*catalogue['regions'],dict(code='51760',name='강원특별자치도 평창군'),
                          dict(code='46170',name='전라남도 나주시'),dict(code='45180',name='전북특별자치도 정읍시')]
    return respond(state,text,catalogue,today='2026-11-12',**options)


def test_doubled_ventilation_uses_only_grounded_ai_inputs(monkeypatch):
    def grounded(_,payload,schema,**options):
        candidates=payload['source_inputs']
        assert [(row['key'],row['value']) for row in candidates]==[('flow_ratio',2)]
        assert all(row['quote'] in FIRST for row in candidates)
        return {'input_ids':[row['id'] for row in candidates]}

    monkeypatch.setattr(provider,'request_json',grounded)
    state=ask(FIRST,use_llm=True,config=object())
    assert applied_ai_inputs(state)==1
    result=state['result']
    validate_result(result)
    assert result['kind']=='exhaust_balance'
    assert result['document']['mode']=='relative' and result['document']['reference_region'] is None
    assert result['adapter_request']['fields']['flow_ratio']==2
    assert '50%' in result['summary'] and '가동시간이 달라지면' in result['summary']
    assert result['metrics'][0]['value']==50
    assert not any(metric['label']=='기간 총배출량' for metric in result['metrics'])


def test_partial_record_and_bare_replies_resolve_only_the_missing_field():
    first=ask(PARTIAL)
    assert first['pending_recheck']['keys']==['flow_ratio']
    assert first['result']['metrics']==[]
    inputs,equations,outputs=record(first['result'])
    assert [row.expression for row in inputs]==['기준의 70%','기준 대비 비율 입력 필요']
    assert equations[-1].expression=='0.7 × Q 비율 × T 비율 × 100'
    assert '환기량' in outputs[0].expression
    rows=checklist(first,[])
    assert [(spec.key,value,status) for spec,value,status in rows][:2]==[
        ('flow_ratio',None,'재확인 필요'),('concentration_ratio',.7,'사용자 입력')]
    assert to_question(rows,{'flow_ratio':1.5})=='환기량은 기준의 1.5배'
    flow=ask('1.5배요',first)
    assert flow['fields']['concentration_ratio']==.7 and flow['result']['metrics'][-1]['value']==105
    assert flow['pending_recheck']['keys']==['duration_ratio']
    duration=ask('기준의 80%요',flow)
    validate_result(duration['result'])
    _,equations,outputs=record(duration['result'])
    assert equations[-1].expression.startswith('0.7 × 1.5 × 0.8 × 100')
    assert duration['result']['metrics'][-1]['value']==84
    assert outputs[-1].expression=='기준의 84%'


def test_mixed_ambiguity_keeps_confirmed_values_and_prioritizes_pending_over_recent_edit():
    first=ask('계사 순농도는 기준의 70%, 환기량 1.5배, 가동시간은 기준의 80%일 때 총배출량 계산해줘.')
    waiting=ask('가동시간은 기준의 90%, 환기량은 2배 증가로 계산해줘.',first)
    assert waiting['pending_recheck']['keys']==['flow_ratio'] and waiting['fields']['duration_ratio']==.9
    updated=ask('1.3배',waiting)
    assert updated['fields']['flow_ratio']==1.3 and updated['fields']['duration_ratio']==.9
    assert updated['result']['metrics'][-1]['value']==81.9
    unclear=ask('1.4배',updated)
    assert unclear['result'] is None and unclear['fields']==updated['fields']


def test_reject_ambient_concentration_ranges_and_negated_same_runtime():
    for text in ('외기 농도 30% 감소로 적용해줘.','순농도 기준의 70% 이하에서 계산해줘.'):
        pending=ask(text,ask(FIRST))
        assert pending['pending_recheck']['keys']==['concentration_ratio']
        assert 'concentration_ratio' not in pending['fields']
    unchanged=ask('가동시간은 같지 않아요.',ask(FIRST))
    assert 'duration_ratio' not in unchanged['fields']


def test_zero_duration_keeps_rate_separate_and_does_not_require_flow_for_period_total():
    state=ask('계사 가동시간은 기준의 0%입니다. 총배출량이 얼마인지 계산해줘.')
    assert not state.get('pending_recheck')
    assert [(row['label'],row['value']) for row in state['result']['metrics']]==[('기간 총배출량',0.)]
    assert record(state['result'])[1][-1].expression.startswith('C 비율 × Q 비율 × 0 × 100')
    bare=ask('환기량은 기준의 0배, 계사 순농도는 기준의 70%일 때 시간당 배출률 계산해줘.')
    assert [(row['label'],row['value']) for row in bare['result']['metrics']]==[('시간당 배출률',0.)]


def test_unverified_provider_edit_does_not_replace_existing_ratios(monkeypatch):
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:{'input_ids':[]})
    original=ask(FIRST)
    rejected=ask('환기량은 기준의 1.4배입니다.',original,use_llm=True,config=object())
    assert rejected['result'] is None and rejected['fields']['flow_ratio']==2
    assert rejected['extraction']['interpreter']=='llm_rejected' and applied_ai_inputs(rejected)==0
    assert rejected['pending_recheck']['keys']==['flow_ratio']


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
