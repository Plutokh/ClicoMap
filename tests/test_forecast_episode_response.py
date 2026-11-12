import csv
from io import StringIO

from clicomap.reporting.forecast_episode_response import build, export, note, response_dates


def test_episode_denominators_distinguish_calendar_boundaries_and_multiple_actions():
    observed = {'2025-12-31': (40., True), '2026-01-01': (42., True), '2026-01-02': (21., False),
                '2026-01-03': (39., True), '2026-01-04': (20., False), '2026-01-06': (37., True),
                '2026-01-07': (25., False), '2026-01-08': (41., True)}
    doc = {'region': '44270', 'decision': {'operator': 'gt'}, 'daily': [
        {'region': '44270', 'date': '2025-12-31', 'observed': 40., 'event': True, 'onset': True},
    ]}
    served = {'ledger': {'status': 'responded'}}
    dates = response_dates({('2026-01-01', 'traffic'): served, ('2026-01-01', 'water'): served,
                            ('2026-01-04', 'water'): served, ('2026-01-08', 'traffic'): served})
    result = build(doc, observed, {'a': dates})
    assert result['totals'] == dict(first=3, within_two=2, continued=1)
    assert result['unknown'] == 1
    assert result['cases']['a'] == dict(first=1, within_two=1, continued=1)
    assert '다음 날 기록이 없는 시작 1건' in note(result)
    rows = {row['날짜']:row for row in csv.DictReader(StringIO(export(result, {'a': '예보'}, '당진', 100).decode('utf-8-sig')))}
    assert rows['2025-12-31']['다음 고농도일 시행'] == rows['2025-12-31']['이틀 안 대응'] == '1'
    assert rows['2026-01-03']['다음 날 고농도'] == rows['2026-01-03']['이틀 안 대응'] == '0'
    assert rows['2026-01-06']['관측 분류'] == '전날 관측 미확인'
    assert rows['2026-01-08']['당일 시행'] == '1' and rows['2026-01-08']['이틀 안 대응'] == ''


def test_incompatible_observations_do_not_produce_episode_counts():
    observed = {'2026-01-01': (20., False), '2026-01-02': (42., True)}
    doc = {'region': '44270', 'decision': {'operator': 'gt'}, 'daily': [
        {'region': '44270', 'date': '2026-01-02', 'observed': 42., 'event': True, 'onset': False},
    ]}
    assert '일치하지 않습니다' in build(doc, observed, {})['issue']
    doc['decision']['operator'] = 'le'
    assert '초과·이상 기준' in build(doc, observed, {})['issue']
