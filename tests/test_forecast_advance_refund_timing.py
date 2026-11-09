import csv
from copy import deepcopy
from datetime import date, timedelta
from io import StringIO

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.assistant.forecast_advance_refund_input import requested
from clicomap.dashboard.forecast_advance_view import export
from clicomap.planning.forecast_advance_commitment import Revision, Service, Terms, replay
from clicomap.reporting.forecast_advance_commitment import ADVANCE, IMMEDIATE_REFUND
from portfolio_support import resources


def _cases():
    start = date(2026, 3, 1)
    return [Service(day.isoformat(), key, i == 1,
                    (i == 1 and key == 'traffic') or (i >= 1 and key == 'water'),
                    True, (day - timedelta(days=1)).isoformat(), i == 1 and key == 'traffic')
            for i in range(3) for day in [start + timedelta(days=i)] for key in ('traffic', 'water')]


def test_pending_cash_blocks_service_until_actual_credit_day():
    costs = {'traffic': 10, 'water': 5}
    immediate = replay(_cases(), {'traffic': Terms(1, 6, 5), 'water': Terms(0, 0, 0)}, costs, 6)
    delayed = replay(_cases(), {'traffic': Terms(1, 6, 5, refund_delay_days=1), 'water': Terms(0, 0, 0)}, costs, 6)
    assert (immediate['high'], immediate['ordinary']) == (1, 0)
    assert (delayed['high'], delayed['ordinary']) == (0, 1)
    failed, funded = [row for row in delayed['rows'] if row['action'] == 'water'][1:]
    assert (failed['status'], failed['service_available_krw'], failed['service_pending_refund_krw']) == ('service_refund', 0, 5)
    assert failed['service_next_refund_day'] == '2026-03-03'
    assert funded['status'] == 'responded' and funded['service_available_krw'] == 5
    deposit = delayed['rows'][2]
    assert (deposit['refund_credit_day'], deposit['refund_credited_krw']) == ('2026-03-03', 5)
    assert all(row['released_krw'] == row['available_krw'] + row['held_krw'] + row['pending_refund_krw'] + row['spent_krw']
               for row in delayed['balances'])


def test_refund_after_window_remains_pending_to_original_accounts():
    costs = {'traffic': 10, 'water': 5}
    terms = {'traffic': Terms(1, 6, 5, refund_delay_days=3), 'water': Terms(0, 0, 0)}
    policy = dict(reserves_krw={'traffic': 2}, top_up='shared')
    changed = [Revision('traffic', '2026-03-02', 'service', 6, 'full')]
    outcome = replay(_cases(), terms, costs, 6, funding=policy, changes=changed)
    assert (outcome['refunded_krw'], outcome['pending_refund_krw'], outcome['spent_krw']) == (0, 6, 0)
    row = next(row for row in outcome['rows'] if row['day'] == '2026-03-02' and row['action'] == 'traffic')
    assert row['refund_credit_day'] == '2026-03-05' and row['refund_credited_krw'] == 0
    failed = next(row for row in outcome['rows'] if row['day'] == '2026-03-02' and row['action'] == 'water')
    assert failed['service_pending_refund_krw'] == 4 and failed['status'] == 'service_budget'


@pytest.mark.parametrize('text,delays', [
    ('환급은 취소 후 3일 뒤', {'all': 3}),
    ('취소 후 사흘 뒤에 환급해줘', {'all': 3}),
    ('차량 운행제한 환급은 이틀 뒤', {'traffic': 2}),
    ('환급은 당일로 바꿔줘', {'all': 0}),
])
def test_refund_timing_is_grounded_in_calendar_days(text, delays):
    assert requested(text) == (delays, None)
    assert requested('취소 시 500만원 환급') is None
    assert requested('환급은 3영업일 뒤')[0] is None
    assert requested('환급은 45일 뒤')[0] is None


OPENING = ('충남 당진시 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일 대응. '
           '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
           '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
           '예산 5억원, 최신 관측 유지. 분할 지급: 2026-01-01 2억원, 2026-03-01 3억원. 예측 상한 기준. '
           '차량 운행제한은 이틀 전 관측까지, 도로 살수는 전날 관측까지 써서 비교해줘. '
           '차량 운행제한 이틀 전 확정, 예약금 1천만원, 취소 시 500만원 환급. '
           '도로 살수 전날 확정, 예약금 400만원, 취소 시 200만원 환급. '
           '시행일에 전날 관측 예보로 재확인하고 기준 미달이면 취소.')


def test_opening_and_local_followup_compare_exact_same_forecast_and_terms(monkeypatch):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    direct = respond(None, OPENING + ' 환급은 취소 후 3일 뒤.', inputs, today='2026-11-09')
    base = respond(None, OPENING, inputs, today='2026-11-09')
    frozen = deepcopy(base['result'])

    def unexpected(*args, **kwargs):
        raise AssertionError('Use the saved calculation for refund changes')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)

    def ask(state, text):
        result = respond(state, text, inputs, today='2026-11-09', use_llm=True, config=object())
        assert result['result'] == frozen
        return result

    def view(state):
        return resolve(state['result']['document'], state['forecast_context']['replay_choice'])

    delayed = ask(base, '환급은 취소 후 3일 뒤')
    status, outcome, _ = view(delayed)
    assert status == 'advance' and outcome == view(direct)[1]
    assert outcome['refund_delays'] == {'traffic': 3, 'water': 3}
    assert outcome['methods'][IMMEDIATE_REFUND] == view(base)[1]['methods'][ADVANCE]
    proof = ask(delayed, '2026-01-06 근거 보기')
    rows = list(csv.DictReader(StringIO(export(view(proof)[1]).decode('utf-8-sig'))))
    traffic = next(row for row in rows if row['방식'] == '지연 환급 적용' and row['조치'] == '차량 운행제한')
    assert traffic['환급 입금 예정일'] == '2026-01-09' and traffic['분석 기간에 입금된 환급(원)'] == '5000000'
    invalid = ask(delayed, '환급은 3영업일 뒤')
    assert '달력일' in view(invalid)[1]
    assert view(ask(invalid, '환급은 당일로 바꿔줘'))[1] == view(base)[1]
