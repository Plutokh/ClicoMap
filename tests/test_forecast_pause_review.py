import csv
from copy import deepcopy
from io import StringIO

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.dashboard.forecast_pause_review_view import export
from clicomap.planning.forecast_advance_commitment import Service, Terms
from clicomap.reporting import forecast_advance_commitment as reporting
from clicomap.reporting.forecast_pause_review import matches, reference
from portfolio_support import ADVANCE_OPENING, resources


def test_unchanged_action_can_gain_a_day_from_saved_cash(monkeypatch):
    actions = [dict(action=key, daily_cost_krw=5) for key in ('water', 'traffic')]
    before = dict(region='44270', start='2026-03-01', end='2026-03-02', lineage={'id': 'fixed'},
                  policy_replay={'request': {'actions': actions}})
    after = deepcopy(before)
    after['policy_replay']['request']['availability'] = {'water': {'closed_windows': [['2026-03-01', '2026-03-01']]}}
    ref = reference(before, after)
    assert matches(after, ref) and not matches(dict(after, end='2026-03-03'), ref)
    services = [Service('2026-03-01', 'water', True, True, False, '2026-02-28'),
                Service('2026-03-01', 'traffic', True, False, True, '2026-02-28'),
                Service('2026-03-02', 'water', True, False, True, '2026-03-01'),
                Service('2026-03-02', 'traffic', True, True, True, '2026-03-01')]
    monkeypatch.setattr(reporting, '_services', lambda *args, **kwargs: services)
    base = {'budget_request': dict(budget_krw=5, allocation='parallel', actions=actions)}
    result = reporting.compare(after, base, dict.fromkeys(('water', 'traffic'), Terms(0, 0, 0)), recheck=False,
                               pause_reference=ref, target=1)
    review = result['pause_review']
    assert review['before'] == review['after'] == dict(high=1, ordinary=0, spent_krw=5, minimum=5)
    assert [(r['before']['status'], r['after']['status'], r['direct']) for r in review['changed']] == [
        ('responded', 'calendar', True), ('service_budget', 'responded', False)]
    assert review['changed'][1]['after']['decision_available_krw'] == 5


def test_saved_pause_comparison_includes_model_view_and_keeps_frozen_data(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    first = respond(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.', data, today='2026-11-09')
    pauses = respond(first, '도로 살수는 4월 1일부터 30일까지 쉬는 조건으로 비교해줘', data, today='2026-11-09')
    assert pauses['result'], pauses['clarification']
    frozen = deepcopy(pauses['result'])

    def forbidden(*args, **kwargs):
        raise AssertionError('Opening a saved comparison must reuse archive inputs and skip the provider')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)

    def ask(state, query):
        answer = respond(state, query, data, use_llm=True, config=object(), today='2026-11-09')
        assert answer['result'] == frozen
        return answer

    def view(state):
        status, value, _ = resolve(frozen['document'], state['forecast_context']['replay_choice'])
        assert status == 'advance', value
        return value

    pause = view(pauses)['pause_review']
    assert pause['before'] == dict(high=12, ordinary=12, spent_krw=496_000_000)
    assert pause['after'] == dict(high=12, ordinary=11, spent_krw=493_000_000)
    rows = list(csv.DictReader(StringIO(export(pause).decode('utf-8-sig'))))
    assert any(row['날짜'] == '2026-04-04' and row['변경 후 판정'] == '지정 중단일' for row in rows)
    spill = next(row for row in rows if row['날짜'] == '2026-04-06' and row['조치'] == '차량 운행제한')
    assert spill['변화 유형'] == '연쇄 변화' and spill['변경 후 예약금(원)'] == '10000000'
    assert spill['변경 후 환급액(원)'] == spill['변경 후 순집행액(원)'] == '5000000'
    why = ask(pauses, '4월 6일 왜 달라졌어?')
    focused = view(why)
    assert focused['focus'] == '2026-04-06' and '5,000,000원' in why['messages'][-1]['content']
    focused_rows = list(csv.DictReader(StringIO(export(focused['pause_review'], focused['focus']).decode('utf-8-sig'))))
    assert {row['날짜'] for row in focused_rows if row['구분'] == '날짜'} == {'2026-04-06'}
    quiet = ask(pauses, '1월 1일 근거 보기')
    assert view(quiet)['focus'] == '2026-01-01' and '같았습니다' in quiet['messages'][-1]['content']
    comparison = view(ask(pauses, '운영 중단 전후를 예보별로 비교해줘'))['model_review']
    assert comparison['pause_changed'] and len(comparison['rows']) == 4
    timestral = next(row for row in comparison['rows'] if row['model'] == 'timestral_pm')
    assert (timestral['before']['spent_krw'], timestral['after']['spent_krw']) == (500_000_000, 492_000_000)
    reopened = view(ask(pauses, '사전 확정 결과'))
    assert reopened['pause_available'] and 'pause_review' not in reopened


def test_partial_restoration_compares_against_last_paused_scenario():
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    state = None
    for query in (ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.', '도로 살수는 4월 1일부터 30일까지 쉬어줘',
                  '도로 살수는 4월 4일부터 5일까지 휴무를 해제해줘', '중단 전후 차이 보여줘'):
        state = respond(state, query, data, today='2026-11-09')
        assert state['result'], state['clarification']
    status, value, _ = resolve(state['result']['document'], state['forecast_context']['replay_choice'])
    assert status == 'advance'
    result = value['pause_review']
    assert result['closures']['before'] == {'water': [['2026-04-01', '2026-04-30']]}
    assert result['before']['spent_krw'] == 493_000_000 and result['after']['spent_krw'] == 496_000_000
