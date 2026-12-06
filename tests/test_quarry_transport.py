"""Check private vehicle activity, dust sensitivity, and source-backed alternatives."""

import json

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.planning.quarry_transport import CLOSED_LOOP, DRY, DUST_FIXED, FULL_EV, SAME_TRAVEL, SILT_CHOICES, TAILPIPE_REFERENCE, assess
from clicomap.reporting.calculation_record import build


REGIONS = [{'code':'47130','name':'경상북도 경주시'}]
INTRO = '경북 경주시입니다. 채석장 덤프트럭이 사유지 안 흙길만 오갑니다. '
COMPARE = INTRO+'전기 덤프트럭과 도로 포장 중 직접 배출과 재비산 저감을 어떻게 비교하나요?'
LENGTH = '트럭이 이동하는 사유지 구간은 2.4km입니다.'
ONEWAY = '편도 2.4km입니다.'
TRIPS = '하루 왕복 60회입니다.'
DAYS = '공통 운행일 100일입니다.'
WEIGHT = INTRO+'기존 트럭을 대신해 더 무거운 차량이 오가면 비산먼지가 얼마나 바뀌는지 보고 싶어요?'
TRAFFIC = INTRO+'공공 도로 교통량을 이 사유지의 주행량 대용으로 써도 되나요?'
LAYERS = INTRO+'연료 배출, 흙길 먼지, 전력 사용량을 분리해주세요.'
WEIGHTS = '기존 전체 운행 평균중량 25톤, 변경 전체 운행 평균중량 32톤, 공통 평균 차속 20km/h.'
SILT = SILT_CHOICES['haul'][0]
PAVE = '포장 후 노면 실트부하 0.7g/m².'
POWER = '충전기 기준 전력 원단위 1.8kWh/km, 충전 소비단 배출계수 0.3g/kWh.'


def ask(*texts,state=None,**kwargs):
    for sentence in texts:
        state=respond(state,sentence,{'regions':REGIONS},today='2026-11-22',**kwargs)
        assert state['route']=='quarry_transport', (sentence,state['route'])
    return state


def work(state):
    return state['result']['document']['work']


def made_road():
    return ask(COMPARE,ONEWAY,TRIPS,DAYS,CLOSED_LOOP,'PM10',DRY,WEIGHTS,DUST_FIXED,SAME_TRAVEL,SILT)


@pytest.mark.parametrize('wording',[
    '같은 흙길에서 차들이 보통 달리는 빠르기를 20km/h로 맞춰줘.',
    '차들이 평소 달리는 빠르기는 20km/시간이에요.',
    '차들이 보통 이동하는 빠르기는 시속 20킬로미터예요.',
])
def test_confirmed_field_binding_fills_the_open_average_speed(monkeypatch,wording):
    from clicomap.assistant import provider
    from clicomap.dashboard.model_implementation import _relative_rows

    initial = ask(COMPARE,ONEWAY,TRIPS,DAYS,CLOSED_LOOP,'PM10',DRY,WEIGHTS.rsplit(',',1)[0]+'.',DUST_FIXED,SAME_TRAVEL,SILT)
    assert initial['pending_recheck']['keys']==['speed'] and 'speed' not in initial['fields']
    calls = []

    def model(_prompt,payload,_schema,**_options):
        calls.append(payload)
        clause, = payload['clauses']
        [field] = clause['fields']
        assert clause['quote']==wording and field['field']=='speed'
        assert field['current_value'] is None and field['waiting_for_value'] and field['unit']=='km/h'
        return {clause['id']:'speed'}

    monkeypatch.setattr(provider,'request_json',model)
    final = ask(wording,state=initial,use_llm=True,config=object())
    assert len(calls)==1 and final['fields']=={**initial['fields'],'speed':20}
    assert final['extraction']['interpreter']=='compatible_llm' and final['extraction']['applied_fields']=={'speed':20}
    assert final['history'][-1]['result']==initial['result']
    assert final['pending_recheck']['keys']!=['speed']
    validated = validate_result(final['result'])
    [first_input] = _relative_rows(final['extraction']['contextual_edits'],validated['adapter_request'])
    assert first_input[1].expression=='20 km/h · 입력값 대입'
    assert work(final)['dust']['base']['mass']==pytest.approx(23_707.80477674532)


