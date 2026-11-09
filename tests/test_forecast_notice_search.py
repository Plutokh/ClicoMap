import csv
from copy import deepcopy
from io import StringIO

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.assistant.forecast_notice_search_input import requested, resolve as resolve_dates
from clicomap.dashboard.forecast_notice_search_view import export, scenario_question
from clicomap.planning.forecast_advance_commitment import PauseNotice
from clicomap.reporting.forecast_notice_review import DATED
from portfolio_support import ADVANCE_OPENING, resources


NOTICE_QUESTION = ('차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, '
                   '도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?')
CANDIDATES = ('공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. '
              '고농도 최소 12일, 평상시 최대 11일, 취소 비용 최소')


def test_candidate_date_clauses_reject_ambiguous_scopes_and_preserve_saved_limits():
    parsed, issue = requested(CANDIDATES)
    assert issue is None and parsed['objective'] == 'fee'
    changed, issue = requested('공지 후보에서 고농도 최소 13일로 바꿔줘', parsed)
    assert issue is None and changed == {**parsed, 'min_high': 13}
    assert requested('공지일 후보 비교: 도로 살수 4월 1일, 고농도 최대 3일')[0] is None
    assert requested('공지일 후보 비교: 도로 살수 4월 1일, 취소 비용 최소, 순집행액 최소')[0] is None
    water = [PauseNotice('water', '2026-04-04', '2026-04-04', '2026-04-03'),
             PauseNotice('water', '2026-04-10', '2026-04-10', '2026-04-06')]
    window = ('2026-03-01', '2026-04-30')
    ambiguous, _ = requested('공지일 후보 비교: 도로 살수 4월 1일 및 4월 3일')
    with pytest.raises(ValueError, match='중단 시작일'):
        resolve_dates(ambiguous, water, window)
    directed, issue = requested('도로 살수 4월 4일 중단 건의 공지일 후보는 4월 1일 및 4월 3일 비교해줘')
    assert issue is None and resolve_dates(directed, water, window).dates == (
        ('2026-04-01', '2026-04-03'), ('2026-04-06',))
    invalid, _ = requested('공지일 후보 비교: 도로 살수 4월 4일 중단 건 공지일은 4월 4일부터 5일까지')
    with pytest.raises(ValueError, match='2026-04-04까지'):
        resolve_dates(invalid, water, window)
    over, _ = requested('공지일 후보 비교: 도로 살수 4월 4일 중단 건 3월 15일부터 28일까지, '
                        '도로 살수 4월 10일 중단 건 3월 15일부터 28일까지')
    with pytest.raises(ValueError, match='64개 이하'):
        resolve_dates(over, water, window)


def test_saved_notice_search_exact_rank_export_and_followup(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    first = respond(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.', data, today='2026-11-10')
    frozen = deepcopy(first['result'])

    def unexpected(*args, **kwargs):
        raise AssertionError('Candidate dates must reuse the archived forecast and saved policy')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)

    def ask(state, text):
        current = respond(state, text, data, today='2026-11-10', use_llm=True, config=object())
        assert current['result'] == frozen
        return current

    def read(state):
        status, value, _ = resolve(frozen['document'], state['forecast_context']['replay_choice'])
        assert status == 'advance', value
        return value

    saved = ask(first, NOTICE_QUESTION)
    searched = ask(saved, CANDIDATES)
    value = read(searched)
    review = value['notice_search']
    assert value['amount'] == 500_000_000 and review['baseline']['fee_krw'] == 5_000_000
    assert len(review['rows']) == review['feasible'] == 12 and review['tied'] == 4
    assert [(row['fee_krw'], row['dates']) for row in review['rows']][:4] == [
        (0, ('2026-03-28', '2026-04-02')), (0, ('2026-03-28', '2026-04-03')),
        (0, ('2026-03-29', '2026-04-02')), (0, ('2026-03-29', '2026-04-03'))]
    for row in review['rows']:
        independent = read(ask(saved, scenario_question(review['notices'], row['dates'])))['notice_review']
        assert independent['stats'][DATED] == {key: row[key] for key in ('high', 'ordinary', 'spent_krw')}
        assert row['fee_krw'] == independent['retained']
    csv_rows = list(csv.DictReader(StringIO(export(review, value['amount']).decode('utf-8-sig'))))
    assert len(csv_rows) == 13 and csv_rows[0]['구분'] == '기존 일정'
    assert csv_rows[1]['공지 1 공지일'] == '2026-03-28' and csv_rows[1]['공지 취소 비용(원)'] == '0'
    stricter = ask(searched, '공지 후보에서 고농도 최소 13일로 바꿔줘')
    impossible = read(stricter)['notice_search']
    assert impossible['feasible'] == impossible['tied'] == 0 and len(impossible['rows']) == 12
    followed = read(ask(searched, scenario_question(review['notices'], review['rows'][0]['dates'])))
    assert 'notice_search' not in followed and followed['notice_review']['retained'] == 0
