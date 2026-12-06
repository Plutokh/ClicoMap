from datetime import date, timedelta
from unittest.mock import Mock

import pytest

from clicomap.planning import forecast_advance_commitment as advance


def test_prepared_schedule_reuses_fixed_dates_and_isolates_returned_ledgers(monkeypatch):
    days = [date(2026, 2, 1) + timedelta(days=offset) for offset in range(6)]
    costs = {'traffic': 9, 'water': 6}
    terms = {'traffic': advance.Terms(2, 4, 3, refund_delay_days=2), 'water': advance.Terms(1, 3, 2)}
    services = [advance.Service(day.isoformat(), action, day.day in (2, 5), True, True,
                                (day - timedelta(days=2)).isoformat(), (day.day, action) == (5, 'traffic'))
                for day in days for action in costs]
    changes = (advance.Revision('traffic', '2026-02-02', 'decision', hold_krw=5),)
    notices = (advance.PauseNotice('traffic', '2026-02-04', '2026-02-04', '2026-02-03'),)
    funding = dict(reserves_krw={'traffic': 5}, top_up='shared')

    def payments(amount):
        return [dict(date='2026-02-01', amount_krw=5, account='traffic'),
                dict(date='2026-02-02', amount_krw=amount - 5, account='shared')]

    reference = {amount: advance.replay(services, terms, costs, amount, funding=funding, releases=payments(amount),
                                       changes=changes, notice=notices, flexible_after='2026-02-02', exclusive=True)
                 for amount in (7, 24, 39)}
    register = Mock(wraps=advance._register)
    monkeypatch.setattr(advance, '_register', register)
    prepared = advance.prepare_replay(reversed(services), terms, costs, changes=changes, notice=notices)

    def run(amount):
        return prepared(amount, funding=funding, releases=payments(amount), flexible_after='2026-02-02', exclusive=True)

    first = run(24)
    assert first == reference[24]
    first['rows'][0]['status'] = 'tampered'
    next(row['applied_revisions'] for row in first['rows'] if row.get('applied_revisions')).clear()
    first['balances'].clear()
    costs.clear()
    terms.clear()
    with pytest.raises(ValueError, match='전용 재원'):
        prepared(4, funding=funding)
    assert [run(amount) for amount in (7, 39, 24)] == [reference[amount] for amount in (7, 39, 24)]
    assert register.call_count == 1
