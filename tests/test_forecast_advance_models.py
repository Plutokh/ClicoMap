import csv
from copy import deepcopy
from io import StringIO

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.dashboard.forecast_advance_models_view import export
from portfolio_support import ADVANCE_OPENING, resources


def test_forecast_comparison_keeps_payout_moves_and_uses_only_saved_observations(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    funding = ('총예산 5억원 중 도로 살수 전용 재원 8천만원. 부족하면 공통 예산으로 보태줘. '
               '분할 지급: 2026-01-01 공통 2억원, 2026-03-01 공통 2억2000만원, 2026-03-01 도로 살수 전용 재원 8천만원.')
    opening = (ADVANCE_OPENING.replace('예산 5억원, ', '')
               .replace('분할 지급: 2026-01-01 2억원, 2026-03-01 3억원.', funding))
    first = respond(None, opening + ' 환급은 취소 후 3일 뒤.', data, today='2026-11-09')
    frozen = deepcopy(first['result'])
    assert {row['model'] for row in frozen['document']['policy_replay']['scenarios']} == {'persistence'}

    def forbidden(*args, **kwargs):
        raise AssertionError('Forecast comparison should use only the signed archive and no LLM provider')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)

    def ask(state, query):
        result = respond(state, query, data, use_llm=True, config=object(), today='2026-11-09')
        assert result['result'] == frozen
        return result

    changed = ask(first, '1월 1일 공통 지급을 1월 5일로 미루고, 3월 1일 도로 살수 전용 지급을 2월 20일로 앞당겨줘')
    compared = ask(changed, '같은 지급 일정에서 예보별 결과를 비교해줘')
    doc = frozen['document']
    choice = compared['forecast_context']['replay_choice']
    status, value, _ = resolve(doc, choice)
    assert status == 'advance'
    review = value['model_review']
    assert review['amount'] == 500_000_000 and review['horizons'] == [1, 2]
    assert review['omitted'] == ['기존 기상 선택']
    expected = {'persistence': (11, 12, 9, 9, 421_000_000, 422_000_000),
                'ridge_pm': (6, 6, 10, 10, 412_000_000, 412_000_000),
                'boosted_pm': (10, 10, 11, 11, 422_000_000, 430_000_000),
                'timestral_pm': (8, 8, 12, 13, 430_000_000, 438_000_000)}
    assert {row['model']: tuple(row[phase][metric] for metric in ('high', 'ordinary', 'spent_krw')
                               for phase in ('before', 'after')) for row in review['rows']} == expected
    assert all(metric['n'] == review['event_days'] and metric['mae'] > 0 and metric['cpu_ms'] > 0
               for row in review['rows'] for metric in row['metrics'].values())
    rows = list(csv.DictReader(StringIO(export(review).decode('utf-8-sig'))))
    assert len(rows) == 8 and {row['마지막 관측 시점(일 전)'] for row in rows} == {'1', '2'}
    assert all(row['구간 포함률'] and row['별도 CPU 1건 중앙값(ms)'] for row in rows)
    back = ask(compared, '사전 확정 결과')
    _, single, _ = resolve(doc, back['forecast_context']['replay_choice'])
    assert 'model_review' not in single and single['payout_moves'] == value['payout_moves']

    altered = deepcopy(doc)
    row = next(row for row in altered['daily'] if row['model'] == 'timestral_pm' and row['horizon'] == 2)
    row['observed'] += 1
    status, prompt, _ = resolve(altered, choice)
    assert status == 'prompt' and '관측값' in prompt


def test_one_day_comparison_includes_legacy_weather_without_inventing_cpu_time():
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    opening = ADVANCE_OPENING.replace('이틀 전 관측까지', '전날 관측까지').replace('이틀 전 확정', '전날 확정')
    first = respond(None, opening, data, today='2026-11-09')
    state = respond(first, '같은 지급 일정에서 예보별 결과를 비교해줘', data, today='2026-11-09')
    status, value, _ = resolve(state['result']['document'], state['forecast_context']['replay_choice'])
    assert status == 'advance'
    review = value['model_review']
    assert review['horizons'] == [1] and len(review['rows']) == 5 and review['omitted'] == []
    legacy = next(row for row in review['rows'] if row['model'] == 'selected_weather')
    assert legacy['metrics'][1]['cpu_ms'] is None and legacy['metrics'][1]['n'] == review['event_days']
    assert legacy['metrics'][1]['mae'] is not None
