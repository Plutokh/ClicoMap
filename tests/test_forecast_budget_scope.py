import csv
from io import StringIO

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST, resolve
from clicomap.dashboard.forecast_policy_budget_view import forecast_scope_csv
from clicomap.planning.forecast_budget_review import forecast_scope_rows, forecast_set_rows
from portfolio_support import resources


QUESTION = ('충남 당진시에서 2025년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일에 대응하는 경우, '
            '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
            '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
            '전날 관측까지, 예산 5억원, Timestral·비선형 회귀·선형 회귀·최신 관측 유지 비교. '
            '분할 지급: 2025-01-01 2억원, 2025-03-01 3억원. '
            '점예측과 예측 상한 둘 다 고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?')


def test_forecast_scope_compares_exact_disjoint_ranges_under_both_rules():
    plan = dict(intervals=[], tradeoff={'by_forecast': [
        dict(model='a', label='예보 A', intervals=[(1,5), (7,9)]),
        dict(model='b', label='예보 B', intervals=[(6,8)]),
        dict(model='a', label='예보 A', intervals=[(2,4), (9,10)]),
        dict(model='b', label='예보 B', intervals=[(6,8), (10,12)]),
    ]})
    rows = forecast_scope_rows(plan)
    assert [row['intervals'] for row in rows] == [[], [(6,8)], [(2,4), (9,9)]]
    assert [row['kept'] for row in rows] == [['예보 A', '예보 B'], ['예보 B'], ['예보 A']]


def test_forecast_scope_turn_leaves_sealed_scenario_and_goal_unchanged(monkeypatch):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))

    def ask(state, text, **options):
        return respond(state, text, inputs, today='2026-11-09', **options)

    entered = ask(None, QUESTION)
    assert entered['result'], entered['clarification']
    ready = ask(entered, CONFIRM_LAST)
    frozen = ready['result']

    def unexpected(*args, **kwargs):
        raise AssertionError('A forecast-scope comparison must not recalculate or call the provider')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)
    answer = ask(ready, '비선형 회귀를 제외하면 최소 예산이 얼마야?', use_llm=True, config=object())
    assert answer['result'] == frozen and answer['revision'] == ready['revision']
    original = ready['forecast_context']['replay_choice']
    scope = answer['forecast_context']['replay_choice']
    assert scope == {**original, 'budget_focus':'forecast_scope', 'omitted_forecast':'boosted_pm'}
    assert '비선형 회귀를 제외' in answer['messages'][-1]['content']
    status, comparison = resolve(frozen['document']['policy_replay'], scope)
    assert status == 'rule_budgets'
    joint = next(plan for plan in comparison['common'] if plan['plan_id'] == 'joint')
    rows = forecast_scope_rows(joint)
    assert not rows[0]['intervals'] and len(rows[0]['kept']) == 4
    omitted = next(row for row in rows if row['omitted'] == 'boosted_pm')
    assert omitted['intervals'][0][0] == 300_000_000 and len(omitted['kept']) == 3
    csv_rows = list(csv.DictReader(StringIO(forecast_scope_csv(comparison, joint, rows, '검사').decode('utf-8-sig'))))
    baseline = csv_rows[0]
    changed = next(row for row in csv_rows if '비선형 회귀' in row['제외 예보'])
    assert baseline['목표 충족'] == '미충족' and changed['가능 예산 시작(원)'] == '300000000'
    assert baseline['조정 지급일'] == changed['조정 지급일'] == '2025-03-01'
    general = ask(answer, '예보를 하나씩 빼면 최소 예산이 어떻게 달라져?')
    assert general['forecast_context']['replay_choice']['omitted_forecast'] is None
    assert general['result'] == frozen


def test_named_sets_intersect_each_members_two_rule_ranges_instead_of_pooling():
    plan = dict(intervals=[], tradeoff={'by_forecast': [
        dict(model='a', label='예보 A', intervals=[(1,5), (7,9)]),
        dict(model='b', label='예보 B', intervals=[(6,8)]),
        dict(model='a', label='예보 A', intervals=[(2,4), (9,10)]),
        dict(model='b', label='예보 B', intervals=[(6,8), (10,12)]),
    ]})
    a, b = forecast_set_rows(plan, [['a'], ['a', 'b']])
    assert (a['kept'], a['intervals']) == (['예보 A'], [(2,4), (9,9)])
    assert (b['kept'], b['intervals']) == (['예보 A', '예보 B'], [])


def test_named_sets_preserve_the_operating_result_and_export_exact_intervals(monkeypatch):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))

    def ask(state, text, **options):
        return respond(state, text, inputs, today='2026-11-09', **options)

    entered = ask(None, QUESTION)
    assert entered['result'], entered['clarification']
    ready = ask(entered, CONFIRM_LAST)
    frozen = ready['result']

    def unexpected(*args, **kwargs):
        raise AssertionError('Named sets are views of existing results')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)
    answer = ask(ready, '예보 조합 A는 Timestral·선형 회귀·최신 관측 유지, B는 비선형 회귀·선형 회귀로 비교해줘',
                 use_llm=True, config=object())
    assert answer['result'] == frozen and answer['revision'] == ready['revision']
    expected = [['timestral_pm', 'ridge_pm', 'persistence'], ['boosted_pm', 'ridge_pm']]
    scope = answer['forecast_context']['replay_choice']
    original = ready['forecast_context']['replay_choice']
    assert scope == {**original, 'budget_focus':'forecast_sets', 'forecast_sets':expected, 'unknown_forecasts':[]}
    assert 'A 조합의 최소 예산은 300,000,000원' in answer['messages'][-1]['content']
    assert 'B 조합은 현재 한도 내에서 목표를 충족하는 예산이 없습니다' in answer['messages'][-1]['content']
    replay = frozen['document']['policy_replay']
    status, comparison = resolve(replay, scope)
    assert status == 'rule_budgets' and set(replay['comparison']['methods']) == set(expected[0]+expected[1])
    plan = comparison['common'][0]
    rows = forecast_set_rows(plan, expected)
    csv_rows = list(csv.DictReader(StringIO(forecast_scope_csv(comparison, plan, rows, '검사').decode('utf-8-sig'))))
    assert csv_rows[0]['예보 조합'] == 'A' and csv_rows[0]['가능 예산 시작(원)'] == '300000000'
    assert csv_rows[-1]['예보 조합'] == 'B' and csv_rows[-1]['목표 충족'] == '미충족'
    assert {row['조정 지급일'] for row in csv_rows} == {'2025-03-01'}

    unknown = ask(answer, 'Timestral 조합 vs 알 수 없는 예보 조합을 비교해줘')
    assert unknown['result'] == frozen and '정확한 이름' in unknown['messages'][-1]['content']
    missing = ask(answer, 'Timestral 조합과 기존 기상 선택 조합을 비교해줘')
    assert missing['result'] == frozen and '현재 계산에 포함된 예보는' in missing['messages'][-1]['content']
    same = ask(answer, 'Timestral과 최신 관측 유지 조합과 최신 관측 유지·Timestral 조합을 비교해줘')
    assert same['result'] == frozen and '같은 예보가 들어 있습니다' in same['messages'][-1]['content']
