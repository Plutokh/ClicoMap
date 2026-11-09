import csv
from copy import deepcopy
from datetime import date, timedelta
from io import StringIO

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_clock_input import COMMITMENT, USE_SERVICE_DATE, requested
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST
from clicomap.dashboard.forecast_action_source_view import export
from clicomap.reporting.forecast_action_rule_replay import CUSTOM, budget_review, review
from portfolio_support import resources


OPENING = ('충남 당진시 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일 대응. '
           '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
           '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
           '예산 5억원, Timestral과 최신 관측 유지 모형 비교. '
           '분할 지급: 2026-01-01 2억원, 2026-03-01 3억원. 예측 상한 기준. '
           '차량 운행제한은 최신 관측 유지, 도로 살수는 Timestral로 비교해줘.')
CLOCKS = {'traffic': 2, 'water': 1}
MODELS = {'traffic': 'persistence', 'water': 'timestral_pm'}
RULES = dict.fromkeys(CLOCKS, 'upper')
QUESTION = '차량 운행제한은 이틀 전 관측까지, 도로 살수는 전날 관측까지 써서 비교해줘'
COMMIT = '차량 운행제한은 이틀 전에 예고하고 도로 살수는 전날 확정해줘'


def _input():
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    return inputs


@pytest.mark.parametrize('text, wanted', [
    (QUESTION, (CLOCKS, False)),
    (COMMIT, (CLOCKS, True)),
    ('도로 살수에 하루 전 관측값만 사용해줘', ({'water': 1}, False)),
    ('차량 통행 규제는 3일 전 관측까지', ({}, False)),
    ('도로 살수는 이틀 전 관측까지, 도로 살수는 전날 관측까지', ({}, False)),
    ('전날 관측과 이틀 전 관측은 어떻게 달라?', None),
    ('차량 운행제한을 이틀 동안 시행해줘', None),
])
def test_ground_observation_dates_and_advance_intent(text, wanted):
    assert requested(text) == wanted


def test_first_question_mixed_clock_budget_and_date_proof_without_provider(monkeypatch):
    inputs = _input()
    result = respond(None, f'{OPENING} {QUESTION}.', inputs, today='2026-11-09')
    assert result['result'], result['clarification']
    frozen = deepcopy(result['result'])

    def unexpected(*args, **kwargs):
        raise AssertionError('Use the sealed forecast archive and local policy replay')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)

    def ask(text):
        nonlocal result
        result = respond(result, text, inputs, today='2026-11-09', use_llm=True, config=object())
        assert result['result'] == frozen
        return result['messages'][-1]['content']

    def view():
        return resolve(frozen['document'], result['forecast_context']['replay_choice'])

    assert '시행일 잔액으로 집행' in result['messages'][-1]['content']
    status, value, _ = view()
    assert status == 'summary' and value['action_clocks'] == CLOCKS
    assert [(row['stats']['events_served'], row['stats']['non_events_served'], row['stats']['spent_krw'])
            for row in value['variants'].values()] == [(13, 14, 492_000_000), (10, 18, 500_000_000), (10, 17, 492_000_000)]
    assert value['variants'][CUSTOM]['compute_ms'] == pytest.approx(23.1846000097)
    assert value['variants'][CUSTOM]['threshold_evidence']['water']['horizon'] == 1
    assert value['variants'][CUSTOM]['threshold_evidence']['traffic']['horizon'] == 2
    ask('예측 오차도 비교해줘')
    status, quality, _ = view()
    assert status == 'accuracy'
    rows = list(csv.DictReader(StringIO(export(status, quality, '당진').decode('utf-8-sig'))))
    assert len(rows) == 6 and all(float(row['운영일 예측구간 점수']) > 0 for row in rows)
    assert '마지막 지급액만' in ask('고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?')
    assert '264,000,000원' in ask(CONFIRM_LAST)
    assert view()[1]['budget']['methods']['clock_2']['intervals'][0][0] == 272_000_000
    ask('3억 2천만 원으로 비교해줘')
    ask('공통 전날 관측과 달라진 날')
    status, detail, _ = view()
    assert status == 'dates' and detail['reference'] == 'clock_1' and detail['result']['budget'] == 320_000_000
    day = detail['rows'][0]['date']
    assert '마지막 관측은' in ask(f'{day} 근거 보기')
    status, detail, _ = view()
    records = list(csv.DictReader(StringIO(export(status, detail, '당진').decode('utf-8-sig'))))
    for record in records:
        assert record['사용 가능 관측일'] == (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        horizon = CLOCKS['traffic' if record['조치'] == '차량 운행제한' else 'water']
        assert record['조치별 사용 가능 관측일'] == (date.fromisoformat(day) - timedelta(days=horizon)).isoformat()


def test_commitment_scope_and_sealed_pair_validation():
    inputs = _input()
    state = respond(None, f'{OPENING} {COMMIT}.', inputs, today='2026-11-09')
    assert state['result'] is None and '시행일의 잔액' in state['messages'][-1]['content']
    state = respond(state, COMMITMENT, inputs, today='2026-11-09')
    assert state['result'] is None and '선점할 예산' in state['messages'][-1]['content']
    state = respond(state, USE_SERVICE_DATE, inputs, today='2026-11-09')
    assert state['result'] and '시행일 잔액으로 집행' in state['messages'][-1]['content']
    doc = state['result']['document']
    options = dict(models=list(MODELS.values()), required=1, rules=RULES, action_models=MODELS, action_clocks=CLOCKS)
    result = review(doc, **options)
    assert budget_review(result, 5, 12)['methods'][CUSTOM]['intervals'][0][0] == 264_000_000
    bad = deepcopy(doc)
    record = next(row for row in bad['daily'] if row['model'] == MODELS['traffic'] and row['horizon'] == 2)
    record['latest_observation_date'] = record['date']
    with pytest.raises(ValueError, match='자료 시점'):
        review(bad, **options)
    record['latest_observation_date'] = (date.fromisoformat(record['date']) - timedelta(days=2)).isoformat()
    record['observed'] += 1
    with pytest.raises(ValueError, match='같은 날짜·관측값'):
        review(bad, **options)
