from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.calculation_record import build


RESOURCES = {'regions': [{'code': '28200', 'name': '인천광역시 남동구'}]}


def test_unnamed_participation_cases_preserve_counts_and_use_each_groups_effects():
    state = respond(None, '인천 남동구입니다. 소규모 사업장 참여가 업체마다 다릅니다. '
                     '10곳 중 3곳, 6곳, 9곳이 참여하는 안에서 감축 목표 충족 여부를 볼 수 있나요?', RESOURCES)
    assert state['route'] == 'participation_cases'
    assert [state['fields'][key] for key in ('total', 'low', 'mid', 'high')] == [10, 3, 6, 9]

    state = respond(state, '참여 업체마다 가동시간은 다릅니다. 연간 NOx 100kg 감축 목표입니다.', RESOURCES)
    assert not state['result']
    assert state['fields']['variable_operation'] and state['fields']['target']['kg'] == 100
    assert '사업장당 연간 평균 NOx' in state['clarification']['prompt']

    state = respond(state, '최악 안 사업장당 연간 평균 NOx 감축량 10kg, '
                    '보통 안 사업장당 연간 평균 NOx 감축량 20kg', RESOURCES)
    assert not state['result']
    assert state['clarification']['prompt'].startswith('최선 안에서')

    state = respond(state, '최선 사업장당 연간 평균 NOx 감축량 15kg', RESOURCES)
    result = state['result']
    validate_result(result)
    table = result['tables']['참여 시나리오와 목표 판정']
    assert [(row['감축_kg_년'], row['판정']) for row in table] == [(30, '미충족'), (120, '충족'), (135, '충족')]
    build(result)


def test_explicit_shared_effect_still_works_with_named_or_unnamed_cases():
    for cases in ('총 10곳 중 최악은 3곳, 보통은 6곳, 최선은 9곳이 참여',
                  '전체 10개 사업장 중 9개 사업장 또는 6개 사업장 혹은 3개 사업장이 참여'):
        state = respond(None, '사업장 참여 비교 부탁해요. '+cases+'. '
                        '사업장당 연간 NOx 감축량 20kg이고 연간 NOx 100kg 목표입니다.', RESOURCES)
        result = state['result']
        validate_result(result)
        table = result['tables']['참여 시나리오와 목표 판정']
        assert [row['감축_kg_년'] for row in table] == [60, 120, 180]
        build(result)
