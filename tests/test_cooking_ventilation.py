from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.cooking_ventilation_intake import extract
from clicomap.dashboard.policy_workbench import context_facts
from clicomap.planning.cooking_ventilation import INPUTS, calculate
from clicomap.reporting.calculation_record import build as computation
from clicomap.reporting.conversation import exports
from clicomap.reporting.cooking_ventilation import first_columns


REGIONS = {'regions':[{'code':'29140','name':'광주광역시 서구'}]}
TOPIC = '광주 서구입니다. 주거지 상가의 제과점과 튀김점에 배기 장치 지원 신청이 들어왔습니다. '
RANK = TOPIC+'가게 수가 아니라 조리시간 기준으로 지원하면 감축 순서가 바뀌나요?'
SPLIT = '오후 장사가 많은 점포는 별도 그룹으로 두세요.'
SERVICE = TOPIC+'같은 장치라도 점검 사이 간격을 석 달에서 여섯 달로 늘리면 성능이 얼마나 떨어져요?'
DUCT = TOPIC+'배기덕트 측정 한 건을 모든 매장에 적용할 수 있는지 확인해주세요.'
EVIDENCE = TOPIC+'민원 건수와 실측 먼지의 증거를 한 화면에서 구분해주세요.'
RANK_INPUT = ('PM2.5 기준. 제과점 5곳, 곳당 연간 조리시간 1300시간, 발생률 10g/시간, 전체 감축률 60%. '
              '튀김점 3곳, 곳당 연간 조리시간 900시간, 발생률 25g/시간, 전체 감축률 70%. '
              '오후 영업 그룹 2곳, 곳당 연간 조리시간 1000시간, 발생률 35g/시간, 전체 감축률 70%.')
RESTORE = '정기 세척 후 초기 효율을 복원합니다.'
SERVICE_INPUT = 'PM2.5 기준, 초기 효율 90%, 3개월 경과 효율 75%, 연간 장치 유입 질량 180kg/년.'
DUCT_INPUT = ('PM2.5, 덕트 상류 농도 20mg/m³, 덕트 하류 농도 5mg/m³, '
              '덕트 상류 유량 1000m³/시간, 덕트 하류 유량 1700m³/시간.')
EVIDENCE_INPUT = ('실외 PM2.5, 시행 전 민원 8건, 시행 후 민원 2건, 시행 전 집계 일수 30일, 시행 후 집계 일수 30일. '
                  '시행 전 실외 농도 21µg/m³, 시행 후 실외 농도 26µg/m³.')
EVIDENCE_CONFIRM = '전후 민원 집계 범위와 기준 동일. 전후 실외 위치와 방법 및 평균시간 동일.'


def send(*messages, **kwargs):
    state=None
    for text in messages:
        state=respond(state,text,REGIONS,today='2026-11-12',**kwargs)
    return state


@pytest.mark.parametrize(('message','mode','needed'), (
    (RANK,'rank','bakery_shops'), (SERVICE,'service','action'),
    (DUCT,'duct','pollutant'), (EVIDENCE,'evidence','complaints_a'),
))
def test_policy_routes_and_asks_for_a_relevant_missing_input(message,mode,needed):
    state=send(message)
    assert state['route']=='cooking_ventilation'
    assert state['fields']['region']=='29140'
    assert state['fields']['mode']==mode
    assert state['clarification']['field']==needed


def test_separate_group_reorders_mass_differently_from_activity():
    state=send(RANK,SPLIT,RANK_INPUT)
    assert not state['clarification']
    result=state['result']
    trace=result['document']['trace']
    assert trace['orders']['shops']==trace['orders']['hours']==[['bakery'],['fryer'],['afternoon']]
    assert trace['orders']['saved']==[['afternoon'],['fryer'],['bakery']]
    assert [r['saved'] for r in trace['groups'].values()]==[39,47.25,49]
    assert context_facts(state,REGIONS['regions'])
    columns=first_columns(result,computation(result))
    assert '2 × 1,000 × 35 × 70% ÷ 1,000 ≈ 49 kg/년' in [cell.expression for cell in columns[1]]
    assert '49 kg/년' in [cell.expression for cell in columns[2]]
    assert len(exports(result))==3
    validate_result(result)
    changed=send(RANK,RANK_INPUT.replace('오후 영업 그룹 2곳, 곳당 연간 조리시간 1000시간, 발생률 35g/시간, 전체 감축률 70%.',''),SPLIT)
    assert not changed['result']
    assert 'bakery_shops' not in changed['fields']


def test_inspection_alone_does_not_create_a_decay_rate():
    state=send(SERVICE,'점검만 하고 청소 일정은 그대로 유지합니다.')
    assert state['result']['document']['trace']=={'inspection_delta':0}
    assert state['fields']['months_a']==3 and state['fields']['months_b']==6
    assert state['result']['metrics'][0]['unit']=='%p'


