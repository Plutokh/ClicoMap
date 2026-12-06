from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.reporting.calculation_record import build as first_record
from clicomap.reporting.conversation import exports
from clicomap.reporting.model_implementation import FORMULA_READINGS, METHODS, source_excerpt
from clicomap.reporting.solvent_balance_record import summary_columns


REGIONS = {'regions': [{'code':'41570', 'name':'경기도 김포시'}]}
SCOPE = '경기 김포시입니다. 금속 세척 공정에서 개방형 용제통을 밀폐형으로 바꿉니다. '
INTRO = SCOPE+'용제 소비 감소를 기준으로 연간 폐기물과 VOC가 얼마나 변하는지 보려면 무엇이 필요해요?'
ASK_ACTIVITY = SCOPE+'세척 건수는 늘어나지만 세척당 사용량은 줄어드는 경우를 같이 계산해주세요.'
ASK_LEDGER = SCOPE+'작업일지와 용제 반출입 장부를 합치면 실제 증발량을 알 수 있나요?'
ASK_REUSE = SCOPE+'회수해서 재사용한 용제와 배출된 용제를 나눠서 표시해주세요.'
OUTSOURCED = '남은 폐용제는 외부에 맡겨 처리해요.'
BASE = ('기존 개방형 신규 VOC 투입 1000kg/년, 기초 VOC 재고 120kg, 기말 VOC 재고 100kg, 외부 반출 폐용제 총량 400kg/년, '
        '폐용제 VOC 함량 60%, 기타 반출·제거 VOC 40kg/년, 내부 재사용 300kg/년.')
POLICY = ('밀폐형 신규 VOC 투입 800kg/년, 기초 VOC 재고 120kg, 기말 VOC 재고 120kg, 외부 반출 폐용제 총량 300kg/년, '
          '폐용제 VOC 함량 70%, 기타 반출·제거 VOC 35kg/년, 내부 재사용 500kg/년.')
ACTIVITY = ('기존 연간 세척 건수 10000건, 건당 신규 VOC 투입 100g. '
            '대안 세척 건수 12500건/년, 건당 신규 VOC 투입 64g/건.')


def _send(state, question, **kwargs):
    return respond(state, question, REGIONS, today='2026-11-18', **kwargs)


def _run(*turns, **kwargs):
    state = None
    for turn in turns:
        state = _send(state, turn, **kwargs)
    return state


@pytest.mark.parametrize(('question', 'phrase'), [(INTRO, '신규 VOC'), (ASK_ACTIVITY, '건당 신규 VOC'),
                                                  (ASK_LEDGER, '직접 측정'), (ASK_REUSE,'공정 안에서')])
def test_original_novice_scenarios_request_relevant_process_inputs(question, phrase):
    state = _send(None, question)
    assert state['route'] == 'solvent_balance'
    assert state['fields']['region'] == '41570'
    assert not state['result']
    assert phrase in state['messages'][-1]['content']
    assert '공개 VOC 사업' not in state['messages'][-1]['content']


def test_balance_keeps_reported_waste_reuse_and_voc_distinct():
    state = _run(INTRO, OUTSOURCED, BASE)
    assert state['fields']['outsourced']
    assert '대안 밀폐형' in state['clarification']['prompt']
    state = _send(state, POLICY)
    result = state['result']
    validate_result(result)
    assert state['clarification'] is None
    base, policy = result['document']['rows'].values()
    assert (base['emitted'],policy['emitted']) == (740, 555)
    assert (base['waste_kg'],policy['waste_kg']) == (400, 300)
    assert (base['waste_voc'],policy['waste_voc']) == (240, 210)
    assert (base['reuse_kg'],policy['reuse_kg']) == (300, 500)
    assert result['document']['reductions'] == dict(fresh=200, waste_kg=100, waste_voc=30, emitted=185)
    assert '추정 VOC 740 → 555kg/년 (185kg 감소)' in state['messages'][-1]['content']


