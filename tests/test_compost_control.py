from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.compost_control_intake import extract
from clicomap.dashboard.policy_workbench import context_facts
from clicomap.planning.compost_control import assess
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports


# Use the same legacy administrative code as the application's regional join.
REGIONS = {'regions':[{'name':'전라북도 김제시','code':'45210'}]}
TOPIC = '전북 김제시입니다. 공동 퇴비장을 밀폐하고 세정 설비를 달지 검토 중입니다. '
PERFORMANCE = TOPIC+'건조 퇴비량 1톤당 NH3 감축과 톤당 비용을 볼 수 있나요?'
COST = TOPIC+'폐수 처리비가 늘어나면 설치비만 본 결과가 어떻게 바뀌나요?'
EVIDENCE = TOPIC+'퇴비 수분이 다른 시기의 농도 측정을 직접 비교할 수 있는지 설명해주세요.'
INCIDENCE = TOPIC+'처리장 운영비와 농가에서 피한 비용을 구분해주세요.'
MASS = '퇴비는 월 300톤 정도 처리합니다.'
FINISHED = '완성 퇴비의 습중량입니다.'
MOISTURE = '완성 퇴비 수분율은 60%입니다.'
DUCT = ('세정탑 유입 NH3 농도 20mg/m³, 세정탑 유출 NH3 농도 5mg/m³, 세정탑 유입 풍량 10000m³/시간, '
        '세정탑 유출 풍량 11000m³/시간, 월 대표 가동시간 200시간/월.')
PAIR = '세정탑 유입·유출 동시 측정, 같은 기체 기준입니다.'
REPRESENTATIVE = '같은 시료 조건이 월 가동을 대표합니다.'
FINANCE = ('월 환산 설치비 250만원/월, 기타 월 운영비 100만원/월, '
           '월 폐수량 30m³/월, 기준 폐수 처리단가 55000원/m³.')
FACILITY = '시설 포집률 80%. 기준은 무처리이고 발생량과 미포집 배출이 같습니다.'
SAMPLES = ('이전 퇴비 수분율 55%, 이후 퇴비 수분율 70%, 이전 NH3 농도 20mg/m³, '
           '이후 NH3 농도 14mg/m³, 이전 풍량 10000m³/시간, 이후 풍량 17000m³/시간.')


def send(*texts, config=None):
    state = None
    for text in texts:
        state = respond(state,text,REGIONS,today='2026-11-23',use_llm=config is not None,config=config)
    return state


@pytest.mark.parametrize(('question','mode','pending'), [
    (PERFORMANCE,'performance','mass'),(COST,'wastewater','capital_month'),
    (EVIDENCE,'evidence','a_w'),(INCIDENCE,'incidence','water'),
])
def test_corpus_starts_specific_path(question, mode, pending):
    state = send(question)
    assert state['route']=='compost_control'
    assert state['fields']['mode']==mode and state['fields']['region']=='45210'
    assert state['clarification']['field']==pending


def test_partially_qualified_300_tonnes_holds_denominator():
    state = send(PERFORMANCE,MASS)
    assert state['fields']['mass']==300
    assert state['clarification']['field']=='material'
    assert state['result']['document']['trace']['dry_t'] is None
    state = send(PERFORMANCE,MASS,'원료 반입량의 습중량입니다.',MOISTURE)
    assert state['fields']['material']=='raw'
    assert state['clarification']['field']=='mass'
    assert state['result']['document']['trace']['dry_t'] is None
    state = send(PERFORMANCE,'완성 퇴비 생산량 120톤/월, 건조중량 기준입니다.')
    assert state['result']['document']['trace']['dry_t']==120


def test_duct_calculates_each_flow_then_requires_month_representativeness():
    states = (
        (send(PERFORMANCE,MASS,FINISHED,MOISTURE,DUCT), 'in_g_h',200),
        (send(PERFORMANCE,MASS,FINISHED,MOISTURE,DUCT,PAIR), 'removed_g_h',145),
        (send(PERFORMANCE,MASS,FINISHED,MOISTURE,DUCT,PAIR,REPRESENTATIVE), 'duct_kg',29),
    )
    for (state, key, expected),hold in zip(states,('removed_g_h','duct_kg','facility_kg'),strict=True):
        duct = state['result']['document']['trace']['duct']
        assert duct[key]==expected and hold not in duct
    state = send(PERFORMANCE,MASS,FINISHED,MOISTURE,DUCT,PAIR,REPRESENTATIVE,FINANCE)
    result = state['result']
    trace = result['document']['trace']
    assert trace['dry_t']==120 and trace['per_dry_t']['duct_kg']==pytest.approx(29/120)
    assert trace['per_dry_t']['facility']==pytest.approx(5150000/120)
    assert '300 × (1 − 60/100) = 120 톤/월' in [step.expression for step in record(result)[1]]
    assert '29 kg/월 · 완성 퇴비 건조량 120 톤/월' in [step.expression for step in record(result)[0]]
    assert len(exports(result))==3
    assert context_facts(state,REGIONS['regions'])