def test_the_same_unit_on_two_open_fields_requires_confirmation(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.dashboard.conversation_history import snapshot

    initial = ask(COMPARE,ONEWAY,TRIPS,DAYS,CLOSED_LOOP,'PM10',DRY,'공통 평균 차속 20km/h.',DUST_FIXED,SAME_TRAVEL,SILT)
    assert set(initial['pending_recheck']['keys'])=={'weight','after_weight'}
    wording = '전기로 바꾼 트럭들이 보통 짐을 싣고 다닐 때 무게는 32톤이에요.'

    def model(_prompt,payload,_schema,**_options):
        if 'clauses' in payload:
            [clause] = payload['clauses']
            assert {item['field'] for item in clause['fields']}=={'weight','after_weight'}
            return {clause['id']:'after_weight'}
        [input_row] = payload['source_inputs']
        assert input_row['key']=='after_weight' and input_row['value']==32 and input_row['quote']==wording
        return {'input_ids':[input_row['id']]}

    monkeypatch.setattr(provider,'request_json',model)
    held = ask(wording,state=initial,use_llm=True,config=object())
    assert held['fields']==initial['fields'] and held['result']==initial['result']
    assert '미입력 → 32 톤' in held['clarification']['prompt']
    persisted = snapshot(held,{},held['messages'])['state']
    final = ask('변경 전체 운행 평균중량',state=persisted,use_llm=True,config=object())
    assert final['fields']=={**initial['fields'],'after_weight':32}
    assert final['pending_recheck']['keys']==['weight']
    assert final['extraction']['interpreter']=='compatible_llm'


def test_speed_unit_conversion_preserves_the_original_input_and_uses_the_converted_value(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.dashboard.model_implementation import _relative_rows

    initial = ask(COMPARE,ONEWAY,TRIPS,DAYS,CLOSED_LOOP,'PM10',DRY,WEIGHTS.rsplit(',',1)[0]+'.',DUST_FIXED,SAME_TRAVEL,SILT)
    assert 'speed' not in initial['fields'] and initial['pending_recheck']['keys']==['speed']
    source = '차들이 평소 이동하는 빠르기는 5m/s예요.'

    def model(_prompt,payload,_schema,**_options):
        [clause] = payload['clauses']
        [field] = clause['fields']
        assert clause['quote']==source and (field['field'],field['input_unit'],field['unit'])==('speed','m/s','km/h')
        return {clause['id']:'speed'}

    monkeypatch.setattr(provider,'request_json',model)
    final = ask(source,state=initial,use_llm=True,config=object())
    assert final['fields']=={**initial['fields'],'speed':18}
    assert final['extraction']['interpreter']=='compatible_llm' and final['extraction']['applied_fields']=={'speed':18}
    result = validate_result(final['result'])
    [record] = _relative_rows(final['extraction']['contextual_edits'],result['adapter_request'])
    assert '5 m/s' in record[0].expression and source in record[0].expression
    assert record[1].expression=='5 m/s × 3.6 = 18 km/h'
    assert record[2].expression=='18 km/h · 계산에 적용'


def test_public_traffic_never_confirms_private_distance_or_count_basis():
    first=ask(COMPARE,LENGTH)
    assert first['fields']['length']==2.4 and work(first)['private'] is None
    assert first['pending_recheck']['keys']==['length_basis']
    first=ask(TRAFFIC,'공공도로 하루 교통량 5000대/일.',state=first)
    assert first['fields']['public_passes']==5000 and work(first)['private'] is None
    assert '공공도로 센서는 주변 도로 참고' in first['result']['summary']
    still_limited=ask(ONEWAY,TRIPS,DAYS,state=first)
    assert work(still_limited)['private'] is None and still_limited['pending_recheck']['keys']==['closed_loop']
    measured=ask(CLOSED_LOOP,state=still_limited)
    assert work(measured)['private']==28800
    assert '(2.4 × 2) × 60 × 100 = 28,800 대·km' in build(measured['result'])[1][0].expression
    assert '5,000' not in build(measured['result'])[1][0].expression
    shorter=ask('공통 운행일 90일입니다.',state=measured)
    assert work(shorter)['private']==25920 and 'public_passes' not in shorter['fields']


def test_weight_dust_and_paving_use_the_correct_non_linear_and_independent_terms():
    state=made_road()
    road=work(state)['dust']
    assert road['base']['mass']==pytest.approx(23707.80477674532)
    assert road['electric']['mass']==pytest.approx(26493.28605487801)
    assert work(state)['ratio']==pytest.approx((32/25)**.45)
    side=ask(WEIGHT,state=state)
    assert '11.749216 %' in side['result']['summary']
    assert '1,765.236767~4,744.736446kg' in side['result']['summary']
    refs={s.key:(v,status) for s,v,status in checklist(state,REGIONS)}
    assert refs['silt']==(8.3,'선택한 표본의 노면 미사 대용값')
    measured=ask('비포장 노면 미사 함량 6%.',state=side)
    assert work(measured)['dust']['silts']==[6,6,6] and 'silt_ref' not in measured['fields']
    paved=ask(PAVE,state=state)
    assert work(paved)['dust']['paved']['mass']==pytest.approx(380.0778419810939)
    assert work(paved)['dust']['paved']['basis']=='ap42'
    conflicting=ask('포장 후 현장 재비산 계수 8g/km, 같은 작업 범위의 포장 재비산 저감률 85%.',state=paved)
    assert conflicting['result']==paved['result']
    oversize=ask('기존 전체 운행 평균중량 42톤.',state=paved)
    assert work(oversize)['dust']['paved'] is None and '포장 식의 시험 범위' in oversize['clarification']['prompt']
    fallback=ask('포장 후 현장 재비산 계수 8g/km.',state=oversize)
    assert work(fallback)['dust']['paved']['mass']==230.4


def test_fuel_road_and_power_stay_separate_with_published_diesel_reference():
    state=ask(PAVE,FULL_EV,TAILPIPE_REFERENCE,POWER,state=made_road())
    assert [row['value'] for row in state['result']['metrics']]==pytest.approx([12.384,-2785.48127813,23327.72693476,51840])
    assert '28,800 × 0.43 ÷ 1,000 − 0' in build(state['result'])[1][0].expression
    assert validate_result(json.loads(exports(state['result'])['json']))==state['result']
    layers=ask(LAYERS,state=state)
    assert [row['value'] for row in layers['result']['metrics']]==pytest.approx([12.384,23707.8047767,51840,15.552])
    assert '51,840 × 0.3 ÷ 1,000 = 15.552 kg' in build(layers['result'])[1][3].expression
    overridden=ask('사유지 기존 경유 사용량 1000L, 경유 배기관 배출계수 4g/L, 전기안 충전기 실측 전력량 50,000kWh.',state=layers)
    assert work(overridden)['direct']==4 and work(overridden)['power']==50_000
    corrected=ask('대상 물질 PM2.5.',state=overridden)
    assert work(corrected)['upstream'] is None and 'diesel_g_l' not in corrected['fields']
    assert work(corrected)['tailpipe_factor']==.396 and work(corrected)['power']==50_000


def test_no_combined_scope_without_dry_conditions_or_valid_activity_weights():
    activity=dict(site_vkt=1200,after_vkt=1500,same_silt=True,weight=25,after_weight=32,species='PM10',speed=20,silt=8.3,charge_rate=2)
    pending=assess(activity)
    assert not pending['dust']['base'] and pending['power']==3000
    resolved=assess(dict(activity,dry=True))
    assert resolved['dust']['electric']['mass']>resolved['dust']['base']['mass'] and resolved['ratio'] is None
    assert assess(dict(activity,dry=True,speed=6))['dust']['base'] is None
    with pytest.raises(ValueError,match='같은 주행거리'):
        assess(dict(activity,same_travel=True))
    relative=ask(WEIGHT,'PM10',DRY,'평균중량 25톤에서 32톤으로, 공통 평균차속 20km/h.',DUST_FIXED,SAME_TRAVEL)
    assert work(relative)['private'] is None and work(relative)['ratio']==pytest.approx((32/25)**.45)
    assert 'kg 단위의 변화도 보려면' in relative['clarification']['prompt']


def test_paved_quarry_is_replayable_without_loading_the_source_again(monkeypatch):
    from clicomap.data_access import road_dust

    state=ask(PAVE,state=made_road())
    reference=state['result']['document']['source_snapshot']['paved_reference']
    assert reference['factors']['silt_exponent']==.91

    def unavailable():
        raise OSError('test fixture unavailable')

    monkeypatch.setattr(road_dust,'load_road_dust',unavailable)
    assert validate_result(json.loads(exports(state['result'])['json']))==state['result']
    changed=ask('포장 후 노면 실트부하 0.35g/m².',state=state)
    assert work(changed)['dust']['paved']['mass']==pytest.approx(work(state)['dust']['paved']['mass']*.5**.91)
    overridden=ask('포장 후 현장 재비산 계수 8g/km.',state=changed)
    assert 'paved_reference' not in overridden['result']['document']['source_snapshot']


def test_source_validation_holds_previous_data_when_api_cannot_confirm(monkeypatch):
    from clicomap.assistant import provider

    def accept(_,payload,_schema,**_options):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accept)
    state=ask(COMPARE,LENGTH,use_llm=True,config=object())
    assert state['extraction']['interpreter']=='compatible_llm'
    monkeypatch.setattr(provider,'request_json',lambda *_args,**_kwargs:{'input_ids':['wrong']})
    held=ask(ONEWAY,state=state,use_llm=True,config=object())
    assert held['result']==state['result'] and held['fields']==state['fields']
    assert held['extraction']['interpreter']=='llm_rejected'
