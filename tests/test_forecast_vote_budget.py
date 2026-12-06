import csv
from copy import deepcopy
from io import StringIO
from types import SimpleNamespace

import pandas as pd

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST, CONFIRM_SHARED
from clicomap.assistant.forecast_vote_budget_question import OPEN, RETURN, requested, resolve as resolve_budget
from clicomap.assistant.forecast_vote_episode_goal_question import BACK as GOAL_BACK, OPEN as GOAL_OPEN
from clicomap.assistant.forecast_vote_question import resolve
from clicomap.dashboard import forecast_vote_view as view
from clicomap.dashboard.forecast_vote_budget_view import budget_csv
from clicomap.dashboard.forecast_vote_episode_goal_view import goal_csv
from clicomap.planning.forecast_decision import DEFAULT, replay_portfolio
from clicomap.reporting.forecast_vote_budget import AGREEMENT, outcome_at_budget
from portfolio_support import resources


OPENING = ('충남 당진시에서 2025년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일에 대응하는 경우, '
           '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
           '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
           '전날 관측까지, 예산 5억원, Timestral·비선형 회귀·선형 회귀·최신 관측 유지 비교. '
           '분할 지급: 2025-01-01 2억원, 2025-03-01 3억원. 예측 상한 기준. '
           '예보 4개 중 2개 이상이 경보를 내면 대응해줘')


def test_eligibility_intervals_preserve_a_gap_and_protect_earlier_cash_and_reserves():
    dates = pd.date_range('2026-01-01', periods=3)
    frame = pd.DataFrame(dict(date=dates, horizon=1, observed=[15, 20, 50], previous=[13, 15, 20],
                              predicted=[45, 55, 25]))
    actions = [dict(action='traffic', daily_cost_krw=7, trigger=dict(threshold=55, operator='ge')),
               dict(action='water', daily_cost_krw=5, trigger=dict(threshold=35, operator='le'))]
    releases = [dict(date='2026-01-01', account='shared', amount_krw=1),
                dict(date='2026-01-02', account='shared', amount_krw=11),
                dict(date='2026-01-03', account='water', amount_krw=2)]
    funding = dict(top_up='shared', reserves_krw={'water': 2})
    scenario = dict(funding=funding, releases=releases)
    stats, daily = replay_portfolio(frame, DEFAULT, 14, 'point', actions, 'parallel',
                                    agreement=([frame.copy()], 2), **scenario)
    single_stats, single_daily = replay_portfolio(frame, DEFAULT, 14, 'point', actions, 'parallel', **scenario)
    request = dict(actions=actions, allocation='parallel', budget_krw=14, rules=['point'], **scenario)
    result = dict(rule='point', plan_id='joint_reserved', plan='전용 재원', models=['persistence', 'ridge_pm'],
                  required=2, budget_request=request, stats=stats, daily=daily,
                  baselines={key: dict(label=label, stats=single_stats, daily=single_daily)
                             for key, label in [('persistence', '최신 관측 유지'), ('ridge_pm', '선형 회귀')]})
    settings = dict(mode='minimum', target=1, max_ordinary=1)
    pending = resolve_budget(result, settings)
    assert pending[0] == 'prompt' and pending[2] == (CONFIRM_SHARED,)
    status, value, _ = resolve_budget(result, {**settings, 'confirm_funding': True})
    assert status == 'budget'
    comparison = value['comparison']
    assert (comparison['lower'], comparison['upper'], comparison['final_payment']) == (3, 14, '2026-01-02')
    assert comparison['reserved'] == {'도로 살수': 2}
    agreement = comparison['methods'][AGREEMENT]
    assert agreement['intervals'] == [(5, 8), (12, 14)]
    assert [(outcome_at_budget(agreement, amount).events, outcome_at_budget(agreement, amount).spent)
            for amount in (4, 5, 8, 9, 11, 12, 14)] == [(0, 0), (1, 5), (1, 5), (0, 7), (0, 7), (1, 12), (1, 12)]
    rows = list(csv.DictReader(StringIO(budget_csv(value, '검증').decode('utf-8-sig'))))
    assert len(rows) == 6 and {row['충족 구간 하한(원)'] for row in rows} == {'5', '12'}
    assert {row['고정 전용액'] for row in rows} == {'도로 살수 2원'}
    assert resolve_budget(result, dict(mode='fixed', amount={'amount': 2}))[0] == 'prompt'
    at_cap = resolve_budget(result, dict(mode='fixed', amount={'reference': 'cap'}))
    assert at_cap[0] == 'budget' and at_cap[1]['amount'] == 14


