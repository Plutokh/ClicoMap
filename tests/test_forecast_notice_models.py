import csv
from copy import deepcopy
from io import StringIO

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.dashboard.forecast_advance_models_view import _policy_rows, export
from portfolio_support import ADVANCE_OPENING, resources


@pytest.mark.parametrize(('year', 'expected'), (
    ('2025', {'timestral_pm': (11, 12, 494, 0), 'boosted_pm': (10, 16, 495, 0),
              'ridge_pm': (8, 14, 495, 0), 'persistence': (13, 12, 494, 0)}),
    ('2026', {'timestral_pm': (10, 13, 494, 1), 'boosted_pm': (12, 12, 492, 0),
              'ridge_pm': (8, 11, 492, 0), 'persistence': (12, 11, 495, 1)}),
))
def test_notice_conditions_remain_fixed_across_archived_models(year, expected, monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    original = respond(None, ADVANCE_OPENING.replace('2026', year) + ' 환급은 취소 후 3일 뒤.',
                       data, today='2026-11-10')
    saved = deepcopy(original['result'])

    def unexpected(*args, **kwargs):
        raise AssertionError('Notice comparison must reuse the verified archive')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)

    def ask(state, query):
        next_turn = respond(state, query, data, today='2026-11-10', use_llm=True, config=object())
        assert next_turn['result'] == saved
        return next_turn

    notice = ask(original, '도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?')
    compared = ask(notice, '같은 공지 조건에서 예보별 결과를 비교해줘')
    status, value, _ = resolve(saved['document'], compared['forecast_context']['replay_choice'])
    assert status == 'advance'
    review = value['model_review']
    assert [notice.announced for notice in review['notices']] == [f'{year}-04-04']
    assert review['horizons'] == [1, 2] and review['amount'] == 500_000_000
    assert set(review['omitted']) == {'기존 기상 선택'}
    by_model = {row['model']: row for row in review['rows']}
    assert {model: (row['after']['high'], row['after']['ordinary'], row['after']['spent_krw'] // 1_000_000,
                    row['cancellation']['cancelled']) for model, row in by_model.items()} == expected
    assert all(row['cancellation']['retained'] == row['cancellation']['credited'] == row['cancellation']['cancelled'] * 2_000_000
               for row in by_model.values())
    assert all(metric['cpu_ms'] > 0 and metric['n'] == review['event_days'] and 0 <= metric['coverage'] <= 1
               for row in by_model.values() for metric in row['metrics'].values())
    assert all(cell['순집행액'].count('→') == 2 for cell in _policy_rows(review))
    exported = list(csv.DictReader(StringIO(export(review).decode('utf-8-sig'))))
    assert len(exported) == 8 and {row['공지일'] for row in exported} == {f'{year}-04-04'}
    assert all(row['예약 전 공지 순집행액(원)'] and row['지정일 공지 순집행액(원)']
               and row['기존 일정 순집행액(원)'] and row['지정일 공지 취소 비용(원)'] for row in exported)
    back = ask(compared, '중단 공지 비교')
    _, restored, _ = resolve(saved['document'], back['forecast_context']['replay_choice'])
    assert 'model_review' not in restored and restored['notice_review'] == value['notice_review']
