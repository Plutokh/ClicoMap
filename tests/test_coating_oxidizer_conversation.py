from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.coating_oxidizer_record import summary_columns
from clicomap.reporting.conversation import exports
from clicomap.reporting.model_implementation import FORMULA_READINGS, METHODS, source_excerpt


RESOURCES = {'regions': [{'code': '45140', 'name': '전북 익산시', 'province': '전북', 'district': '익산시'}]}
OPENING = ('전북 익산시입니다. 자동차 도장 공장에 수성도료와 폐가스 산화장치를 검토합니다. '
           '둘을 한꺼번에 바꿀 때와 도료를 먼저 바꿀 때 연간 VOC 감소가 어떻게 다른가요?')
EFFICIENCY = '기존 방지장치 없음. 포집률 60%, 산화효율 90%, 생산 중 가동률 100%.'
GROSS = f'기존 도료 방지 전 VOC 1200kg/년, 수성 도료 방지 전 VOC 600kg/년. {EFFICIENCY}'
MATERIAL = ('기존 도료 연간 사용량 3000L, 기존 도료 VOC 함유량 500g/L, 기존 도료 공기배출분율 80%, '
            '전환 도료 연간 사용량 2000L, 전환 도료 함량 375g/L, 전환 도료 공기배출분율 80%.')
PHASE = '도료만 6개월 적용하고 나서 산화장치도 도입합니다.'
GROWTH = '기준 연간 생산량 10000개이고 생산량이 10% 늘어난 상황에서는 제품당 VOC는?'
GAS = ('기존 건조 가스 연 18000m³, 도료만 건조 가스 연 12000m³, 동시 도입 건조 가스 연 10800m³, '
       '동시 도입 산화장치 보조가스 월 1000m³로 연료 배출도 비교해줘.')
FACTORS = ('산화장치 CO2 계수 2kg/m³, 건조 CO2 계수 1900g/m³, 산화장치 NOx 계수 0.5g/m³, '
           '건조 NOx 계수 0.3g/m³, 산화장치 CO 계수 0.2g/m³, 건조 CO 계수 0.1g/m³.')
SCOPE = '성분자료 포함 비중 70%. 성분자료가 있는 도료만 포함한 계산이 전체 배출을 대표할 수 있는지 설명해주세요.'


def _send(state, text, **kwargs):
    return respond(state, text, RESOURCES, today='2026-11-18', **kwargs)


def _rows(result):
    return {row['key']: row for row in result['document']['rows']}


def test_installing_only_an_oxidizer_uses_the_existing_coating_and_reports_gas_separately():
    state = _send(None, '전북 익산시 도장 공장에서 산화장치만 설치하면 VOC와 가스 사용이 얼마나 달라져요?')
    assert state['fields']['oxidizer_only']
    assert state['clarification']['field']=='oxidizer_only_gas_y'
    state = _send(state, '1,000m³/월입니다.')
    assert '기존 도료' in state['clarification']['prompt']
    assert _rows(state['result'])['oxidizer']['oxidizer_gas_m3']==12_000
    state = _send(state, f'기존 도료 방지 전 VOC 1200kg/년. {EFFICIENCY}')
    state = _send(state, '산화장치 NOx 계수 0.5g/m³, 산화장치 CO 계수 0.2g/m³.')
    result = state['result']
    validate_result(result)
    rows = _rows(result)
    assert list(rows)==['existing','oxidizer']
    assert rows['oxidizer']['reduction_kg']==pytest.approx(648)
    assert rows['oxidizer']['emissions']['NOx']['oxidizer']==6
    assert rows['oxidizer']['net_gas_delta_m3'] is None
    main = summary_columns(result, record(result))
    assert any('1,200 − 552' in row.expression for row in main[1])
    assert any('12,000 m³' in row.expression for row in main[2])