def test_facility_requires_capture_and_same_generation_bypass_scope():
    state = send(PERFORMANCE,MASS,FINISHED,MOISTURE,DUCT,PAIR,REPRESENTATIVE,FINANCE,'시설 포집률 80%.')
    assert 'facility_kg' not in state['result']['document']['trace']['duct']
    state = send(PERFORMANCE,MASS,FINISHED,MOISTURE,DUCT,PAIR,REPRESENTATIVE,FINANCE,FACILITY)
    duct = state['result']['document']['trace']['duct']
    assert (duct['before_kg'],duct['bypass_kg'],duct['after_kg'],duct['facility_kg']) == (50,10,21,29)
    state = send(PERFORMANCE,MASS,FINISHED,MOISTURE,DUCT,PAIR,REPRESENTATIVE,FINANCE,FACILITY,'미포집 배출이 바뀌었습니다.')
    assert 'facility_kg' not in state['result']['document']['trace']['duct']
    assert state['result']['document']['trace']['duct']['duct_kg']==29


def test_changing_wastewater_never_changes_capital_or_baseline_rate():
    state = send(COST,FINANCE,'변경 폐수 처리단가 75000원/m³.',
                 '변경 폐수 처리단가를 5000원/m³ 낮춰줘.')
    assert state['fields']['rate']==55000 and state['fields']['new_rate']==70000
    cost = state['result']['document']['trace']['cost']
    assert cost['capital']==2500000
    assert (cost['wastewater_delta'],cost['facility'],cost['new_facility']) == (450000,5150000,5600000)
    frozen = deepcopy(state['result'])
    applied,equations,outputs = record(state['result'])
    assert applied[1].expression == '기준 30 m³/월 × 55,000 원/m³ · 변경 30 m³/월 × 70,000 원/m³'
    assert applied[2].expression == '환산 설치비 2,500,000 원/월 · 운영비 2,650,000 원/월'
    assert equations[1].expression == '2,100,000 − 1,650,000 = 450,000 원/월'
    assert outputs[1].expression == '450,000 원/월'
    assert state['result']==frozen
    validate_result(state['result'])


def test_budget_formula_and_payer_ledger_are_independent():
    finance = '총 설치비 3억원, 설비 수명 10년, 실질 할인율 0%.'
    expense = '처리장 월 총운영비 265만원/월, 농가 기준 월 처리비 350만원/월, 농가 변경 월 처리비 150만원/월.'
    state = send(INCIDENCE,finance,expense)
    cost = state['result']['document']['trace']['cost']
    assert cost['capital']==2500000
    assert cost['operating']==2650000 and cost['farm_avoided']==2000000 and cost['facility']==5150000
    assert '3,500,000 − 1,500,000 = 2,000,000 원/월' in [row.expression for row in record(state['result'])[1]]
    state = send(INCIDENCE,finance,expense,'농가 월 회피비용 180만원/월.')
    assert 'farm_before' not in state['fields']
    assert state['result']['document']['trace']['cost']['facility']==5150000
    assert state['result']['document']['trace']['cost']['farm_avoided']==1800000


def test_each_moisture_period_is_kept_and_comparison_reopens_when_matched():
    same = '두 시기는 같은 측정 위치·방법, 같은 부숙 단계입니다.'
    state = send(EVIDENCE,SAMPLES,same)
    work = state['result']['document']['trace']['evidence']
    assert work['water_gap']==15 and work['a_g_h']==200 and work['b_g_h']==238
    assert 'matched_rate_gap' not in work
    assert '측정 위치' in state['result']['inputs'][-1]['value']
    state = send(EVIDENCE,SAMPLES,same,'이후 퇴비 수분율 55%.')
    assert state['result']['document']['trace']['evidence']['matched_rate_gap']==38
    initial = send(EVIDENCE)['result']
    assert not initial['metrics'] and len(exports(initial))==3


@pytest.mark.parametrize('question',[COST,EVIDENCE,INCIDENCE])
def test_pending_calculation_has_scope_and_next_input_in_first_record(question):
    result = send(question)['result']
    inputs,equations,outputs = record(result)
    assert inputs[0].expression == result['title']
    assert equations[0].label == '수치 계산 보류'
    assert outputs[0].expression == result['adapter_request']['pending']


def test_range_unit_and_provider_rejection_keep_last_result(monkeypatch):
    assert 'rate' not in extract('기준 폐수 처리단가 50000원/월.',None,{'mode':'wastewater'})
    assert 'rate' not in extract('변경 폐수 처리단가 75000원/m³.',None,{'mode':'wastewater'})
    with pytest.raises(ValueError):
        assess(dict(mode='performance',capture=0))
    def fake(prompt,payload,schema,**kwargs):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[] if '80000' in payload['question'] else [row['id'] for row in payload['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',fake)
    config=object()
    state = send(COST,FINANCE,'변경 폐수 처리단가 75000원/m³.',config=config)
    assert state['interpreter']=='compatible_llm'
    rejected = respond(state,'변경 폐수 처리단가 80000원/m³.',REGIONS,
                       today='2026-11-23',use_llm=True,config=config)
    assert rejected['interpreter']=='llm_rejected' and not rejected['extraction']['applied_fields']
    assert rejected['fields']==state['fields'] and rejected['result']==state['result']
    forged = deepcopy(state['result'])
    forged['metrics'][0]['value'] = 0
    with pytest.raises(ValueError):
        validate_result(forged)
