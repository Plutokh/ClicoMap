"""Test disjoint operating modes, time versus battery shortages and source scope."""

import json

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.sweeper_transition import PEMS_CHOICE, RESUSPENSION, assess
from clicomap.reporting.calculation_record import build


REGIONS = [{'code':'43130','name':'충청북도 충주시'}]
INTRO = '충북 충주시입니다. 공공 청소차에 저감장치를 붙일지 전기 청소차로 교체할지 고민입니다. '
DIRECT = INTRO+'운행 속도가 낮고 공회전이 긴 노선에서 어느 쪽이 직접 배출 저감에 유리할까요?'
CHARGING = INTRO+'한파 때 전기차가 하루 두 번 충전하면 운행 공백이 생기는지 평가해주세요.'
ACTIVITY = INTRO+'차량 총 주행거리와 실제 청소장치 작동시간을 어떻게 구분하나요?'
LAYERS = INTRO+'운행·청소 장치·전력의 배출과 비용을 단계별로 보여주세요.'
ACT_HOURS = '비청소 이동 시간 1시간, 장치 정지 공회전 2시간, 청소장치 가동 3시간.'
RATES = '비청소 이동 장치 감축률 50%, 공회전 장치 감축률 40%, 청소장치 가동 중 저감률 60%.'
TIMES = '하루 교대시간 8시간, 예정 이동·청소시간 390분, 회당 실제 충전시간 35분, 회당 충전 대기·이동시간 5분.'
ENERGY = '한파 회당 배터리 유입 평균전력 36kW, 한파 사용가능 배터리 용량 40kWh, 한파 출발 사용가능 에너지 30kWh, 충전 사이 구간별 필요 에너지 30, 25, 15kWh.'
CHANGE = '회당 실제 충전시간 45분.'
DIST = '차량 총 주행거리 50km, 청소장치 켠 주행거리 30km, 청소장치 가동 3.5시간.'
LAYER_VALUES = '세 구간 공통 감축률 60%. 같은 작업일 청구 전력량 90kWh, 소비단 전력 배출계수 0.3g/kWh, 전력 변동 단가 200원/kWh, 저감장치안 하루 경유 사용량 25L, 경유 단가 1,600원/L.'


def ask(*texts, state=None, **options):
    for text in texts:
        state=respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)
        assert state['route']=='sweeper_transition'
    return state


def work(state):
    return state['result']['document']['work']


def test_direct_reports_exhaust_only_and_caltrans_remains_a_proxy():
    prior = ask(DIRECT,RESUSPENSION)
    assert prior['fields']['outside_dust'] and not prior['result']['metrics']
    ref = ask(PEMS_CHOICE,ACT_HOURS,state=prior)
    assert 'travel_pct' in ref['pending_recheck']['keys']
    assert work(ref)['baseline']==pytest.approx(82.79) and work(ref)['retrofit'] is None
    inputs = {spec.key:(value,status) for spec,value,status in checklist(ref,REGIONS)}
    assert inputs['idle_coeff']==(8.03,'Caltrans PEMS 실도로 대용값')
    final = ask(RATES,state=ref)
    assert work(final)['retrofit']==pytest.approx(38.654)
    assert '23.26 × (1 − 50%) + 16.06 × (1 − 40%) + 43.47 × (1 − 60%) = 38.654 g/일' in [r.expression for r in build(final['result'])[1]]
    changed = ask('대상 물질 PM2.5.',state=final)
    assert changed['fields']['work']==3 and not changed['fields'].get('reference')
    assert work(changed)['baseline'] is None and work(changed)['retrofit'] is None


def test_work_time_is_read_independently_from_distance():
    state = ask(ACTIVITY,DIST)
    assert [r['value'] for r in state['result']['metrics']]==[20,210]
    assert [r.expression for r in build(state['result'])[1]]==['50 − 30 = 20 km','3.5 × 60 = 210 분']
    invalid = ask('청소장치 켠 주행거리 55km.',state=state)
    assert invalid['result']==state['result'] and '같은 날의 차량 총 주행거리 이하' in invalid['clarification']['prompt']


def test_time_fits_before_energy_fails_then_longer_charge_reverses_it():
    start = ask(CHARGING,TIMES)
    assert start['fields']['charges']==2 and start['fields']['shift']==480
    assert work(start)['battery']['gap']==0 and work(start)['battery']['unmet'] is None
    assert 'demands' in start['pending_recheck']['keys']
    assert to_question(checklist(start,REGIONS),{'demands':'30, 25, 15'})=='구간별 필요 에너지 30, 25, 15 kWh'
    with_energy = ask(ENERGY,state=start)
    battery = work(with_energy)['battery']
    assert battery['gap']==0 and battery['unmet']==4 and battery['segments'][1]['unmet']==4
    assert (battery['minimum'],battery['maximum'])==(42,40)
    assert battery['previous_shortage']==pytest.approx(.4)
    longer = ask(CHANGE,state=with_energy)
    assert (work(longer)['battery']['stop'],work(longer)['battery']['gap'],work(longer)['battery']['unmet'])==(100,10,0)
    assert longer['fields']['demands']==[30,25,15] and longer['fields']['charges']==2
    assert validate_result(json.loads(exports(longer['result'])['json']))==longer['result']
    fewer = ask('교대 중 충전 횟수 1회.',state=longer)
    assert 'demands' not in fewer['fields'] and work(fewer)['battery']['unmet'] is None


def test_incoming_energy_respects_battery_capacity_and_zero_charge():
    fields = {'charges':1,'initial':35,'capacity':40,'net_kw':80,'charge_min':30,'demands':[3,39]}
    battery = assess(fields)['battery']
    assert battery['segments'][0]['received']==8 and battery['unmet']==0
    assert battery['minimum']==6
    first_segment_short = assess(fields|{'demands':[39,1]})['battery']
    assert first_segment_short['minimum'] is None and first_segment_short['segments'][0]['unmet']==4
    battery = assess(fields|{'charges':0,'shift':480,'need_min':370,'demands':[36]})['battery']
    assert (battery['stop'],battery['gap'],battery['unmet'])==(0,0,1)


def test_cost_layers_are_kept_as_day_values_and_the_budget_is_background():
    result = ask(LAYERS,PEMS_CHOICE,ACT_HOURS,LAYER_VALUES)['result']
    assert [r['value'] for r in result['metrics']]==pytest.approx([33.116,27,40_000,18_000])
    assert '90 × 200 = 18,000 원/일' in [r.expression for r in build(result)[1]]
    assert result['tables']['충주 공개 예산 참고'][0]['시 전체 편성 설명(원)']==20_000_000
    assert not any(r['value']==20_000_000 for r in result['metrics'])


def test_provider_selection_requires_verbatim_scope_and_all_conditions(monkeypatch):
    from clicomap.assistant import provider

    def accept(_,payload,_schema,**_options):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accept)
    active = ask(DIRECT,RESUSPENSION,use_llm=True,config=object())
    assert active['interpreter']=='compatible_llm' and active['extraction']['applied_fields']=={'outside_dust':True}
    monkeypatch.setattr(provider,'request_json',lambda *_args,**_options:{'input_ids':[]})
    held = ask(PEMS_CHOICE,state=active,use_llm=True,config=object())
    assert held['fields']==active['fields'] and held['result']==active['result'] and held['extraction']['interpreter']=='llm_rejected'