def test_sequential_conversation_updates_growth_fuel_and_coverage_without_changing_basis():
    state = _send(None, OPENING)
    assert state['route'] == 'coating_oxidizer'
    assert not state.get('result')
    assert '몇 개월' in state['clarification']['prompt']
    assert '가스' not in state['clarification']['prompt']
    state = _send(state, '건조 공정의 가스 사용량은 따로 있습니다.')
    assert state['fields']['dryer_separate']
    assert not state['fields'].get('fuel_requested')
    assert state['clarification']['field']=='phase_months'
    state = _send(state, GROSS)
    voc = _rows(state['result'])
    assert [row['voc_kg'] for row in voc.values()] == pytest.approx([1200, 600, 552, 276])
    state = _send(state, PHASE)
    assert _rows(state['result'])['phased']['voc_kg'] == pytest.approx(438)
    for request in ('도료만 먼저 쓰는 기간은 3개월로 바꿔 주세요.', '도료 선도입 기간을 3개월로 바꿔주세요.'):
        revised = _send(state, request)
        assert revised['fields']['phase_months'] == 3
        assert _rows(revised['result'])['phased']['voc_kg'] == pytest.approx(357)
    state = _send(state, GROWTH)
    assert _rows(state['result'])['both']['grams_per_unit'] == pytest.approx(27.6)
    state = _send(state, GAS)
    rows = _rows(state['result'])
    assert (rows['both']['net_gas_delta_m3'], rows['phased']['net_gas_delta_m3']) == (4800, -600)
    assert rows['both']['emissions']['CO2']['combined_delta'] is None
    state = _send(state, FACTORS)
    assert state['clarification'] is None
    rows = _rows(state['result'])
    assert rows['both']['emissions']['CO2'] == dict(oxidizer=24000, dryer_delta=-13680, combined_delta=10320)
    assert rows['phased']['emissions']['CO2'] == dict(oxidizer=12000, dryer_delta=-12540, combined_delta=-540)
    assert rows['both']['emissions']['NOx']['combined_delta'] == pytest.approx(3.84)
    changed = _send(state, '3개월로 바꿔주세요.')
    assert changed['fields']['phase_months'] == 3
    assert _rows(changed['result'])['phased']['voc_kg'] == pytest.approx(392.7)
    state = _send(state, MATERIAL)
    assert 'base_generated_kg_y' not in state['fields']
    assert _rows(state['result']) == rows
    state = _send(state, SCOPE)
    assert _rows(state['result']) == rows
    assert '자료 범위 밖 배출은 별도 산정' in state['result']['summary']


def test_report_and_first_record_use_the_same_sealed_values():
    state = _send(None, OPENING)
    for question in (MATERIAL+' '+EFFICIENCY, PHASE, GROWTH, GAS, FACTORS):
        state = _send(state, question)
    result = state['result']
    validate_result(result)
    inputs, equations, outputs = ('\n'.join(row.expression for row in column) for column in record(result))
    assert '3,000 L/년 · 500 g/L · 80%' in inputs
    assert '60% × 90% × 100% = 54%' in equations
    assert '600 × 1.1 × (1 − 54%) = 303.6 kg/첫해' in equations
    assert '(660 × 6 + 303.6 × 6) ÷ 12 = 481.8 kg/첫해' in equations
    assert '(-7,200 × 1,900 + 12,000 × 2,000) ÷ 1,000 = 10,320 kg/첫해' in equations
    columns=record(result)
    assert [row.label for row in columns[0]]==[row.label for row in columns[1]]==[row.label for row in columns[2]]
    values={row.label:row.expression for row in columns[2]}
    assert values['동시 도입 제품당 VOC']=='27.6 g/개'
    assert values['동시 도입 CO2 보조연료']=='24,000 kg/첫해'
    assert values['동시 도입 CO2 건조 변화']=='-13,680 kg/첫해'
    assert values['동시 도입 CO2 순변화']=='10,320 kg/첫해'
    assert all(value in outputs for value in ('303.6 kg/첫해','481.8 kg/첫해'))
    assert '동시 도입 CO2 순변화' in [row.label for row in summary_columns(result,columns)[2]]
    bundle = exports(result)
    html, csv = bundle['html'], bundle['csv'].decode('utf-8-sig')
    assert '연료 배출의 물질별 변화' in html
    assert '열산화장치 성능 확인' in html
    assert '도입 대안의 첫해 VOC' in csv
    for stage, reading in zip(METHODS['coating_oxidizer'].stages, FORMULA_READINGS['coating_oxidizer'], strict=True):
        assert reading
        for file, function in stage.functions:
            assert source_excerpt(file, function)[1]
    altered = deepcopy(result)
    altered['tables']['도입 대안의 첫해 VOC'][3]['공정 VOC 배출(kg/첫해)'] = 0
    with pytest.raises(ValueError):
        validate_result(altered)


