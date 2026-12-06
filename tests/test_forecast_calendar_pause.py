import csv
from copy import deepcopy
from datetime import date
from io import StringIO

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.assistant.forecast_replay_calendar import extract_calendar, update_calendar
from clicomap.dashboard.forecast_advance_view import export
from clicomap.planning.forecast_operating_days import is_open, revise_pauses
from clicomap.reporting.forecast_advance_commitment import ADVANCE
from portfolio_support import ADVANCE_OPENING, resources


def test_pauses_merge_and_resume_only_opens_normally_eligible_days():
    old = [['2026-02-01', '2026-02-10']]
    extended = revise_pauses(old, [['2026-02-10', '2026-02-14']], [])
    assert extended == [['2026-02-01', '2026-02-14']]
    reopened = revise_pauses(extended, [], [['2026-02-04', '2026-02-08']])
    assert reopened == [['2026-02-01', '2026-02-03'], ['2026-02-09', '2026-02-14']]
    rule = {'weekdays': [5, 6], 'closed_windows': reopened}
    assert not is_open(rule, date(2026, 2, 4))  # Wednesday
    assert is_open(rule, date(2026, 2, 7))      # Saturday, resumed
    assert not is_open(rule, date(2026, 2, 14)) # Saturday, paused
    assert old == [['2026-02-01', '2026-02-10']]


def test_mask_dates_and_apply_each_explicit_action_without_changing_overall_period():
    question = '2월 1일부터 10일까지 도로 살수는 쉬고 차량 운행제한은 2026-03-01 운영 중단해줘'
    masked, edits, issue = extract_calendar(question)
    assert issue is None and '2월' not in masked and '2026-03-01' not in masked
    fields = dict(action_ids=['traffic', 'water'], window=['2026-01-01', '2026-04-30'],
                  availability={'water': {'weekdays': [5, 6]}})
    issues = {}
    assert update_calendar(fields, issues, edits, issue)
    assert fields['availability'] == {'traffic': {'closed_windows': [['2026-03-01', '2026-03-01']]},
                                      'water': {'weekdays': [5, 6], 'closed_windows': [['2026-02-01', '2026-02-10']]}}
    frozen = deepcopy(fields)
    _, edits, issue = extract_calendar('도로 살수는 2월 2일 쉬어줘. 도로 살수 2월 2일 휴무를 해제해줘')
    assert not update_calendar(fields, issues, edits, issue)
    assert fields == frozen and '같은 날짜' in issues['calendar_exception']
    _, edits, issue = extract_calendar('4월 4일 도로 살수는 제외해줘')
    assert issue is None and edits == [('water', 'pause', ('4월 4일', None))]


def test_pause_and_resume_keep_saved_budget_and_forecasts_and_label_the_date(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    first = respond(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.', data, today='2026-11-09')
    assert first['result'], first['clarification']
    original = first['result']['document']

    def forbidden(*args, **kwargs):
        raise AssertionError('The local operating pause flow should not call an LLM provider')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)

    def ask(state, query):
        return respond(state, query, data, today='2026-11-09', use_llm=True, config=object())

    uncertain = ask(first, '4월부터 도로 살수는 쉬어줘')
    assert uncertain['result'] is None
    assert uncertain['forecast_context']['replay_fields']['window'] == ['2026-01-01', '2026-04-30']

    paused = ask(first, '도로 살수는 4월 1일부터 4월 30일까지 쉬고 차량 운행제한은 그대로')
    assert paused['result'], paused['clarification']
    doc = paused['result']['document']
    prior = original['policy_replay']['request']
    current = doc['policy_replay']['request']
    assert {key: val for key, val in current.items() if key != 'availability'} == {
        key: val for key, val in prior.items() if key != 'availability'}
    assert doc['daily'] == original['daily'] and (doc['start'], doc['end']) == (original['start'], original['end'])
    assert current['availability']['traffic'] == prior['availability']['traffic']
    assert current['availability']['water'] == {**prior['availability']['water'], 'closed_windows': [['2026-04-01', '2026-04-30']]}
    status, value, _ = resolve(doc, paused['forecast_context']['replay_choice'])
    assert status == 'advance' and value['refund_delays'] == {'traffic': 3, 'water': 3}
    rows = [row for row in value['methods'][ADVANCE]['rows'] if row['action'] == 'water' and row['day'].startswith('2026-04')]
    assert not any(row['status'] == 'responded' or row['hold_krw'] for row in rows)
    assert any(row['status'] == 'calendar' for row in rows)
    exported = list(csv.DictReader(StringIO(export(value).decode('utf-8-sig'))))
    assert any(row['결과'] == '지정 중단일' for row in exported)
    restored = ask(paused, '도로 살수는 4월 4일부터 4월 5일까지 휴무를 해제해줘')
    assert restored['result'], restored['clarification']
    water = restored['result']['document']['policy_replay']['request']['availability']['water']
    assert water['closed_windows'] == [['2026-04-01', '2026-04-03'], ['2026-04-06', '2026-04-30']]
    assert water['weekdays'] == [5, 6]
    _, value, _ = resolve(restored['result']['document'], restored['forecast_context']['replay_choice'])
    actual = next(row for row in value['methods'][ADVANCE]['rows'] if (row['action'], row['day']) == ('water', '2026-04-04'))
    assert actual['status'] == 'responded'
