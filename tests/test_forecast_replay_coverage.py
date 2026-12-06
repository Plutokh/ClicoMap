import pandas as pd
import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.assistant.forecast_replay_gap import explain
from clicomap.reporting.forecast_replay_coverage import ReplayCoverageGap, require_common_days
from portfolio_support import ADVANCE_OPENING, resources


def _sample(days, model, horizon):
    return [dict(date=pd.Timestamp(f'2025-01-{day:02}'), model=model, horizon=horizon,
                 observed=22, predicted=20, lower=14, upper=26) for day in days]


def test_only_intersection_of_required_forecasts_and_clocks_is_complete():
    rows = pd.DataFrame(_sample([1, 2, 3, 4, 5], 'baseline', 1) + _sample([1, 3, 4, 5], 'baseline', 2)
                        + _sample([1, 2, 3, 5], 'alternative', 1))
    require_common_days(rows, '2025-01-01', '2025-01-05', [(1, 'baseline')])
    with pytest.raises(ReplayCoverageGap) as caught:
        require_common_days(rows, '2025-01-01', '2025-01-05', [(1, 'baseline'), (2, 'baseline'), (1, 'alternative')])
    gap = caught.value
    assert gap.common_days == 3 and gap.missing == [('2025-01-02', '2025-01-02'), ('2025-01-04', '2025-01-04')]
    assert explain(gap, {}, None, ('2025-01-01', '2025-01-05'))[1] == (
        '2025-01-01', '2025-01-03')


def test_dated_conditions_keep_the_affected_service_day_in_a_suggested_range():
    rows = pd.DataFrame(_sample([1, 2, 3, 5, 6, 7], 'baseline', 1))
    window = '2025-01-01', '2025-01-07'
    with pytest.raises(ReplayCoverageGap) as caught:
        require_common_days(rows, *window, [(1, 'baseline')])
    draft = dict(advance=dict(terms={'traffic': {'lead_days': 2}},
                             changes=[dict(action='traffic', effective='01-03', basis='decision', hold_krw=2)]))
    assert explain(caught.value, {}, draft, window)[1] == ('2025-01-05–2025-01-07',)
    calendar = dict(availability={'traffic': {'windows': [['2025-01-01', '2025-01-03']]}})
    prompt, choices = explain(caught.value, calendar, draft, window)
    assert not choices and '운영기간 경계' in prompt and '예약 조건 변경' in prompt


def _taean(payout):
    data = resources()
    data['regions'].append(dict(code='44825', name='충청남도 태안군'))
    base = (ADVANCE_OPENING.replace('충남 당진시', '충남 태안군').replace('2026년', '2025년')
            .replace('분할 지급: 2026-01-01 2억원, 2026-03-01 3억원.', payout))
    return data, base + ' 환급은 취소 후 3일 뒤.'


def test_real_taean_gap_offers_safe_period_and_waits_for_confirmation(monkeypatch):
    data, opening = _taean('')

    def forbidden(*args, **kwargs):
        raise AssertionError('The archive gap and date confirmation should be handled locally')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    def ask(state, text):
        return respond(state, text, data, today='2026-11-09', use_llm=True, config=object())

    before = ask(None, opening)
    assert before['result'] is None
    prompt = before['clarification']['prompt']
    assert '115일' in prompt and '2025-01-20–2025-01-24' in prompt and '전액 지급 기준은 새 시작일' in prompt
    assert before['forecast_context']['replay_fields']['window'] == ['2025-01-01', '2025-04-30']
    assert before['clarification']['choices'] == ['2025-01-25–2025-04-30', '2025-01-01–2025-01-19']
    after = ask(before, before['clarification']['choices'][0])
    assert after['result'], after['clarification']
    doc = after['result']['document']
    assert (doc['start'], doc['end'], doc['missing_pairs']) == ('2025-01-25', '2025-04-30', 0)
    assert doc['policy_replay']['request']['budget_krw'] == 500_000_000
    status, value, _ = resolve(doc, after['forecast_context']['replay_choice'])
    assert status == 'advance' and value['refund_delays'] == {'traffic': 3, 'water': 3}
    assert value['terms']['traffic'].lead_days == 2


def test_gap_cannot_cut_away_existing_payouts_and_accepts_explicit_revision():
    data, opening = _taean('분할 지급: 2025-01-01 2억원, 2025-03-01 3억원.')
    before = respond(None, opening, data, today='2026-11-09')
    prompt = before['clarification']['prompt']
    assert '지급일 2025-01-01, 2025-03-01' in prompt and not before['clarification']['choices']
    assert before['result'] is None
    after = respond(before, '2025-01-25~2025-04-30로 다시 계산. 분할 지급: 2025-02-01 2억원, 2025-03-01 3억원.',
                    data, today='2026-11-09')
    assert after['result'], after['clarification']
    request = after['result']['document']['policy_replay']['request']
    assert [row['date'] for row in request['releases']] == ['2025-02-01', '2025-03-01']
    assert request['budget_krw'] == 500_000_000
