import json

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'44825','name':'충청남도 태안군'}]
OPENING = ('충남 태안군입니다. 겨울에 석탄발전 호기 한 대의 낮 시간 출력을 줄이려 합니다. '
           '감소분을 다른 지역 LNG 발전으로 전량 메우면 전국 NOx와 SOx는 어떻게 달라져요?')
ENERGY = '감발 출력 150MW, 감발 합계 4시간입니다. 같은 시간대의 송전단 기준입니다.'
LOCAL = '석탄 NOx 직접 감축 30kg, 석탄 SOx 직접 감축 60kg.'
PROXY = '서인천 복합 7CC 2025년 1월 원단위를 대용값으로 적용해 주세요.'
SOX = 'LNG SOx 배출계수 0.02g/kWh입니다.'


def ask(text, state=None, **options):
    return respond(state,text,{'regions':REGIONS},today='2026-12-02',**options)


def partial():
    return ask(PROXY,ask(LOCAL,ask(ENERGY,ask(OPENING))))


def test_replacement_scope_uses_original_case_and_source_backed_partial_calculation():
    state = ask(OPENING)
    assert state['fields']['replacement_share']==100 and state['fields']['replacement_fuel']=='LNG'
    assert state['pending_recheck']['keys']==['replacement_mwh']
    state = partial()
    doc = state['result']['document']
    nox,sox = doc['replacement_rows']
    assert nox['added_kg']==pytest.approx(600*1600/24249)
    assert nox['net_kg']==pytest.approx(30-600*1600/24249)
    assert sox['added_kg'] is None and sox['net_kg'] is None
    assert state['pending_recheck']['keys']==['factor_SOx']
    assert '전국 직접 배출은 NOx' in state['result']['summary'] and '증가' in state['result']['summary']
    typed = {field.key:(value,status) for field,value,status in checklist(state,REGIONS)}
    assert typed['factor_NOx'][0]==pytest.approx(1600/24249)
    assert typed['factor_SOx']==(None,'재확인 필요')


def test_one_more_factor_keeps_source_and_local_values_and_brings_both_results():
    state = ask(SOX,partial())
    nox,sox = state['result']['document']['replacement_rows']
    assert nox['net_kg']<0 and sox['net_kg']==48
    assert not state.get('pending_recheck')
    assert method_for(state['result'])=='power_replacement'
    inputs,equations,outputs = build(state['result'])
    assert any('(1,600 ÷ 24,249)' in row.expression for row in equations)
    assert any(row.label=='SOx 전국 순감축' and row.expression=='48 kg' for row in outputs)
    assert validate_result(json.loads(exports(state['result'])['json']))==state['result']


def test_partial_replacement_waits_for_remaining_energy_and_fuel_switch_invalidates_factors():
    state = ask('대체 발전 비율 50%로 바꿔주세요.',ask(SOX,partial()))
    assert '300MWh' in state['clarification']['prompt']
    assert not state['result']['metrics']
    state = ask('나머지는 수요 절감으로 충당합니다.',state)
    nox,sox = state['result']['document']['replacement_rows']
    assert nox['net_kg']==pytest.approx(30-300*1600/24249)
    assert sox['net_kg']==54
    state = ask('대체 발전원 태양광입니다.',state)
    assert 'replacement_proxy' not in state['fields'] and 'factor_SOx' not in state['fields']
    assert not state['result']['metrics']


def test_checklist_edits_and_provider_keep_quantities_in_their_units(monkeypatch):
    def accepted(_prompt,payload,_schema,**_kwargs):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accepted)
    state = ask(OPENING,use_llm=True,config={})
    typed = to_question(checklist(state,REGIONS),{'replacement_mwh':600})
    state = ask(typed,state,use_llm=True,config={})
    assert state['extraction']['applied_fields']=={'replacement_mwh':600}
    assert state['pending_recheck']['keys']==['replacement_meter']
    state = ask('같은 시간대의 송전단 기준입니다.',state,use_llm=True,config={})
    assert state['fields']['replacement_meter'] is True
    assert state['fields']['replacement_mwh']==600


def test_replacing_energy_basis_recomputes_and_conflicting_inputs_are_held():
    state = ask(SOX,partial())
    state = ask('감발 전력량 0.5GWh로 고쳐주세요.',state)
    assert state['fields']['replacement_mwh']==500 and 'replacement_mw' not in state['fields']
    assert set(state['pending_recheck']['keys'])=={'local_NOx','local_SOx'}
    assert not state['result']['metrics'] and state['fields']['local_SOx']==60
    state = ask('이전 석탄 직접 감축량을 그대로 적용합니다.',state)
    assert state['result']['document']['replacement_rows'][1]['net_kg']==50
    conflict = ask('감발 전력량 500MWh, 감발 출력 150MW, 감발 합계 4시간.',state)
    assert conflict['result']==state['result'] and '둘 중 하나' in conflict['clarification']['prompt']


def test_real_dispatch_evidence_does_not_invent_hourly_plant_output():
    state = ask('충남 태안군에서 겨울에 석탄발전 출력을 줄이려 합니다. 호기 가동기록과 전력계통 자료에서 같은 시간의 대체 발전을 확인할 수 있나요?')
    assert state['fields']['replacement_review'] is True
    assert '양쪽 호기 실적과 급전 기록' in state['result']['summary']
    assert not state['result']['metrics']


def test_national_target_is_not_assigned_to_local_reduction_and_proxy_can_be_removed():
    state = ask(SOX,partial())
    target = ask('전국 NOx 직접 감축 50kg이 목표예요.',state)
    assert target['fields'].get('local_NOx',30)==30
    cleared = ask('공개 대용값을 사용하지 말아주세요.',state)
    assert 'replacement_proxy' not in cleared['fields']
    assert {row['label'] for row in cleared['result']['metrics']}=={'SOx 전국 순감축'}


def test_one_window_and_repeated_hours_have_different_energy_basis():
    start = ask(OPENING)
    one = ask('150MW를 4시간 동안 줄여요. 같은 시간대의 송전단 기준입니다.',start)
    assert one['result']['document']['replacement_proof'][0]['value']==600
    repeated = ask('평일마다 150MW를 4시간 동안 줄여요.',one)
    assert repeated['fields']['replacement_mw']==150
    assert 'replacement_hours' not in repeated['fields']
    assert repeated['pending_recheck']['keys']==['replacement_hours']


def test_short_replies_bind_only_to_one_pending_condition():
    state = ask('600MWh에요.',ask(OPENING))
    assert state['fields']['replacement_mwh']==600 and state['pending_recheck']['keys']==['replacement_meter']
    state = ask('네.',state)
    assert state['fields']['replacement_meter'] is True
    state = ask('20g/MWh입니다.',partial())
    assert state['fields']['factor_SOx']==.02 and state['result']['document']['replacement_rows'][1]['net_kg']==48
