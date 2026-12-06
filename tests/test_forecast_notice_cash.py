import csv
from datetime import date, timedelta
from io import StringIO

from streamlit.testing.v1 import AppTest

from clicomap.assistant.forecast_notice_day_question import from_operation, requested
from clicomap.planning.forecast_advance_commitment import PauseNotice, Service, Terms, prepare_replay, replay
from clicomap.reporting.forecast_notice_cash_evidence import export, preferred, summary


def test_cash_check_preserves_the_saved_case_and_disambiguates_date_and_edits():
    scope = {'notice_weight': True}
    first = requested('후보 7번에서 1월 3일은 왜 예산이 부족했어?', scope)
    assert first['notice_day'] == {'case': 7, 'parts': [1, 3], 'cash': True}
    assert requested('1월 5일', first)['notice_day'] == {'case': 7, 'parts': [1, 5], 'cash': True}
    ordinary = requested('후보 7번에서 1월 3일 판단 근거', scope)
    assert requested('1월 5일', ordinary)['notice_day'] == {'case': 7, 'parts': [1, 5]}
    operation = {'notice_scope': scope, 'forecast_operation_pair': {'case': 2, 'models': ['one', 'two']}}
    assert from_operation('그날은 왜 예산이 부족했어?', operation)['notice_day'] == {
        'parts': [], 'cash': True, 'case': 2, 'models': ['one', 'two'],
    }
    assert from_operation('1월 3일은 왜 예산이 부족했어? 예산 5억원으로 바꿔줘', operation) is None
    selected = from_operation('2026-01-03 도로 살수 예산 흐름 보기', operation)
    assert selected['notice_day']['action'] == 'water'


def test_cash_check_matches_eligible_accounts_at_each_stage_and_exports_plain_reasons():
    target = '2026-01-03'
    costs = {'traffic': 10, 'water': 8}
    terms = {'traffic': Terms(2, 8, 4, refund_delay_days=2), 'water': Terms(1, 4, 0)}
    days = [date(2026, 1, day) for day in range(1, 7)]
    services = [Service(day.isoformat(), action, day.day == 3, day.day == 3, True,
                        (day - timedelta(days=2)).isoformat()) for day in days for action in costs]
    funding = dict(reserves_krw={'traffic': 8}, top_up='shared')
    releases = [dict(date=day, amount_krw=amount, account=account)
                for day, account, amount in (('2026-01-01', 'shared', 10), ('2026-01-01', 'traffic', 4),
                                             ('2026-01-06', 'shared', 12), ('2026-01-06', 'traffic', 4))]
    notice = PauseNotice('traffic', target, target, target)
    options = dict(funding=funding, releases=releases)
    run = prepare_replay(services, terms, costs, notice=notice)
    stored = run(30, **options)
    traced = run(30, evidence_day=target, **options)
    assert traced == replay(services, terms, costs, 30, notice=notice, evidence_day=target, **options)
    checks = {row['action']: row.pop('cash_evidence') for row in traced['rows'] if 'cash_evidence' in row}
    assert traced == stored
    assert checks['water'] == {
        'decision': dict(date='2026-01-02', accounts=('shared',), required_krw=4, paid_krw=10, unreleased_krw=12,
                         available_krw=6, held_self_krw=0, held_other_krw=4, pending_refund_krw=0, spent_krw=0),
        'service': dict(date=target, accounts=('shared',), required_krw=4, paid_krw=10, unreleased_krw=12,
                        available_krw=2, held_self_krw=4, held_other_krw=0, pending_refund_krw=2, spent_krw=2),
    }
    assert checks['traffic']['decision']['accounts'] == ('traffic', 'shared')
    assert 'service' not in checks['traffic']
    water = next(row for row in stored['rows'] if row['day'] == target and row['action'] == 'water')
    assert water['status'] == 'service_refund'
    group = {'models': [{'model_label': '예보 A', 'ledger': dict(water, cash_evidence=checks['water'])},
                        {'model_label': '예보 B', 'ledger': {'status': 'rule'}}]}
    value = {'day': target, 'case': {'index': 1}, 'observed': 55.0}
    alternatives = {(target, 'traffic'): {'models': [{'ledger': {'status': 'calendar'}}]}, (target, 'water'): group}
    assert preferred(alternatives) == (target, 'water')
    assert preferred(alternatives, 'traffic') == (target, 'traffic')
    text = summary({(target, 'water'): group})
    assert '시행일에 환급 대기' in text and '경보 기준 미충족' in text
    assert '2원을 쓸 수 있었습니다' in text and '4원이 필요했고' in text
    rows = list(csv.DictReader(StringIO(export(value, group, 'water', 30).decode('utf-8-sig'))))
    assert rows[0]['다른 조치·날짜 예약금(원)'] == '4' and rows[1]['환급 대기액(원)'] == '2'
    assert rows[1]['이 시행 건 예약금(원)'] == '4' and rows[2]['가용액(원)'] == ''

    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.forecast_notice_cash_view import render\n'
                              'render(st.session_state.value, st.session_state.group, "water", 30, "cash")',
                              default_timeout=60)
    app.session_state['value'] = value
    app.session_state['group'] = group
    app.run()
    assert not app.exception
    assert app.segmented_control[0].value == 'service'
    assert [button.label for button in app.get('download_button')] == ['예산 흐름 CSV']
