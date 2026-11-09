import csv
from copy import deepcopy
from datetime import date, timedelta
from io import StringIO
import json

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.assistant.forecast_advance_notice_input import requested
from clicomap.dashboard.forecast_advance_models_view import export as model_export
from clicomap.dashboard.forecast_notice_review_view import export
from clicomap.planning.forecast_advance_commitment import PauseNotice, Service, Terms, replay
from clicomap.reporting.forecast_notice_review import DATED
from portfolio_support import ADVANCE_OPENING, resources


TRAFFIC = '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고'
WATER = '도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?'


def test_multiple_overlapping_notices_cancel_once_and_post_cash_in_date_order():
    origin = date(2026, 4, 1)

    def day(index):
        return (origin + timedelta(days=index)).isoformat()

    terms = {'traffic': Terms(1, 4, 3, refund_delay_days=1), 'water': Terms(2, 6, 5, refund_delay_days=2)}
    costs = {'traffic': 6, 'water': 8}
    services = [Service(day(i), action, i in (2, 4), i in active, True, day(i - terms[action].lead_days))
                for i in range(6) for action, active in (('traffic', (2, 4)), ('water', (2, 3, 4)))]
    first_water = PauseNotice('water', day(2), day(3), day(1))
    second_water = PauseNotice('water', day(3), day(4), day(2))
    traffic = PauseNotice('traffic', day(2), day(2), day(2))
    notices = [second_water, traffic, first_water, first_water]
    result = replay(services, terms, costs, 14, notice=notices)
    assert result == replay(services, terms, costs, 14, notice=list(reversed(notices)))
    rows = {(row['day'], row['action']): row for row in result['rows']}
    assert {(row['action'], row['cancelled_on'], row['refund_credit_day']) for row in rows.values()
            if row['status'] == 'notice_cancelled'} == {('water', day(1), day(3)), ('traffic', day(2), day(3))}
    assert rows[day(3), 'water']['notice_day'] == day(1) and rows[day(4), 'water']['notice_day'] == day(2)
    assert rows[day(4), 'traffic']['decision_available_krw'] == 12 and rows[day(4), 'traffic']['status'] == 'responded'
    cash = {row['date']: row for row in result['balances']}
    assert (cash[day(2)]['pending_refund_krw'], cash[day(3)]['pending_refund_krw']) == (8, 0)
    assert (result['refunded_krw'], result['cancellation_cost_krw'], result['spent_krw']) == (8, 2, 8)


def test_notice_input_understands_complete_clauses_and_preserves_ambiguous_edits():
    for delimiter in (', ', '; ', ' 그리고 ', '. 그리고 '):
        notices, issue = requested(TRAFFIC + delimiter + WATER)
        assert issue is None and [row['action'] for row in notices] == ['traffic', 'water']
    assert requested('4월 1일에 공지해줘', notices)[0] is None
    changed, issue = requested('차량 운행제한 공지일은 3월 31일로 바꿔줘', notices)
    assert issue is None and changed[0]['announced'] == '3월 31일' and changed[1] == notices[1]
    assert requested('추가로 도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?', notices) == (notices, None)
    assert requested(TRAFFIC + ' 그리고 도로 살수는 4월에 중단', notices)[0] is None


def test_archive_multiple_notices_clarify_then_preserve_budget_through_model_comparison(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    first = respond(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.', data, today='2026-11-10')
    saved = deepcopy(first['result'])

    def unexpected(*args, **kwargs):
        raise AssertionError('The existing archive should be reused without a provider')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)

    def ask(state, query):
        next_turn = respond(state, query, data, today='2026-11-10', use_llm=True, config=object())
        assert next_turn['result'] == saved
        return next_turn

    def result(state):
        return resolve(saved['document'], state['forecast_context']['replay_choice'])[:2]

    pending = ask(first, TRAFFIC + ', 도로 살수는 4월 4일부터 5일까지 중단한다고 공지하면?')
    status, prompt = result(pending)
    assert status == 'prompt' and '도로 살수의 4월 4일~5일 중단을 몇 월 며칠' in prompt
    confirmed = ask(pending, '4월 4일')
    status, value = result(confirmed)
    assert status == 'advance'
    review = value['notice_review']
    assert [(row.action, row.announced) for row in review['notices']] == [('traffic', '2026-03-30'), ('water', '2026-04-04')]
    assert review['cancelled'] == 1 and review['retained'] == review['credited'] == 5_000_000
    assert review['balances']['2026-04-03'][DATED]['pending_refund_krw'] == 5_000_000
    water = next(group['dated'] for group in review['rows'] if group['dated'].get('notice_day') == '2026-04-04')
    assert water['status'] == 'decision_refund' and water['hold_krw'] == 0
    _, water_only = result(ask(first, WATER))
    assert water_only['notice_review']['retained'] == 2_000_000
    exported = list(csv.DictReader(StringIO(export(review).decode('utf-8-sig'))))
    assert {(row['조치'], row['공지일']) for row in exported if row['구분'] == '공지 조건'} == {
        ('차량 운행제한', '2026-03-30'), ('도로 살수', '2026-04-04')}
    assert {(row['적용 공지일'], row['환급 예정일']) for row in exported if row['판정'] == '공지 후 예약 취소'} == {
        ('2026-03-30', '2026-04-02')}
    assert {(row['조치'], row['공지 취소 건수'], row['공지 취소 비용(원)'])
            for row in exported if row['구분'] == '공지 조건'} == {('차량 운행제한', '1', '5000000'), ('도로 살수', '0', '0')}
    compared = ask(confirmed, '같은 공지 조건에서 예보별 결과를 비교해줘')
    status, value = result(compared)
    assert status == 'advance'
    model_review = value['model_review']
    assert model_review['amount'] == 500_000_000 and len(model_review['rows']) == 4
    assert model_review['notices'] == review['notices']
    models_csv = list(csv.DictReader(StringIO(model_export(model_review).decode('utf-8-sig'))))
    assert len(models_csv) == 8 and {tuple(row['action'] for row in json.loads(line['공지 목록(JSON)'])) for line in models_csv} == {
        ('traffic', 'water')}