@pytest.mark.parametrize(('question', 'prompt'), [
    ('포집률 65%에서 80%', '새 값과 단위를 하나씩'),
    ('기존 도료 방지 전 VOC 1200kg', '연간 기준'),
    ('동시 도입 산화장치 보조가스 1000m³', '계량 기간'),
    ('건조 가스 월 1000m³', '적용 범위'),
    ('포집률 120%', '허용 범위'),
    ('가정 없이 실측만 비교해주세요.', '입·출구 농도'),
])
def test_missing_ambiguous_and_invalid_updates_keep_previous_fields(question, prompt):
    state = _send(_send(None, OPENING), GROSS)
    after = _send(state, question)
    assert after['route'] == 'coating_oxidizer'
    assert after['fields'] == state['fields']
    assert after['result']==state['result']
    assert after['result_revision']==state['revision'] and after['view_request']=='대화'
    assert prompt in after['clarification']['prompt']


def test_ai_schema_links_only_complete_source_selections(monkeypatch):
    accepted = True
    calls = []

    def selection(prompt, payload, schema, **kwargs):
        if 'input_ids' not in schema['properties']:
            return {'lead': payload['options'][0]['key']}
        source = payload['source_inputs']
        assert all(row['quote'] in payload['question'] for row in source)
        calls.append(source)
        return {'input_ids': [row['id'] for row in source] if accepted else ['invented']}

    config = provider.Connection('https://api.groq.com/openai/v1', 'demo-model', 'example-key')
    monkeypatch.setattr(provider, 'request_json', selection)
    state = _send(None, OPENING, use_llm=True, config=config)
    assert applied_ai_inputs(state) == 2
    state = _send(state, GROSS, use_llm=True, config=config)
    assert applied_ai_inputs(state) == 6
    assert _rows(state['result'])['both']['voc_kg'] == 276
    accepted = False
    after = _send(state, '포집률 85%로 바꿔주세요.', use_llm=True, config=config)
    assert after['fields']['capture_pct'] == 60
    assert after['extraction']['interpreter'] == 'llm_rejected'
    assert after['result']==state['result']
    assert applied_ai_inputs(after) == 0
    assert len(calls) == 4


