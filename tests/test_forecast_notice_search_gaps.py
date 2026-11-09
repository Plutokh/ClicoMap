import csv
from copy import deepcopy
from io import StringIO

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.dashboard.forecast_notice_search_view import adjustment_question, export
from clicomap.planning.forecast_advance_commitment import PauseNotice
from clicomap.reporting.forecast_notice_search import Search, across_models, compare
from portfolio_support import ADVANCE_OPENING, resources


def _comparison(outcomes, high, ordinary):
    dates = tuple(f'2026-03-{day:02}' for day in range(1, len(outcomes) + 1))
    notice = PauseNotice('traffic', '2026-03-31', '2026-03-31', dates[0])
    cases = {when: dict(high=h, ordinary=o, spent_krw=20, rows=[]) for when, (h, o) in zip(dates, outcomes, strict=True)}
    settings = Search((dates,), 'fee', high, ordinary)
    return compare((notice,), settings, cases[dates[0]], lambda notices: cases[notices[0].announced])


def test_adjustments_keep_only_nondominated_pairs_and_count_tied_candidates():
    report = _comparison(((12, 13), (11, 12), (10, 11), (11, 13), (10, 13), (11, 12)), 12, 11)
    assert report['feasible'] == 0
    assert [(row['min_high'], row['max_ordinary'], row['count']) for row in report['relaxations']] == [
        (12, 13, 1), (11, 12, 2), (10, 11, 1)]
    for option in report['relaxations']:
        assert option['count'] == sum(row['high'] >= option['min_high'] and row['ordinary'] <= option['max_ordinary']
                                      for row in report['rows'])
        representative = report['rows'][option['first']]
        assert (representative['high_gap'], representative['ordinary_excess']) == (option['high_gap'], option['ordinary_excess'])
    single_constraint = _comparison(((3, 7), (2, 4)), None, 3)
    assert len(single_constraint['relaxations']) == 1
    assert adjustment_question(single_constraint['relaxations'][0]) == '공지 후보에서 평상시 최대 4일'


def test_common_condition_can_fail_even_when_each_model_has_a_feasible_candidate():
    first = _comparison(((3, 2), (2, 2)), 3, 2)
    second = _comparison(((3, 3), (3, 2)), 3, 2)
    report = across_models({'persistence': first, 'timestral_pm': second}, [])
    assert report['feasible'] == 0 and report['feasible_by_model'] == {'persistence': 1, 'timestral_pm': 1}
    assert [(row['high_gap'], row['ordinary_excess']) for row in report['relaxations']] == [(0, 1), (1, 0)]
    for row in report['rows']:
        assert row['high_gap'] == max(model['high_gap'] for model in row['by_model'].values())
        assert row['ordinary_excess'] == max(model['ordinary_excess'] for model in row['by_model'].values())


def test_model_specific_gaps_explain_and_reapply_minimal_targets_on_saved_archive(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    original = respond(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.', data, today='2026-11-10')
    saved = deepcopy(original['result'])

    def unexpected(*args, **kwargs):
        raise AssertionError('Adjusting targets must use the saved model archive')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)

    def ask(state, query):
        result = respond(state, query, data, today='2026-11-10', use_llm=True, config=object())
        assert result['result'] == saved
        status, value, _ = resolve(saved['document'], result['forecast_context']['replay_choice'])
        assert status == 'advance', value
        return result, value

    planned, _ = ask(original, '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, '
                               '도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?')
    candidate, _ = ask(planned, '공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. '
                                 '고농도 최소 12일, 평상시 최대 11일, 취소 비용 최소')
    state, value = ask(candidate, '어느 예보가 목표를 못 맞췄어?')
    review = value['notice_search']
    assert review['diagnosis'] and review['feasible'] == 0 and review['feasible_by_model']['ridge_pm'] == 0
    assert '선형 회귀 고농도 4일 부족' in state['messages'][-1]['content']
    assert '비선형 회귀 평상시 1일 초과' in state['messages'][-1]['content']
    assert all(row['by_model']['ridge_pm']['high_gap'] == 4 for row in review['rows'])
    option, = review['relaxations']
    assert option['min_high'] == 8 and option['max_ordinary'] == 13
    before = state['forecast_context']['replay_choice']['action_rule_review']['advance']['notice_search_query']
    assert before['min_high'] == 12 and before['max_ordinary'] == 11
    csv_rows = list(csv.DictReader(StringIO(export(review, value['amount']).decode('utf-8-sig'))))
    assert {row['고농도 부족일'] for row in csv_rows if row['예보'] == '선형 회귀'} == {'4'}
    revised, after = ask(state, adjustment_question(option))
    query = revised['forecast_context']['replay_choice']['action_rule_review']['advance']['notice_search_query']
    assert query['scopes'] == before['scopes']
    assert after['notice_search']['feasible'] == option['count']
    assert 'diagnosis' not in after['notice_search']
    assert after['notice_search']['relaxations'] == [] and after['amount'] == value['amount']