def test_restoration_uses_measured_efficiency_and_updates_only_the_named_interval():
    state=send(SERVICE,RESTORE,SERVICE_INPUT)
    result=state['result']
    arms=result['document']['trace']['arms']
    assert [a['removed_kg'] for a in arms.values()]==pytest.approx([148.0900035891711,135.74916995674016])
    assert [a['monthly_pct'][2] for a in arms.values()]==pytest.approx([75,75])
    assert arms['a']['monthly_pct'][3]>arms['b']['monthly_pct'][3]
    changed=send(SERVICE,RESTORE,SERVICE_INPUT,'대안 세척 주기를 6개월에서 4개월로 줄여줘.')
    corrected=send(SERVICE,RESTORE,SERVICE_INPUT,'대안 세척 주기는 6개월 말고 4개월로 바꿔주세요.')
    assert corrected['fields']['months_a']==3 and corrected['fields']['months_b']==4
    assert corrected['result']['document']['trace']==changed['result']['document']['trace']
    assert [a['months'] for a in changed['result']['document']['trace']['arms'].values()]==[3,4]
    incomplete=send(SERVICE,RESTORE,'초기 효율 75%, 3개월 경과 효율 90%.')
    assert not incomplete['result']
    assert '경과 후 효율은' in incomplete['messages'][-1]['content']


def test_duct_uses_independent_airflow_and_never_expands_one_sample():
    unpaired=send(DUCT,DUCT_INPUT)
    assert unpaired['result']['document']['trace']['delta'] is None
    state=send(DUCT,DUCT_INPUT,'상하류 같은 조리 조건입니다.')
    trace=state['result']['document']['trace']
    assert trace['delta']==11.5 and trace['efficiency']==57.5
    applied=first_columns(state['result'],computation(state['result']))[0]
    assert all('상류 20 g/시간 · 하류 8.5 g/시간' in row.expression for row in applied[:2])
    assert '다른 매장에 이전하려면' in state['result']['limitations'][0]
    assert state['result']['metrics'][0]['unit']=='g/시간'


def test_evidence_preserves_opposite_directions_and_unpaired_data():
    result=send(EVIDENCE,EVIDENCE_INPUT,EVIDENCE_CONFIRM)['result']
    trace=result['document']['trace']
    assert trace['complaint_change']==pytest.approx(.2)
    assert trace['ambient_change']==-5
    assert {m['unit'] for m in result['metrics']}=={'건','건/일','µg/m³'}
    applied=first_columns(result,computation(result))[0]
    assert '시행 전 8건/30일 · 시행 후 2건/30일' in applied[0].expression
    assert '시행 전 21 µg/m³ · 시행 후 26 µg/m³' in applied[1].expression
    after=send(EVIDENCE,EVIDENCE_INPUT,EVIDENCE_CONFIRM,'전후 실외 위치가 다릅니다.')
    assert after['result']['document']['trace']['ambient_change'] is None
    assert after['result']['document']['trace']['complaint_change']==pytest.approx(.2)


def test_structured_units_and_provider_applies_every_validated_candidate(monkeypatch):
    for key,(label,unit) in INPUTS.items():
        assert extract(f'{label} 2{unit}')[key]['value']==2, key
    class Config:
        pass
    def response(system,payload,schema,**options):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',response)
    state=send(SERVICE,RESTORE,SERVICE_INPUT,use_llm=True,config=Config())
    assert state['interpreter']=='compatible_llm'
    assert state['extraction']['applied_fields']['tested_pct']==75
    tampered=deepcopy(state['result'])
    tampered['metrics'][0]['value']+=1
    with pytest.raises(ValueError,match='일치'):
        validate_result(tampered)


def test_close_rank_ties_and_partial_annual_service_cycle():
    trace=calculate(dict(mode='rank',bakery_shops=2,fryer_shops=2))
    assert trace['orders']['shops']==[['bakery','fryer']]
    row=calculate(dict(mode='service',months_a=5,months_b=7,action='restore',fresh_pct=80,
                       tested_month=3,tested_pct=80))['arms']['a']
    assert row['cycles']==2 and row['tail']==2 and row['mean_pct']==80


def test_mentioning_pm_in_an_unrelated_followup_does_not_change_the_device_scenario():
    state=send(SERVICE,RESTORE,SERVICE_INPUT)
    later=respond(state,'광주 서구 내일 PM2.5 예상 농도와 범위를 알려주세요.',REGIONS,today='2026-11-12')
    assert later['route']!='cooking_ventilation'
    switched=respond(state,'그럼 배기덕트 한 건을 다른 매장에 적용할 수 있어?',REGIONS,today='2026-11-12')
    assert switched['route']=='cooking_ventilation'
    assert switched['fields']['mode']=='duct'
    assert any(row['result']==state['result'] for row in switched['history'])
