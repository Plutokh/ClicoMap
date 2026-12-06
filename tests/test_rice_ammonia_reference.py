"""Reference selection, field overrides, and audit agreement for paddy ammonia."""

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for
from clicomap.reporting.rice_ammonia import REFERENCE_CHOICE


QUESTION = ('충남 논산시에서 담수 논 20ha에 요소를 씁니다. '
            '질소 시비량을 90에서 45 kg N/ha로 줄이면 암모니아가 얼마나 줄까요?')
REGIONS = [{'code':'44230','name':'충청남도 논산시'}]


def ask(text, state=None, **options):
    return respond(state, text, {'regions':REGIONS}, today='2026-11-22', **options)


def test_study_reference_is_selected_and_saved_with_numeric_substitution():
    pending = ask(QUESTION)
    assert pending['result']['metrics'] == []
    assert 'reference' in pending['pending_recheck']['keys']
    rows = checklist(pending, REGIONS)
    filled = ask(to_question(rows, {'reference':REFERENCE_CHOICE}), pending)
    result = validate_result(filled['result'])
    assert method_for(result) == 'rice_ammonia'
    assert result['metrics'][0]['value'] == pytest.approx(360.6428571428571)
    conditions, equations, outputs = build(result)
    assert '23% · 국내 시험 대용값' in conditions[1].expression
    assert '20 × 90 × 23% × 17/14' in equations[0].expression
    assert '360.643 kg/작기' == outputs[0].expression
    assert '10.3389/fenvs.2024.1479712' in exports(result)['html']
    direct = ask(QUESTION+' 공개 참고값으로 계산해줘.')
    assert direct['result']['metrics'] == result['metrics']


def test_field_factor_overrides_study_and_cannot_follow_changed_dose_silently():
    reference = ask(QUESTION+' '+REFERENCE_CHOICE)
    manual = ask('대안 NH3-N 배출분율 5% 적용해줘.', reference)
    assert manual['result']['document']['work']['rows'][1]['source'] == '사용자 입력'
    assert manual['result']['metrics'][2]['value'] == pytest.approx(54.642857)
    changed = ask('대안 질소 시비량은 60 kg N/ha로 바꿔줘.', manual)
    assert changed['pending_recheck']['keys'] == ['after_factor']
    assert changed['result']['document']['work']['reduction_kg'] is None
    assert changed['result']['metrics'][0]['label'] == '기준 NH₃ 배출'
    recovered = ask('대안 NH₃-N 배출분율 0%로 계산해줘.', changed)
    assert recovered['result']['metrics'][2]['value'] == 0
    off = ask('실측만 사용', recovered)
    assert off['pending_recheck']['keys'] == ['before_factor']
    assert off['result']['document']['source_snapshot']['sources'] == []
    no_application = ask('대안 시비량 0 kg N/ha로 바꿔줘.',reference)
    assert no_application['result']['metrics'][2]['value'] == 0
    assert no_application['result']['document']['work']['rows'][1]['factor'] is None
    assert '시비 유래 0 kg NH₃' in build(no_application['result'])[1][1].expression


def test_mismatched_scope_and_provider_rejection_hold_the_previous_calculation(monkeypatch):
    reference = ask(QUESTION+' '+REFERENCE_CHOICE)
    unsuitable = ask('다시 보니 논이 아니라 밭이에요.', reference)
    assert unsuitable['result_revision'] == reference['revision']
    assert unsuitable['result'] == reference['result']
    assert '다른 비료' in unsuitable['messages'][-1]['content']
    change_product = ask('요소 대신 황산암모늄을 시험값으로 바꿔줘.',reference)
    assert change_product['result_revision'] == reference['revision']
    assert change_product['result'] == reference['result']
    assert ask('대상 면적 -20ha로 바꿔줘.',reference)['fields'] == reference['fields']

    def reject(*args, **kwargs):
        raise provider.ProviderError('output_format')

    monkeypatch.setattr(provider,'request_json',reject)
    refused = ask('대안 시비량 180 kg N/ha로 바꿔줘.',reference,use_llm=True,config=object())
    assert refused['extraction']['interpreter'] == 'llm_rejected'
    assert refused['result'] == reference['result']
