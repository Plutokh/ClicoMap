import json

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'44825','name':'충청남도 태안군'}]
OPENING = ('충남 태안군입니다. 겨울에 석탄발전 호기 한 대의 낮 시간 출력을 줄이려 합니다. '
           '평일 낮에 150MW만 덜 발전하는 안과 해당 호기를 하루 멈추는 안을 비교해주세요.')
DUST = '황사 날은 별도로 표시해주세요.'
HOURS = '태안 3호기 정상 평균출력 500MW, 최소 안정출력 350MW, 출력 제한 합계시간 64시간입니다.'
NOX = '정상 NOx 배출 12kg/h, 저부하 NOx 배출 8kg/h, 재가동 추가 NOx 배출 20kg입니다.'
SOX = '정상 SOx 배출 6kg/h, 저부하 SOx 배출 4.5kg/h, 재가동 추가 SOx 배출 6kg입니다.'
DATE = '2025년 1월, 기상청 홍성 177 황사 목측을 참고로 표시해 주세요.'


def ask(text,state=None,**kwargs):
    return respond(state,text,{'regions':REGIONS},today='2026-12-02',**kwargs)


def complete():
    return ask(SOX,ask(NOX,ask(HOURS,ask(OPENING))))


def test_dust_only_followup_reaches_existing_draft_and_still_needs_operating_conditions():
    state = ask(OPENING)
    assert state['fields']['intent']=='power_operation'
    assert state['fields']['op_cut_mw']==150 and state['fields']['op_stop_h']==24
    state = ask(DUST,state)
    assert state['fields']['region']=='충청남도 태안군' and state['fields']['op_dust']
    assert state['fields']['op_cut_mw']==150 and state['result']['document']['operation_dust']['pending']=='op_period'


def test_phase_formulas_and_weather_overlay_match_report():
    state = complete()
    direct = state['result']
    work = direct['document']['operation_work']
    assert (work['part_mwh'],work['stop_mwh'],work['equal_hours'])==(9600,12000,80)
    assert [(r['part_kg'],r['stop_kg']) for r in work['rows']]==[(256,268),(96,138)]
    state = ask(DATE,ask(DUST,state))
    observed = state['result']
    assert observed['metrics']==direct['metrics']
    assert observed['document']['operation_dust']['dates']==['2025-01-27']
    assert observed['tables']['황사 목측일 별도 표시'][0]['관측']=='기상청 홍성 177'
    assert validate_result(json.loads(exports(observed)['json']))==observed
    assert method_for(observed)=='power_operation'
    applied,equations,outputs = build(observed)
    assert any(r.expression=='12 × 24 − 20 = 268 kg' for r in equations)
    assert any(r.expression=='268 kg' for r in outputs)


def test_change_hours_only_reaches_equal_energy_with_both_pollutants():
    state = ask('출력 제한 합계시간 80시간으로 바꿔주세요.',complete())
    work = state['result']['document']['operation_work']
    assert work['part_mwh']==work['stop_mwh']==12000
    assert [(r['part_kg'],r['stop_kg']) for r in work['rows']]==[(320,268),(120,138)]
    assert not state.get('pending_recheck')


def test_infeasible_plant_floor_and_changed_load_do_not_use_other_load_rates():
    state = ask('최소 안정출력 400MW로 바꿔주세요.',complete())
    assert not state['result']['document']['operation_work']['part_feasible']
    assert any(r['label']=='정지 감발량' for r in state['result']['metrics'])
    assert not any(r['label']=='출력 제한 감발량' for r in state['result']['metrics'])
    state = ask('감발 폭 100MW로 바꿔주세요.',state)
    assert state['result']['document']['operation_work']['part_feasible']
    assert set(state['pending_recheck']['keys'])=={'op_part_NOx','op_part_SOx'}
    assert state['fields']['op_restart_NOx']==20 and 'op_part_NOx' not in state['fields']


def test_weather_exclusion_does_not_fabricate_operating_days_or_use_other_year_as_zero():
    state = ask('2024년 12월, 기상청 홍성 177 황사 목측을 적용해 주세요.',complete())
    assert state['result']['document']['operation_dust']['full'] is False
    assert '2025년 범위' in state['result']['summary']
    excluded = ask('황사일을 감축량에서 제외해 주세요.',state)
    assert not excluded['result']['metrics'] and '시행시간' in excluded['result']['summary']
    assert set(excluded['pending_recheck']['keys'])=={'op_part_h','op_stop_h'}
    text = to_question(checklist(excluded,REGIONS),{'op_part_h':48,'op_stop_h':24})
    confirmed = ask(text,excluded)
    assert confirmed['result']['document']['operation_work']['part_mwh']==7200
    assert confirmed['fields']['op_dust_adjust']=='applied'
    assert '사용자가 입력한 대안별 합계' in confirmed['result']['summary']


def test_structured_values_and_ai_candidate_quotes_remain_grounded(monkeypatch):
    def accept(_system,payload,_schema,**_kwargs):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accept)
    state = ask(OPENING,use_llm=True,config={})
    question = to_question(checklist(state,REGIONS),{'op_normal_mw':500,'op_part_h':64})
    state = ask(question,state,use_llm=True,config={})
    assert set(state['extraction']['applied_fields'])=={'op_normal_mw','op_part_h'}
    assert state['result']['document']['operation_work']['part_mwh']==9600
