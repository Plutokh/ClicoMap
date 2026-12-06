from copy import deepcopy
from csv import DictReader
from dataclasses import replace
from io import StringIO

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.assistant.forecast_notice_search_input import budget_probe
from clicomap.dashboard.forecast_notice_funding_view import export
from clicomap.planning.forecast_advance_commitment import PauseNotice, Service, Terms, replay
from clicomap.reporting.forecast_action_rule_replay import review
from clicomap.reporting.forecast_advance_commitment import _services
from clicomap.reporting.forecast_notice_funding_review import assess, across_models, extend_request, intersect
from clicomap.reporting.forecast_notice_search import Search
from clicomap.reporting.forecast_vote_budget_trace import adjusted_releases
from portfolio_support import ADVANCE_OPENING, resources


def test_only_last_shared_installment_varies_when_extending_the_saved_budget():
    request = dict(budget_krw=100, funding=dict(reserves_krw={'traffic': 20}, top_up='shared'),
                   releases=[dict(date='2026-01-01', account='shared', amount_krw=50),
                             dict(date='2026-01-02', account='traffic', amount_krw=20),
                             dict(date='2026-01-03', account='shared', amount_krw=30)])
    original = deepcopy(request)
    revised = extend_request(request, 100, 160)
    assert adjusted_releases(revised, 120) == [
        *request['releases'][:2], dict(date='2026-01-03', account='shared', amount_krw=50)]
    assert request == original
    assert extend_request({'budget_krw': 100}, 100, 160) == {'budget_krw': 160}
    with pytest.raises(ValueError, match='현재'):
        extend_request(request, 100, 90)
    dedicated = dict(budget_krw=20, funding=dict(reserves_krw={'traffic': 20}, top_up='dedicated'),
                     releases=[dict(date='2026-01-01', account='traffic', amount_krw=20)])
    with pytest.raises(ValueError, match='공통 재원 지급'):
        extend_request(dedicated, 20, 30)


def test_budget_intent_checks_amounts_and_preserves_existing_direct_budget_changes():
    assert budget_probe('예산을 8억원까지 늘리면 목표를 맞출 수 있어?') == (800_000_000, None)
    assert budget_probe('같은 공지 후보에서 예산 8억까지 가능해?') == (800_000_000, None)
    assert budget_probe('예산을 늘리면 목표를 맞출 수 있어?')[0] is None
    assert budget_probe('예산을 5억부터 8억까지 늘리면 목표를 맞출 수 있어?')[0] is None
    assert budget_probe('예산 4억원') is None
    assert budget_probe('8억원이요') is None
    assert budget_probe('8억원이요', followup=True) == (800_000_000, None)


def test_structural_screen_and_common_budget_intersection_keep_disconnected_intervals():
    rows = [dict(dates=('2026-01-01',)), dict(dates=('2026-01-02',))]
    cases = dict(notices=(PauseNotice('traffic', '2026-01-03', '2026-01-03', '2026-01-02'),), rows=rows,
                 settings=Search((('2026-01-01', '2026-01-02'),), None, 1, 2))
    services = [
        Service('2026-01-02', 'traffic', True, True, True, '2026-01-01', True),
        Service('2026-01-03', 'traffic', True, True, True, '2026-01-02'),
    ]

    def forbidden(*args):
        raise AssertionError('Do not enumerate funding when no eligible high day can meet the target')

    terms = {'traffic': Terms(1, 10, 5)}
    impossible = assess(cases, services, terms, 100, 200, '2026-01-01', forbidden)
    assert impossible['feasible'] == 0 and all(row['structural'] and row['eligible_high'] == 0 for row in impossible['cases'])
    services.append(Service('2026-01-04', 'traffic', True, True, True, '2026-01-03'))
    profiled = []

    def profile(notices, goal, ordinary):
        profiled.append(notices)
        return dict(intervals=((110, 120), (150, 160)), maximum_high=1, minimum_ordinary=1)

    first = assess(cases, services, terms, 100, 200, '2026-01-01', profile)
    assert len(profiled) == 1 and len(first['cases']) == 2
    second = assess(cases, services, terms, 100, 200, '2026-01-01',
                    lambda *args: dict(intervals=((115, 130), (155, 170)), maximum_high=1, minimum_ordinary=1))
    combined = across_models({'a': first, 'b': second}, rows)
    assert combined['minimum'] == 115 and combined['feasible'] == 2
    assert all(row['intervals'] == ((115, 120), (155, 160)) for row in combined['cases'])
    assert intersect(((10, 12), (14, 15)), ((12, 14),)) == ((12, 12), (14, 14))
    rows.append(dict(dates=('2026-01-03',)))
    profiled.clear()
    assert assess(cases, services, terms, 100, 200, '2026-01-01', profile)['feasible'] == 3
    assert len(profiled) == 2


