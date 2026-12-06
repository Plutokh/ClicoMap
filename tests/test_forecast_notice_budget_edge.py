from copy import deepcopy
from csv import DictReader
from io import StringIO

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.assistant.forecast_notice_budget_edge_input import BACK, question, requested
from clicomap.dashboard.forecast_notice_budget_edge_view import export
from clicomap.reporting.forecast_notice_budget_edge import boundaries, build
from clicomap.reporting.forecast_notice_search import Search
from portfolio_support import ADVANCE_OPENING, resources


def test_boundary_requests_are_scoped_to_the_saved_limits_and_exact_case_numbers():
    assert requested('왜 예산을 더 늘리면 목표를 못 맞춰?') == dict(direction='exit')
    assert requested('왜 이 금액부터 목표를 맞춰?') == dict(direction='entry')
    assert requested(question(5, 12, 'exit')) == dict(direction='exit', case=5, interval=12)
    assert requested('예산을 8억원까지 늘리면 목표를 맞출 수 있어?') is None
    case = dict(index=1, dates=('2026-01-01',), intervals=((100, 121), (140, 200)))
    budget = dict(lower=100, upper=200, cases=[case], minimum=100)
    assert list(boundaries(case, budget)) == [dict(interval=1, direction='exit', amounts=(121, 122)),
                                             dict(interval=2, direction='entry', amounts=(139, 140))]
    review = dict(budget_review=budget, settings=Search((), None, 1, 2), notices=())

    def forbidden(*args):
        raise AssertionError('The default global minimum is already at the checked floor')

    with pytest.raises(ValueError, match='검토한 예산 범위 안에서'):
        build(review, dict(direction='entry'), forbidden)


def test_archived_budget_edges_replay_observed_dates_with_matching_policy_conditions(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    original = respond(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.', data, today='2026-11-10')
    saved = deepcopy(original['result'])

    def forbidden(*args, **kwargs):
        raise AssertionError('Budget-edge evidence should use the saved forecast and observation archive')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)

    def ask(state, text, expected='advance'):
        state = respond(state, text, data, today='2026-11-10', use_llm=True, config=object())
        assert state['result'] == saved
        status, value, options = resolve(saved['document'], state['forecast_context']['replay_choice'])
        assert status == expected, value
        return state, value, options

    state, _, _ = ask(original, '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, '
                                '도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?')
    state, _, _ = ask(state, '공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. '
                             '고농도 최소 9일, 평상시 최대 20일, 취소 비용 최소')
    state, _, _ = ask(state, '같은 후보 예보별 비교')
    state, result, _ = ask(state, '예산을 8억원까지 늘리면 목표를 맞출 수 있어?')
    initial = result['notice_search']['budget_review']
    case = next(row for row in initial['cases'] if row['dates'] == ('2026-03-28', '2026-04-02'))

    state, result, _ = ask(state, '왜 이 금액부터 목표를 맞춰?')
    entry = result['notice_search']['budget_edge']
    assert entry['amounts'] == (551_999_999, 552_000_000)
    assert '미충족에서 충족' in state['messages'][-1]['content']
    limiting, = [row for row in entry['comparisons'] if row['limiting']]
    assert limiting['model'] == 'ridge_pm' and (limiting['before']['high'], limiting['after']['high']) == (8, 9)
    gain, = [row for row in limiting['rows'] if row['changed_service']]
    assert (gain['day'], gain['action'], gain['high']) == ('2026-03-30', 'traffic', True)
    assert gain['before']['status'] == 'service_budget' and gain['after']['status'] == 'responded'

    state, result, _ = ask(state, question(case['index'], 1, 'exit'))
    search = result['notice_search']
    edge = search['budget_edge']
    assert edge['amounts'] == (696_999_999, 697_000_000)
    limiting, = [row for row in edge['comparisons'] if row['limiting']]
    assert limiting['model'] == 'timestral_pm' and (limiting['before']['ordinary'], limiting['after']['ordinary']) == (20, 21)
    gain, = [row for row in limiting['rows'] if row['changed_service']]
    assert (gain['day'], gain['action'], gain['high']) == ('2026-04-13', 'traffic', False)
    assert gain['before']['status'] == 'decision_refund' and gain['after']['status'] == 'responded'
    assert 0 < gain['observed'] < 35
    csv_rows = list(DictReader(StringIO(export(edge, search['settings'], initial['payment_day']).decode('utf-8-sig'))))
    evidence, = [row for row in csv_rows if row['예보'] == 'Timestral PM' and row['시행일'] == '2026-04-13']
    assert evidence['비교 후 예산(원)'] == '697000000' and evidence['전 판정'] == '확정일에 환급 대기'
    assert evidence['후 판정'] == '시행' and evidence['전 확정 전 잔액(원)']

    state, prompt, options = ask(state, question(64, 1, 'exit'), 'prompt')
    assert '검토한 예산 범위' in prompt and BACK in options
    _, returned, _ = ask(state, BACK)
    assert returned['notice_search']['budget_review'] == initial and 'budget_edge' not in returned['notice_search']