def test_budget_questions_keep_agreement_selected_reference_and_payment_dates(monkeypatch):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))

    def ask(state, question, **options):
        return respond(state, question, inputs, today='2026-11-09', **options)

    entered = ask(None, OPENING)
    assert entered['result'], entered['clarification']
    frozen = deepcopy(entered['result'])
    session = {'cw_state': entered, 'vote-baseline': 'timestral_pm'}
    monkeypatch.setattr(view, 'st', SimpleNamespace(session_state=session))
    active = entered['forecast_context']['replay_choice']
    view._remember_reference(view._view_identity(frozen['seal'], active), 'vote-baseline', ['persistence', 'timestral_pm'])

    def unexpected(*args, **kwargs):
        raise AssertionError('Only the sealed archive and deterministic cash calculations are used')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)
    minimum = ask(entered, OPEN, config=object(), use_llm=True)
    assert '최소 며칠' in minimum['messages'][-1]['content']
    goal = ask(minimum, '고농도일 5일 이상, 평상시 최대 12일')
    assert '마지막 지급액만 조정' in goal['messages'][-1]['content']
    ready = ask(goal, CONFIRM_LAST)
    assert ready['result'] == frozen and ready['revision'] == entered['revision']
    scope = ready['forecast_context']['replay_choice']
    assert scope['reference_model'] == 'timestral_pm'
    assert scope['required'] == 2 and len(scope['models']) == 0 and scope['rule'] is None
    assert 'Timestral' in ready['messages'][-1]['content']
    status, value, _ = resolve(frozen['document'], scope)
    assert status == 'budget'
    comparison = value['comparison']
    assert (comparison['lower'], comparison['upper'], comparison['final_payment']) == (200_000_000, 500_000_000, '2025-03-01')
    assert comparison['fixed_releases'][0]['amount_krw'] == 200_000_000
    assert len(comparison['methods']) == 5 and comparison['target'] == 5 and comparison['max_ordinary'] == 12
    choice = ask(ready, '고농도 첫날에 얼마나 대응했어?', config=object(), use_llm=True)
    assert '어느 금액' in choice['messages'][-1]['content']
    assert choice['forecast_context']['replay_choice']['vote_budget']['amount'] == {'reference': 'choose'}
    episodes = ask(choice, '3억 2천만 원', config=object(), use_llm=True)
    reply = episodes['messages'][-1]['content']
    assert '같은 예산 320,000,000원' in reply and '이틀 안 대응' in reply
    assert episodes['result'] == frozen and episodes['revision'] == entered['revision']
    episode_scope = episodes['forecast_context']['replay_choice']
    assert episode_scope['vote_episode'] and episode_scope['reference_model'] == 'timestral_pm'
    restored = ask(episodes, '고농도 흐름 전의 예산 결과 보기')
    restored_scope = restored['forecast_context']['replay_choice']
    assert 'vote_episode' not in restored_scope and restored_scope['vote_budget'] == episode_scope['vote_budget']
    fixed = ask(ready, '3억 2천만 원이면 두 방식 다 돼?')
    assert '320,000,000원' in fixed['messages'][-1]['content']
    assert fixed['result'] == frozen
    status, result, _ = resolve(frozen['document'], fixed['forecast_context']['replay_choice'])
    assert status == 'budget' and result['amount'] == 320_000_000
    fixed_episode = ask(fixed, 'Timestral과 합의의 고농도 첫날과 이틀 안 대응을 비교해줘')
    assert fixed_episode['messages'][-1]['content'] == reply
    minimum_episode = ask(fixed_episode, '고농도 첫날 3번 대응에 필요한 최소 예산을 계산해줘', config=object(), use_llm=True)
    assert '첫날 대응 3회 이상, 평상시 대응 12일 이하' in minimum_episode['messages'][-1]['content']
    assert minimum_episode['messages'][-1]['content'].count('목표 미달') == 2
    assert ask(minimum_episode, GOAL_BACK)['forecast_context']['replay_choice'] == fixed_episode['forecast_context']['replay_choice']
    assert minimum_episode['result'] == frozen
    chosen_metric = ask(entered, GOAL_OPEN, config=object(), use_llm=True)
    assert '어떤 대응 목표' in chosen_metric['messages'][-1]['content']
    chosen_target = ask(chosen_metric, '지속일 대응')
    assert '몇 회' in chosen_target['messages'][-1]['content']
    choose_payment = ask(chosen_target, '3회')
    assert '마지막 지급액만 조정' in choose_payment['messages'][-1]['content']
    paid = ask(choose_payment, CONFIRM_LAST)
    assert paid['result'] == frozen and '지속일 대응 3회 이상' in paid['messages'][-1]['content']
    capped = ask(paid, '평상시 12일 이하')
    status, value, _ = resolve(frozen['document'], capped['forecast_context']['replay_choice'])
    assert status == 'episode_goal'
    csv_rows = list(csv.DictReader(StringIO(goal_csv(value['minimum'], '당진').decode('utf-8-sig'))))
    assert {row['충족 하한(원)'] for row in csv_rows} == {'200000000', '284000000', '296000000'}
    assert {row['조정 지급일'] for row in csv_rows} == {'2025-03-01'}
    assert [row['충족 하한(원)'] for row in csv_rows if row['방식'] == '두 방식 공통'] == ['284000000', '296000000']
    alternative = ask(capped, '평상시 12일 이하이고 고농도 시작일 2회 이상이면 최소 예산 얼마야?')
    assert '첫날 대응 2회 이상, 평상시 대응 12일 이하' in alternative['messages'][-1]['content']
    higher = ask(alternative, '3회로')
    assert '첫날 대응 3회 이상, 평상시 대응 12일 이하' in higher['messages'][-1]['content']
    change = ask(fixed, '단독 예보는 최신 관측 유지로')
    assert '최신 관측 유지' in change['messages'][-1]['content']
    assert change['forecast_context']['replay_choice']['vote_budget']['amount'] == {'amount': 320_000_000}
    returned = ask(change, RETURN)
    assert 'vote_budget' not in returned['forecast_context']['replay_choice'] and returned['result'] == frozen


def test_fixed_budget_is_a_question_and_amount_reply_needs_the_pending_context():
    assert requested('합의와 단독 예보를 같은 금액으로 비교해줘', None)['amount'] == {'reference': 'choose'}
    pending = requested('같은 금액으로 비교해줘', None)
    assert requested('3.2억', pending)['amount'] == {'amount': 320_000_000}
    assert requested('3.2억', None) is None
    assert requested('예산을 4억원으로 바꿔줘', pending) is None
    assert requested('합의의 최소 예산으로 단독 예보도 돼?', {'mode': 'minimum', 'target': 2})['amount'] == {
        'reference': 'agreement_minimum'}
