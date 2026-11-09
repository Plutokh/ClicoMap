from unittest.mock import Mock

import pandas as pd
import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.assistant.forecast_replay_gap import explain
from clicomap.reporting import regional_forecast
from clicomap.reporting.forecast_replay_coverage import ReplayCoverageGap, require_common_days
from portfolio_support import ADVANCE_OPENING, resources


TRAFFIC = '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고'
WATER = '도로 살수는 4월 4일부터 5일까지 중단한다고 공지하면?'


def test_initial_question_keeps_notice_dates_separate_and_retains_the_requested_model_view(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    build = Mock(wraps=regional_forecast.build)
    monkeypatch.setattr(regional_forecast, 'build', build)

    def unexpected(*args, **kwargs):
        raise AssertionError('Opening conditions and re-asking are grounded locally')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)
    question = (ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤. ' + TRAFFIC + ', ' + WATER
                + ' 같은 공지 조건에서 예보별 결과를 비교해줘.')
    before = respond(None, question, data, today='2026-11-10', use_llm=True, config=object())
    assert before['result'] is None and build.call_count == 0
    assert '도로 살수의 4월 4일~5일 중단을 몇 월 며칠' in before['clarification']['prompt']
    assert before['forecast_context']['replay_fields']['window'] == ['2026-01-01', '2026-04-30']
    scope = before['forecast_context']['replay_action_rule_draft']['advance']
    assert scope['notice_models'] and len(scope['notice_query']) == 2
    finished = respond(before, '4월 4일', data, today='2026-11-10', use_llm=True, config=object())
    assert finished['result'] and build.call_count == 1
    doc = finished['result']['document']
    assert (doc['start'], doc['end']) == ('2026-01-01', '2026-04-30')
    assert doc['policy_replay']['request']['budget_krw'] == 500_000_000
    assert all('closed_windows' not in rule for rule in doc['policy_replay']['request']['availability'].values())
    status, value, _ = resolve(doc, finished['forecast_context']['replay_choice'])
    assert status == 'advance'
    assert value['notice_review']['cancelled'] == 1 and len(value['model_review']['rows']) == 4
    assert [(row.action, row.announced) for row in value['model_review']['notices']] == [
        ('traffic', '2026-03-30'), ('water', '2026-04-04')]


def test_archive_gap_offers_only_spans_containing_notice_and_service_dates():
    window = '2025-01-01', '2025-01-07'
    rows = pd.DataFrame([dict(date=pd.Timestamp(f'2025-01-{day:02}'), model='baseline', horizon=1,
                              observed=22, predicted=20, lower=14, upper=26) for day in (1, 2, 3, 5, 6, 7)])
    with pytest.raises(ReplayCoverageGap) as error:
        require_common_days(rows, *window, [(1, 'baseline')])
    draft = dict(advance=dict(notice_query=[
        dict(action='traffic', announced='1월 5일', first='1월 6일', last=None),
        dict(action='water', announced='1월 5일', first='1월 7일', last=None),
    ]))
    assert explain(error.value, {}, draft, window)[1] == ('2025-01-05–2025-01-07',)
    draft['advance']['notice_query'][0]['announced'] = '1월 3일'
    prompt, choices = explain(error.value, {}, draft, window)
    assert not choices and '중단 공지·시행일 2025-01-03' in prompt