def test_activity_updates_one_side_and_keeps_waste_basis_explicit():
    state = _run(INTRO, BASE, POLICY, ASK_ACTIVITY, ACTIVITY)
    result = state['result']
    inputs, steps, outputs = ('\n'.join(cell.expression for cell in column) for column in first_record(result))
    assert '12,500 건/년 × 64 g/건' in inputs
    assert '12,500 × 64 ÷ 1,000 = 800 kg/년' in steps
    assert '1,000 + (120 − 100) − 240 − 40 = 740 kg/년' in steps
    assert '740 − 555 = 185 kg/년' in steps
    assert '기존 740 · 대안 555 · 감축분 185 kg/년' in outputs
    assert '기존 300 · 대안 500 kg/년' in outputs
    changes = {row['항목']:row['기존 대비 변화'] for row in result['tables']['대안별 연간 비교']}
    assert changes['대기 배출 추정 VOC'] == '185 감소'
    assert changes['공정 안 재사용 용제'] == '200 증가'
    assert changes['연간 세척 건수'] == '2,500 증가'
    assert '재고와 반출량은 입력한 값을 유지' in state['messages'][-1]['content']
    state = _send(state, '대안 건당 신규 VOC 투입을 56g/건으로 바꿔줘.')
    assert state['result']['document']['reductions']['emitted'] == 285
    assert state['result']['document']['rows']['policy']['reuse_kg'] == 500
    assert 'policy_fresh_voc' not in state['fields']
    assert state['history'][-1]['result']['seal'] == result['seal']


def test_direct_volume_and_weight_input_share_same_result():
    state = _run(INTRO, BASE, POLICY, '대안 신규 용제 투입량은 연간 1600L, VOC 함량 500g/L.',
                 '기존 신규 용제 구매량 1.25t/년, VOC 함량 80%.')
    assert state['result']['document']['reductions']['emitted'] == 185
    assert state['result']['document']['rows']['base']['source'] == 'mass'
    assert state['result']['document']['rows']['policy']['source'] == 'volume'


@pytest.mark.parametrize(('change', 'needle'), [
    ('대안 폐용제 VOC 함량 70%에서 75%', '적용할 값 하나씩'),
    ('대안 폐용제 총량 100kg', '연간 기준'),
    ('폐용제 총량 100kg/년', '해당하는 안'),
    ('대안 폐용제 VOC 350kg/년', '전체 질량보다 큽니다'),
    ('대안 신규 VOC 투입 1kg/년', '사용 가능한 VOC보다 큽니다'),
    ('대안 재고 동일하지 않음', '적용할 값 하나씩'),
    ('대안 재고 변화 0.5', '항목명과 단위'),
    ('대안 폐용제 총량 350', '항목명과 단위'),
])
def test_invalid_or_ambiguous_inputs_do_not_overwrite_current_ledger(change, needle):
    original = _run(INTRO, BASE, POLICY)
    state = _send(original, change)
    assert state['fields'] == original['fields']
    assert state['result']['seal'] == original['result']['seal']
    assert state['view_request'] == '대화'
    assert needle in state['clarification']['prompt']


def test_explicit_zero_and_boundaries_are_not_inferred():
    state = _run(INTRO, '두 안 모두 VOC 재고 변화 없음, 기타 반출·제거 없음.',
                 '기존 신규 VOC 투입 연 1000kg, 반출 폐용제 없음. 대안 신규 VOC 투입 800kg/년.')
    rows = state['result']['document']['rows']
    assert rows['base']['emitted'] == 1000
    assert rows['policy']['emitted'] is None
    assert '폐용제' in state['clarification']['prompt']


def test_saved_analysis_and_source_files_are_exported_and_cannot_drift():
    result = _run(INTRO, BASE, POLICY)['result']
    bundle = exports(result)
    assert '대안별 연간 비교' in bundle['csv'].decode('utf-8-sig')
    assert '국가미세먼지정보센터' in bundle['html']
    assert '연간 VOC 흐름' in bundle['html']
    tampered = deepcopy(result)
    tampered['tables']['대안별 연간 비교'][0]['대안 밀폐형'] = 17
    with pytest.raises(ValueError):
        validate_result(tampered)
    for stage, reading in zip(METHODS['solvent_balance'].stages, FORMULA_READINGS['solvent_balance'], strict=True):
        assert reading
        for path, function in stage.functions:
            assert source_excerpt(path, function)[1]


