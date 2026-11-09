from clicomap.assistant.conversation import respond
from portfolio_support import resources


def test_first_message_keeps_response_days_as_targets_and_asks_for_the_region(monkeypatch):
    def no_provider(*args, **kwargs):
        raise AssertionError('The forecast intake must work without a language-model provider')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', no_provider)

    def ask(state, text):
        return respond(state, text, resources(), today='2026-11-09', use_llm=True, config=object())

    opened = ask(None, '점예측과 예측 상한 둘 다 고농도일 2일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?')
    assert opened['route'] == 'forecast' and not opened['result']
    assert '시도와 시군구' in opened['clarification']['prompt']
    context = opened['forecast_context']
    assert context['replay_budget_draft']['target'] == 2 and context['replay_budget_draft']['max_ordinary'] == 12
    assert 'window' not in context['replay_fields'] and context['replay_fields']['rules'] == ['point', 'upper']
    adjusted = ask(opened, '평상시 대응 8일 이하로 바꿔줘')
    assert adjusted['forecast_context']['replay_budget_draft']['max_ordinary'] == 8
    located = ask(adjusted, '울산 남구')
    assert '과거 기간' in located['clarification']['prompt']
    answer = ask(located, '2026년 1월부터 4월까지. PM2.5 35µg/m³ 초과. 차량 운행제한은 일당 2천만원. '
                          '전날 관측까지, 예산 5억원, 최신 관측 유지 모형만.')
    assert answer['result'], answer['clarification']
    document = answer['result']['document']
    assert (document['start'], document['end']) == ('2026-01-01','2026-04-30')
    assert document['policy_replay']['request']['rules'] == ['point', 'upper']
    context = answer['forecast_context']
    assert 'replay_budget_draft' not in context
    assert (context['replay_choice']['target'], context['replay_choice']['max_ordinary']) == (2,8)
    assert '두 기준' in answer['messages'][-1]['content'] or '어느 기준' in answer['messages'][-1]['content']