def test_archived_notice_budget_followup_explains_empty_and_bounded_common_intervals(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    original = respond(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.', data, today='2026-11-10')
    saved = deepcopy(original['result'])
    doc = saved['document']

    def unexpected(*args, **kwargs):
        raise AssertionError('Budget follow-ups must use the frozen archive without calling a provider')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)

    def ask(state, text, expected='advance'):
        state = respond(state, text, data, today='2026-11-10', use_llm=True, config=object())
        assert state['result'] == saved
        status, value, _ = resolve(doc, state['forecast_context']['replay_choice'])
        assert status == expected, value
        return state, value

    state, _ = ask(original, '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, '
                             '도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?')
    state, _ = ask(state, '공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. '
                          '고농도 최소 12일, 평상시 최대 11일, 취소 비용 최소')
    state, _ = ask(state, '같은 후보 예보별 비교')
    waiting, message = ask(state, '예산을 늘리면 목표를 맞출 수 있어?', expected='prompt')
    assert '어느 총예산까지' in message
    state, result = ask(waiting, '8억원이요')
    missing = result['notice_search']['budget_review']
    assert (missing['lower'], missing['upper'], missing['payment_day']) == (500_000_000, 800_000_000, '2026-03-01')
    assert missing['minimum'] is None and missing['feasible'] == 0
    assert '4개 예보 모두에서 목표를 충족하는 조합이 없습니다' in state['messages'][-1]['content']
    pair = '2026-03-28', '2026-04-02'
    models = next(row for row in missing['cases'] if row['dates'] == pair)['by_model']
    assert models['timestral_pm']['minimum_ordinary'] == 18
    assert models['persistence']['intervals'] == ((500_000_000, 512_999_999),)

    state, _ = ask(state, '공지 후보에서 고농도 최소 9일, 평상시 최대 20일')
    state, result = ask(state, '예산을 8억원까지 늘리면 목표를 맞출 수 있어?')
    search = result['notice_search']
    funding = search['budget_review']
    assert (funding['minimum'], funding['feasible'], result['amount']) == (552_000_000, 12, 500_000_000)
    case = next(row for row in funding['cases'] if row['dates'] == pair)
    assert case['intervals'] == ((552_000_000, 696_999_999),)
    records = list(DictReader(StringIO(export(search).decode('utf-8-sig'))))
    assert any(row['예보'] == '예보 공통' and row['공지일 조합'] == ' / '.join(pair)
               and row['충족 구간 시작(원)'] == '552000000' and row['충족 구간 끝(원)'] == '696999999' for row in records)
    scope = state['forecast_context']['replay_choice']['action_rule_review']
    notices = tuple(replace(item, announced=day) for item, day in zip(search['notices'], pair, strict=True))
    fixed = {amount: [] for amount in (551_999_999, 552_000_000, 696_999_999, 697_000_000)}
    for model in funding['models']:
        rule, = doc['policy_replay']['request']['rules']
        rules = {**dict.fromkeys(result['terms'], rule), **scope['rules']}
        base = review(doc, models=[model], required=1, rules=rules,
                      action_models=dict.fromkeys(result['terms'], model), action_clocks=scope['action_clocks'],
                      archive_horizons=[1, 2])
        request = base['budget_request']
        costs = {row['action']: row['daily_cost_krw'] for row in request['actions']}
        services = _services(doc, base, recheck=True)
        for amount, flags in fixed.items():
            releases = [dict(row, amount_krw=amount - 200_000_000) if row['date'] == '2026-03-01' else row
                        for row in request['releases']]
            exact = replay(services, result['terms'], costs, amount, releases=releases, notice=notices)
            flags.append(exact['high'] >= 9 and exact['ordinary'] <= 20)
    assert [all(flags) for flags in fixed.values()] == [False, True, True, False]
    _, returned = ask(state, '공지일 조합 보기')
    assert 'budget_review' not in returned['notice_search'] and returned['amount'] == 500_000_000
