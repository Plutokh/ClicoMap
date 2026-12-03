import json

from clicomap.assistant.conversation import exports, new_state, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.joint_day_budget import try_respond


U353 = ('울산 남구입니다. 고농도 예보 때 경유차 제한과 공장 가동조정을 함께 할지 논의 중입니다. '
        '각각 하루 1,500만원, 2,000만원이면 예산 1억에서 동시 시행을 며칠 할 수 있어요?')


def test_corpus_joint_budget_and_followups_replay_inputs_without_an_emissions_claim():
    state = respond(new_state(), U353, {'regions': []})
    result = state['result']
    assert [row['value'] for row in result['metrics']] == [2, 35_000_000, 30_000_000]
    assert '배출량·농도 변화는 별도 자료' in result['limitations'][-1]
    exported = exports(result)
    assert validate_result(json.loads(exported['json'])) == result
    assert '최대 일수' in exported['html']
    state = respond(state, '두 조치 비용은 둘 다 실제 하루당 지출 가정입니다.', {'regions': []})
    assert state['result']['metrics'] == result['metrics']
    state = respond(state, '예산만 1억2천만원으로 바꿔줘.', {'regions': []})
    assert [row['value'] for row in state['result']['metrics']] == [3, 35_000_000, 15_000_000]


def test_missing_budget_is_requested_and_a_third_rate_is_not_discarded():
    state = try_respond(None, '각각 일당 500만원, 800만원이면 예산으로 동시 시행을 며칠 할 수 있나요?')
    assert state['clarification']['field'] == 'budget_krw'
    result = try_respond(state, '5천만원')['result']
    assert result['metrics'][0]['value'] == 3
    assert try_respond(None, '각각 하루 1만원, 2만원, 3만원이면 예산 10만원으로 동시 시행을 며칠 할까요?') is None
    assert try_respond(None, U353 + ' 설치비도 포함해주세요.') is None


def test_action_specific_daily_costs_are_applied_in_the_same_case_with_named_inputs():
    state = try_respond(None, '차량 운행제한은 하루 1,000만원, 공장 가동조정은 하루 2,000만원입니다. '
                              '울산 남구 예산은 1억원이에요. 두 조치를 같이 하면 며칠 가능할까요?')
    result = validate_result(state['result'])
    assert [row['value'] for row in result['metrics']] == [3, 30_000_000, 10_000_000]
    assert [(r['label'], r['value']) for r in result['inputs'][1:]] == [
        ('차량 운행제한 하루 비용', 10_000_000), ('사업장 가동조정 하루 비용', 20_000_000)]
    revised = try_respond(state, '예산만 1억5천만원으로 바꿔줘.')
    assert revised['result']['metrics'][0]['value'] == 5
    assert revised['result']['inputs'][1:] == result['inputs'][1:]
    edited = try_respond(revised, '공장 가동조정 비용만 하루 2,500만원으로 바꿔줘.')
    assert [row['value'] for row in edited['result']['metrics']] == [4, 35_000_000, 10_000_000]
    assert [row['value'] for row in edited['result']['inputs']] == [150_000_000, 10_000_000, 25_000_000]
