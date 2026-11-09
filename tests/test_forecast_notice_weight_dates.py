import csv
from copy import deepcopy
from io import StringIO

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve as action_resolve
from clicomap.assistant.forecast_notice_response_weight_input import resolve
from clicomap.dashboard.forecast_notice_weight_dates_view import export
from clicomap.planning.documents import fingerprint
from clicomap.reporting.forecast_notice_weight_dates import compact, compare, default_pair
from portfolio_support import ADVANCE_OPENING, resources


def test_equal_counts_can_mask_different_response_dates_and_cash_timing():
    first, second = ('2026-03-01',), ('2026-03-02',)
    observations = {'2026-03-06': (45.0, True), '2026-03-08': (52.0, True), '2026-03-09': (20.0, False)}

    def candidate(notices, served, cancelled, refund):
        rows = [dict(day=served, action='traffic', status='responded', spent_krw=20),
                dict(day='2026-03-09', action='water', status='notice_cancelled', hold_krw=4,
                     spent_krw=2, refund_krw=2, refund_credited_krw=2, cancelled_on=cancelled, refund_credit_day=refund)]
        forecast = dict(model=None, missed=1, ordinary=0, spending=22, trace=compact({'rows': rows}))
        return dict(dates=notices, forecasts=[forecast])

    a = candidate(first, '2026-03-06', '2026-03-06', '2026-03-08')
    b = candidate(second, '2026-03-08', '2026-03-07', '2026-03-09')
    report = dict(eligible=[a, b], leaders=[a, b], observations=observations, high=2)
    assert default_pair(report) == [a, b]
    same_as_first = dict(a, dates=('2026-02-28',))
    assert default_pair(dict(report, leaders=[a, same_as_first, b])) == [a, b]
    results = compare(report, first, second)
    result, = results
    assert (result['gained_high'], result['lost_high'], result['before'], result['after']) == (1, 1, 22, 22)
    assert [row['action_changed'] for row in result['rows']] == [True, True, False]
    assert result['rows'][-1]['before']['refund_credit_day'] == '2026-03-08'
    assert result['rows'][-1]['after']['refund_credit_day'] == '2026-03-09'
    rows = list(csv.DictReader(StringIO(export(results, first, second, '합성 자료', 50).decode('utf-8-sig'))))
    assert len(rows) == 4 and rows[0]['기준일 추가'] == '1'
    assert rows[-1]['둘째 조합 환급 예정일'] == '2026-03-09' and rows[-1]['둘째 조합 상태'] == '공지로 예약 취소'
    with pytest.raises(ValueError, match='서로 다른'):
        compare(report, first, first)
    bad = deepcopy(report)
    bad['eligible'][0]['forecasts'][0]['spending'] += 1
    with pytest.raises(ValueError, match='기간 합계'):
        compare(bad, first, second)


def test_date_comparison_keeps_the_budget_and_does_not_rerun_notice_replay(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    cached = {}

    def resolver(doc, choice):
        key = fingerprint(choice)
        if key not in cached:
            cached[key] = action_resolve(doc, choice)
        return cached[key]

    def ask(state, question):
        return respond(state, question, data, today='2026-11-10', use_llm=state is not None,
                       config=object() if state is not None else None, action_review_resolver=resolver)

    state = ask(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.')
    original = deepcopy(state['result'])

    def forbidden(*args, **kwargs):
        raise AssertionError('Use saved forecasts and local parsing')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    for question in (
        '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, 도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?',
        '공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. 고농도 최소 9일, 평상시 최대 20일',
        '같은 후보 예보별 비교',
        '예산을 8억원까지 늘리면 목표를 맞출 수 있어?',
        '고농도일을 놓치는 게 평상시 시행보다 두 배 더 부담이면 뭐가 나아?',
        '최소 충족 예산으로',
    ):
        state = ask(state, question)
        assert state['result'] == original
    count = len(cached)
    state = ask(state, '동률인 공지일 조합은 실제 대응 날짜도 같아?')
    scope = state['forecast_context']['replay_choice']
    assert scope['compare_notice_dates'] and scope['notice_amount'] == 552_000_000 and len(cached) == count
    assert state['result'] == original and '552,000,000원' in state['messages'][-1]['content']
    status, report, _ = resolve(original['document'], scope, resolver)
    assert status == 'result' and len(report['leaders']) == 6 and len(report['observations']) == 120
    pair = default_pair(report)
    results = compare(report, pair[0]['dates'], pair[1]['dates'])
    assert len(results) == 4 and all(len(case['forecasts'][0]['trace']) > 0 for case in pair)
    assert len(cached) == count