def test_provider_selection_is_grounded_and_atomic(monkeypatch):
    seen, valid = [], True

    def request(prompt, payload, schema, **kwargs):
        assert 'input_ids' in schema['properties']
        candidates = payload['source_inputs']
        assert all(row['quote'] in payload['question'] for row in candidates)
        seen.append(candidates)
        return {'input_ids': [row['id'] for row in candidates] if valid else []}

    monkeypatch.setattr(provider, 'request_json', request)
    config = provider.Connection('https://api.groq.com/openai/v1', 'demo-model', 'example-key')
    state = _run(INTRO, BASE, POLICY, use_llm=True, config=config)
    assert applied_ai_inputs(state) == 8
    valid = False
    changed = _send(state, '대안 폐용제 VOC 함량 75%', use_llm=True, config=config)
    assert changed['extraction']['interpreter'] == 'llm_rejected'
    assert applied_ai_inputs(changed) == 0
    assert changed['fields'] == state['fields']
    assert changed['result']['seal'] == state['result']['seal']
    assert len(seen) == 5


def test_source_selection_retries_one_connection_failure_without_changing_the_candidates(monkeypatch):
    seen = []

    def request(prompt, payload, schema, **kwargs):
        seen.append(payload)
        if len(seen)==1:
            raise provider.ProviderError('connection')
        return {'input_ids': [row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider, 'request_json', request)
    config = provider.Connection('https://api.groq.com/openai/v1', 'demo-model', 'example-key')
    state = _send(None, INTRO, use_llm=True, config=config)
    assert len(seen)==2 and seen[0]==seen[1]
    assert state['extraction']['interpreter']=='compatible_llm'
    assert state['fields']['region']=='41570'


def test_short_ledger_replies_use_the_current_side_and_only_the_pending_unit():
    state = _run(INTRO, OUTSOURCED)
    assert state['clarification']['field'] == 'base_fresh_voc'
    state = _send(state, '1.2t입니다.')
    assert state['fields']['base_fresh_voc'] == 1200
    assert state['clarification']['field'] == 'base_stock_same'
    state = _send(state, '재고 변화 없어요.')
    assert state['fields']['base_stock_same']
    assert state['clarification']['field'] == 'base_waste_kg'
    state = _send(state, '300L입니다.')
    assert '단위' in state['messages'][-1]['content']
    assert 'base_waste_kg' not in state['fields']
    state = _send(state, '300kg입니다.')
    assert state['clarification']['field'] == 'base_waste_pct'
    state = _send(state, '70%예요.')
    state = _send(state, '없어요.')
    assert state['fields']['base_other_voc'] == 0
    assert state['result']['document']['rows']['base']['emitted'] == 990
    assert state['clarification']['field'] == 'policy_fresh_voc'
    assert state['view_request'] == '대화'
    result = state['result']
    partial = summary_columns(result, first_record(result))
    assert any(row.expression == '300 × 70% = 210 kg/년' for row in partial[1])


def test_activity_change_and_single_percentage_correction_stay_on_the_saved_ledger():
    before = _run(ASK_ACTIVITY, BASE, POLICY, ACTIVITY)
    after = _send(before, '대안 건당 신규 VOC를 10% 줄여줘.')
    assert after['fields']['policy_per_job_g'] == pytest.approx(57.6)
    assert after['result']['document']['rows']['policy']['emitted'] == pytest.approx(475)
    rejected = _send(after, '대안 폐용제 VOC 함량 110%.')
    assert rejected['result']['seal'] == after['result']['seal']
    assert rejected['clarification']['field'] == 'policy_waste_pct'
    corrected = _send(rejected, '60%입니다.')
    assert corrected['fields']['policy_waste_pct'] == 60
    assert corrected['result']['document']['rows']['policy']['emitted'] == pytest.approx(505)
    record = summary_columns(corrected['result'], first_record(corrected['result']))
    assert all([item.label for item in column]==[item.label for item in record[0]] for column in record)
    assert any('12,500 × 57.6 ÷ 1,000 = 720 kg/년' in row.expression for row in record[1])


def test_dry_cleaning_question_does_not_inherit_metal_process_ledger():
    question = ('상가의 세탁소에 폐용제 회수기와 밀폐형 세탁기 보조를 검토합니다. '
                '회수기 운전을 점주 절반만 매일 유지하면 지원 규모가 같아도 효과가 얼마나 달라져요?')
    for previous in (None, _run(INTRO, BASE, POLICY)):
        after = _send(previous, question)
        assert after['route'] != 'solvent_balance'
        assert not after.get('result') or after['result']['kind'] != 'solvent_balance'
