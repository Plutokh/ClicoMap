import csv
from copy import deepcopy
from io import StringIO

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import BACK, DATES, MINIMUM, OPEN, requested, resolve
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST
from clicomap.dashboard.forecast_action_rule_view import report
from portfolio_support import resources


OPENING = ('충남 당진시에서 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일에 대응하는 경우, '
           '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
           '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
           '전날 관측까지, 예산 5억원, Timestral·비선형 회귀·선형 회귀·최신 관측 유지 비교. '
           '분할 지급: 2026-01-01 2억원, 2026-03-01 3억원. 예측 상한 기준')
MIXED = '차량 운행제한은 점예측, 도로 살수는 상한 기준으로 비교해줘'
GOAL = '고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?'


@pytest.mark.parametrize('question', [MIXED, '차량 운행제한은 점예측으로 하고 도로 살수는 예측 상한으로 보고 싶어',
                                     '같은 예산에서 차량 통행 규제는 예상값, 도로 살수는 상한으로 비교해줘'])
def test_local_action_specific_rules_ground_both_clauses(question):
    scope = requested(question, None)['action_rule_review']
    assert scope['rules'] == {'traffic': 'point', 'water': 'upper'}


def test_unrelated_schedule_edit_keeps_its_normal_route_and_ambiguous_rule_is_flagged():
    query = '차량 운행제한을 평일로, 도로 살수를 주말로 바꾸고 예측 상한 기준으로 비교해줘'
    assert requested(query, None) is None
    direct = requested('도로 살수는 예측 상한으로 바꿔줘', None)
    assert direct['action_rule_review']['rules'] == {'water': 'upper'}
    scope = requested(MIXED, None)
    bad = requested('도로 살수는 상한 아니면 점예측으로 비교해줘', scope)
    assert bad['action_rule_review']['issue']
    assert bad['action_rule_review']['rules'] == scope['action_rule_review']['rules']
    fixed = requested('도로 살수는 점예측으로 바꿔줘', bad)
    assert fixed['action_rule_review']['rules'] == {'traffic': 'point', 'water': 'point'}
    assert not fixed['action_rule_review']['issue']


def test_action_rules_reconfirm_model_then_show_budget_and_dates_in_one_chat(monkeypatch):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    entered = respond(None, OPENING, inputs, today='2026-11-09')
    assert entered['result'], entered['clarification']
    frozen = deepcopy(entered['result'])

    def unexpected(*args, **kwargs):
        raise AssertionError('Existing saved data are sufficient for the review')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)

    def ask(state, text):
        next_state = respond(state, text, inputs, today='2026-11-09', use_llm=True, config=object())
        assert next_state['result'] == frozen
        return next_state

    scope = lambda state: state['forecast_context']['replay_choice']
    direct = ask(entered, MIXED)
    assert scope(direct)['action_rule_review']['rules'] == {'traffic': 'point', 'water': 'upper'}
    assert '예보 하나를' in direct['messages'][-1]['content']
    missing = ask(entered, OPEN)
    assert '차량 운행제한에는 어느' in missing['messages'][-1]['content']
    missing = ask(missing, '차량 운행제한은 점예측')
    assert '도로 살수에는 어느' in missing['messages'][-1]['content']
    missing = ask(missing, '도로 살수 예측 상한')
    assert '예보 하나를' in missing['messages'][-1]['content']
    answer = ask(missing, '예보는 Timestral로')
    assert '고농도일 8일, 평상시 5일' in answer['messages'][-1]['content']
    pending = ask(ask(answer, MINIMUM), GOAL)
    assert '마지막 지급액만' in pending['messages'][-1]['content']
    minimum = ask(pending, CONFIRM_LAST)
    assert '200,000,000원' in minimum['messages'][-1]['content']
    status, value, _ = resolve(frozen['document'], scope(minimum))
    rows = list(csv.DictReader(StringIO(report(status, value, '당진').decode('utf-8-sig'))))
    assert rows[-1]['예산 시작(원)'] == '200000000' and rows[-1]['예산 끝(원)'] == '500000000'
    fixed = ask(minimum, '3억 2천만 원으로 비교해줘')
    dates = ask(fixed, DATES['upper'])
    status, result, _ = resolve(frozen['document'], scope(dates))
    assert status == 'dates' and result['rows']
    date_csv = list(csv.DictReader(StringIO(report(status, result, '당진').decode('utf-8-sig'))))
    assert len(date_csv) == 2 * len(result['rows'])
    assert {row['예산(원)'] for row in date_csv} == {'320000000'}
    assert not ask(dates, BACK)['forecast_context'].get('replay_choice')
