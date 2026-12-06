import csv
from copy import deepcopy
from datetime import date, timedelta
from io import StringIO

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.assistant.forecast_advance_notice_input import requested
from clicomap.dashboard.forecast_notice_review_view import export
from clicomap.planning.forecast_advance_commitment import PauseNotice, Service, Terms, replay
from clicomap.reporting.forecast_notice_review import DATED, EARLY
from portfolio_support import ADVANCE_OPENING, resources


START = date(2026, 4, 1)
NOTICE = PauseNotice('water', '2026-04-03', '2026-04-03', '2026-04-02')


def _services(traffic_lead, traffic_days):
    return [Service(day.isoformat(), action, index == 2, active, True, (day - timedelta(days=lag)).isoformat())
            for index in range(4) for day in (START + timedelta(days=index),)
            for action, active, lag in (('water', index == 2, 2), ('traffic', index in traffic_days, max(1, traffic_lead)))]


def _row(result, day, action):
    return next(row for row in result['rows'] if (row['day'], row['action']) == (day, action))


def test_early_cancellation_changes_receipts_and_available_cash():
    services = _services(0, (1, 2))
    terms = {'water': Terms(2, 6, 5, refund_delay_days=1), 'traffic': Terms(0, 0, 0)}
    costs = {'water': 8, 'traffic': 5}
    normal = replay(services, terms, costs, 6)
    paused = replay(services, terms, costs, 6, notice=NOTICE)
    deposit = _row(paused, '2026-04-03', 'water')
    assert (deposit['status'], deposit['decision_day'], deposit['cancelled_on']) == (
        'notice_cancelled', '2026-04-01', '2026-04-02')
    assert (deposit['hold_krw'], deposit['spent_krw'], deposit['refund_credit_day'], deposit['refund_credited_krw']) == (
        6, 1, '2026-04-03', 5)
    blocked = _row(paused, '2026-04-02', 'traffic')
    assert (blocked['status'], blocked['service_pending_refund_krw'], blocked['service_next_refund_day']) == (
        'service_refund', 5, '2026-04-03')
    assert _row(normal, '2026-04-03', 'traffic')['status'] == 'service_refund'
    assert _row(paused, '2026-04-03', 'traffic')['status'] == 'responded'
    for row in paused['balances']:
        assert row['released_krw'] == row['available_krw'] + row['held_krw'] + row['pending_refund_krw'] + row['spent_krw']
    dedicated = dict(reserves_krw={'water': 5}, top_up='shared')
    split = replay(services, terms, costs, 6, notice=NOTICE, funding=dedicated)
    assert split['refunded_krw'] == 5
    assert split['spending_by_account'] == {'water': 1, 'shared': 0}
    assert _row(split, '2026-04-03', 'traffic')['service_available_krw'] == 1


def test_same_day_notice_precedes_booking_and_releases_an_exclusive_slot():
    services = _services(1, (2,))
    terms = {'water': Terms(2, 6, 5), 'traffic': Terms(1, 2, 0)}
    costs = {'water': 8, 'traffic': 5}
    normal = replay(services, terms, costs, 6, exclusive=True)
    paused = replay(services, terms, costs, 6, exclusive=True, notice=NOTICE)
    assert _row(normal, '2026-04-03', 'traffic')['status'] == 'priority'
    assert _row(paused, '2026-04-03', 'traffic')['status'] == 'responded'
    assert _row(paused, '2026-04-03', 'water')['refund_credit_day'] == '2026-04-02'
    same_day = PauseNotice('water', NOTICE.start, NOTICE.end, '2026-04-01')
    avoided = replay(services, terms, costs, 6, exclusive=True, notice=same_day)
    water = _row(avoided, '2026-04-03', 'water')
    assert (water['status'], water['hold_krw'], water.get('cancelled_on')) == ('notice_avoided', 0, None)
    with pytest.raises(ValueError, match='공지일은'):
        replay(services, terms, costs, 6, notice=PauseNotice('water', NOTICE.start, NOTICE.end, '2026-04-04'))


@pytest.mark.parametrize('query', (
    '도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?',
    '4월 4일에 공지하고 도로 살수는 4월 4일부터 5일까지 중단',
    '그럼 도로 살수 4월 4일에 통보, 4월 4일부터 5일까지 중단',
))
def test_notice_grammar_separates_both_dates(query):
    fields, issue = requested(query)
    assert not issue and fields['action'] == 'water'
    assert fields['first'] == fields['announced'] == '4월 4일'
    assert fields['last'] == '5일'


def test_archived_notice_followup_preserves_inputs_and_exports_cash_evidence(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    first = respond(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.', data, today='2026-11-10')
    saved = deepcopy(first['result'])

    def unexpected(*args, **kwargs):
        raise AssertionError('The notice comparison should use only the saved forecasts and no provider')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)

    def ask(state, query):
        return respond(state, query, data, today='2026-11-10', use_llm=True, config=object())

    late = ask(first, '도로 살수는 4월 4일부터 5일까지 중단한다고 4월 5일에 공지하면?')
    status, prompt, _ = resolve(saved['document'], late['forecast_context']['replay_choice'])
    assert status == 'prompt' and '공지일이 중단 시작일보다 늦습니다' in prompt
    revised = ask(late, '그럼 4월 4일에 공지해줘')
    assert revised['result'] == saved
    status, value, _ = resolve(saved['document'], revised['forecast_context']['replay_choice'])
    assert status == 'advance'
    review = value['notice_review']
    assert (review['cancelled'], review['retained'], review['credited'], review['pending']) == (1, 2_000_000, 2_000_000, 0)
    cash = review['balances']
    assert cash['2026-04-04'][DATED]['pending_refund_krw'] - cash['2026-04-04'][EARLY]['pending_refund_krw'] == 2_000_000
    assert (cash['2026-04-07'][EARLY]['available_krw'], cash['2026-04-07'][DATED]['available_krw']) == (2_000_000, 10_000_000)
    row = next(group for group in review['rows'] if group['dated']['status'] == 'notice_cancelled')
    assert row['dated']['decision_day'] == '2026-04-03' and row['early']['hold_krw'] == 0
    assert row['dated']['refund_credit_day'] == '2026-04-07'
    focus = ask(revised, '4월 7일 근거 보기')
    status, detailed, _ = resolve(saved['document'], focus['forecast_context']['replay_choice'])
    assert status == 'advance' and detailed['focus'] == '2026-04-07'
    rows = list(csv.DictReader(StringIO(export(detailed['notice_review'], detailed['focus']).decode('utf-8-sig'))))
    assert any(row['판정'] == '공지 후 예약 취소' and row['취소일'] == '2026-04-04' and row['기간 내 입금액(원)'] == '2000000'
               for row in rows)
    assert {row['날짜'] for row in rows if row['구분'] == '일 마감'} == {'2026-04-07'}
    restored = ask(focus, '사전 확정 결과')
    _, regular, _ = resolve(saved['document'], restored['forecast_context']['replay_choice'])
    assert 'notice_review' not in regular and restored['result'] == saved
    missing = ask(restored, '도로 살수는 4월 4일부터 5일까지 중단한다고 공지하면?')
    status, prompt, _ = resolve(saved['document'], missing['forecast_context']['replay_choice'])
    assert status == 'prompt' and '몇 월 며칠에 공지' in prompt
    short = ask(missing, '4월 4일')
    status, repeated, _ = resolve(saved['document'], short['forecast_context']['replay_choice'])
    assert status == 'advance' and repeated['notice_review'] == review