def test_public_references_fill_only_missing_voc_inputs_and_appear_in_proof():
    from clicomap.planning.coating_references import DESTRUCTION, RELEASE

    state = _send(None, OPENING)
    state = _send(state, '기존 도료 연간 사용량 3000L, 기존 도료 함유량 500g/L, 기존 도료 공기배출분율 80%. '
                  '전환 도료 연간 사용량 2000L, 전환 도료 함량 375g/L. 기존 방지장치 없음. 포집률 60%, 생산 중 가동률 100%.')
    state = _send(state, '빠진 조건에 공개 참고값을 쓸 수 있나요?')
    assert state['clarification']['choices'] == [RELEASE.command, DESTRUCTION.command]
    state = _send(state, RELEASE.command)
    assert state['clarification']['choices'] == [DESTRUCTION.command]
    assert _rows(state['result'])['coating']['voc_kg'] == 750
    assert _rows(state['result'])['both']['voc_kg'] is None
    state = _send(state, DESTRUCTION.command)
    result = state['result']
    validate_result(result)
    assert _rows(result)['both']['voc_kg'] == pytest.approx(309)
    refs = {r['value']: r['source'] for r in result['inputs'] if r['basis'] == '공개 기술자료 · 조건부 참고값'}
    assert refs == {100: RELEASE.url, 98: DESTRUCTION.url}
    inputs, equations, outputs = ('\n'.join(row.expression for row in column) for column in record(result))
    assert '80% 공기배출' in inputs and '100% 공기배출 · AP-42 참고값' in inputs
    assert '60% × 98% × 100% = 58.8%' in equations and '309 kg/첫해' in outputs
    assert DESTRUCTION.url in exports(result)['html']
    direct = _send(state, '산화효율 0%로 바꿔줘.')
    assert _rows(direct['result'])['both']['voc_kg'] == 750
    assert not any(row['source'] == DESTRUCTION.url for row in direct['result']['inputs'])
    incompatible = _send(state, '장치는 RTO로 바꿀게요.')
    assert _rows(incompatible['result'])['both']['voc_kg'] is None
    assert '적용하기 어려운 값을 해제' in incompatible['messages'][-1]['content']
    assert _rows(_send(direct, '장치는 RTO로 바꿀게요.')['result'])['both']['voc_kg'] is None
    repeated = _send(incompatible, '다시 공개 참고값을 쓸 수 있나요?')
    assert DESTRUCTION.command not in repeated['clarification']['choices']
    released = _send(state, '용제 회수가 있습니다.')
    assert _rows(released['result'])['both']['voc_kg'] is None
    assert not released['fields'].get('release_reference')


def test_short_replies_fill_only_the_confirmed_field_and_computations_unlock_in_order():
    state=_send(None,OPENING)
    for question,field in (('4개월이요.','base_generated_kg_y'),('500kg/년입니다.','coating_generated_kg_y'),
                           ('300kg/년입니다.','baseline_control_pct')):
        state=_send(state,question)
        assert state['clarification']['field']==field
    state=_send(state,'20%입니다.')
    assert _rows(state['result'])['existing']['voc_kg']==400
    assert '신설 장치' in state['clarification']['prompt']
    state=_send(state,'포집률 80%, 산화효율 90%, 생산 중 가동률 75%.')
    assert state['clarification'] is None
    assert _rows(state['result'])['phased']['voc_kg']==pytest.approx(172)


def test_seasonal_output_share_updates_voc_only_and_is_scoped_to_the_phase():
    state=_send(None,OPENING)
    for question in (GROSS,PHASE,GROWTH,GAS):
        state=_send(state,question)
    old=_rows(state['result'])
    state=_send(state,'도료만 쓰는 기간의 연간 생산 비중은 55%입니다.')
    revised=_rows(state['result'])
    assert revised['phased']['voc_kg']==pytest.approx(499.62)
    assert revised['phased']['net_gas_delta_m3']==old['phased']['net_gas_delta_m3']
    compact=summary_columns(state['result'],record(state['result']))
    assert any('660 × 55% + 303.6 × 45%' in row.expression for row in compact[1])
    state=_send(state,'3개월로 바꿔주세요.')
    assert 'phase_output_share_pct' not in state['fields']
    assert _rows(state['result'])['phased']['voc_kg']==pytest.approx(392.7)
    assert '이전 기간의 생산 비중' in state['messages'][-1]['content']


def test_invalid_capture_reasks_capture_instead_of_using_the_prior_phase_prompt():
    state=_send(_send(None,OPENING),GROSS)
    state=_send(state,'포집률 120%')
    assert state['clarification']['field']=='capture_pct'
    state=_send(state,'75%입니다.')
    assert state['fields']['capture_pct']==75
    assert state['clarification']['field']=='phase_months'
