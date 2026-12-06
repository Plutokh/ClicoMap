import csv
from copy import deepcopy
from io import StringIO

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_forecast_input import OPEN, SKILL, requested
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST
from clicomap.dashboard.forecast_action_source_view import export
from portfolio_support import resources


OPENING = ('충남 당진시 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일 대응. '
           '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
           '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
           '이틀 전 관측까지, 예산 5억원, Timestral과 최신 관측 유지 모형 비교. '
           '분할 지급: 2026-01-01 2억원, 2026-03-01 3억원. 예측 상한 기준.')
SOURCES = {'traffic': 'persistence', 'water': 'timestral_pm'}
QUESTION = '차량 운행제한은 최신 관측 유지, 도로 살수는 Timestral로 비교해줘'


@pytest.mark.parametrize('question', [QUESTION, '차량 운행제한에는 관측 유지 쓰고 도로 살수 예보는 Timestral로',
                                     '조치별로 차량 통행 규제는 관측값 유지, 도로 살수에는 Timestral로 적용해줘'])
def test_name_and_action_grounding(question):
    assert requested(question) == SOURCES
    assert requested('차량 운행제한은 점예측, 도로 살수는 상한 기준으로 비교해줘') is None
    assert requested('차량 운행제한 예보는 Chronos로') == {}


def test_dangjin_question_budget_skill_and_selected_amount_without_rebuilding(monkeypatch):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    entered = respond(None, OPENING, inputs, today='2026-11-09')
    assert entered['result'], entered['clarification']
    frozen = deepcopy(entered['result'])

    def unexpected(*args, **kwargs):
        raise AssertionError('Use the sealed date and forecast scope')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)

    def ask(state, question):
        result = respond(state, question, inputs, today='2026-11-09', use_llm=True, config=object())
        assert result['result'] == frozen
        return result

    def view(state):
        return resolve(frozen['document'], state['forecast_context']['replay_choice'])

    asking = ask(entered, OPEN)
    assert '차량 운행제한에 사용할' in asking['messages'][-1]['content']
    asking = ask(asking, '차량 운행제한 예보는 최신 관측 유지로')
    assert '도로 살수에 사용할' in asking['messages'][-1]['content']
    direct = ask(entered, QUESTION)
    assert '고농도일 10일, 평상시 18일' in direct['messages'][-1]['content']
    guided = ask(asking, '도로 살수 예보는 Timestral로')
    assert view(direct) == view(guided)
    goal = ask(direct, '고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?')
    assert '마지막 지급액만' in goal['messages'][-1]['content']
    accepted = ask(goal, CONFIRM_LAST)
    assert '272,000,000원' in accepted['messages'][-1]['content'] and '304,000,000원' in accepted['messages'][-1]['content']
    skill = ask(accepted, SKILL)
    status, value, _ = view(skill)
    assert status == 'skill'
    rows = list(csv.DictReader(StringIO(export(status, value, '당진').decode('utf-8-sig'))))
    assert len(rows) == 6
    assert {row['사용 예보'] for row in rows if row['예보 구성'] == '조치별 예보'} == {'최신 관측 유지', 'Timestral PM'}
    assert all(float(row['예보별 CPU 중앙값 합(ms)']) > 0 for row in rows)
    fixed = ask(accepted, '3억 2천만 원으로 비교해줘')
    dates = ask(fixed, '공통 최신 관측 유지와 달라진 날')
    status, value, _ = view(dates)
    assert status == 'dates' and value['reference'] == 'persistence' and value['result']['budget'] == 320_000_000


def test_first_question_keeps_the_chosen_models_and_rechecks_only_a_conflicting_source():
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    goal = '고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?'
    asked = f'{OPENING} {QUESTION}. 도로 살수 예보는 최신 관측 유지로. {goal}'
    state = respond(None, asked, inputs, today='2026-11-09')
    assert state['result'], state['clarification']
    scope = state['forecast_context']['replay_choice']['action_rule_review']
    assert scope['action_models'] == {'traffic': 'persistence'}
    assert scope['budget']['target'] == 5 and '도로 살수에 사용할' in state['messages'][-1]['content']
    updated = respond(state, '도로 살수 예보는 Timestral로', inputs, today='2026-11-09')
    assert '마지막 지급액만' in updated['messages'][-1]['content']
    fixed = respond(updated, CONFIRM_LAST, inputs, today='2026-11-09')
    assert '272,000,000원' in fixed['messages'][-1]['content']
    assert fixed['result'] == state['result']
