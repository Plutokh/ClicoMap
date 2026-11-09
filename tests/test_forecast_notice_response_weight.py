import csv
from copy import deepcopy
from fractions import Fraction
from io import StringIO
from unittest.mock import Mock

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve as action_resolve
from clicomap.assistant.forecast_notice_response_weight_input import CURRENT, MINIMUM, resolve
from clicomap.assistant.forecast_response_weight_question import BACK
from clicomap.dashboard.forecast_notice_response_weight_view import export
from clicomap.reporting.forecast_notice_response_weight import review
from clicomap.reporting.forecast_notice_search import Search
from portfolio_support import ADVANCE_OPENING, resources


def _candidate(day, counts, eligible=True):
    return dict(dates=(day,), feasible=eligible,
                by_model={model: dict(high=10 - miss, ordinary=ordinary, spent_krw=90)
                          for model, (miss, ordinary) in zip(('ridge_pm', 'timestral_pm'), counts, strict=True)})


def test_robust_notice_ranking_uses_actual_worst_model_and_preserves_constraints():
    search = dict(notices=(), models=('ridge_pm', 'timestral_pm'), settings=Search((), min_high=7),
                  rows=[_candidate('2026-03-01', ((1, 0), (0, 7))),
                        _candidate('2026-03-02', ((2, 1), (0, 2))),
                        _candidate('2026-03-03', ((4, 0), (0, 0)), False)])
    second = review(search, 10, 100, Fraction(2))
    assert second['leaders'][0]['dates'] == ('2026-03-02',)
    assert second['cases'][0]['score'] == 7
    assert second['cases'][0]['limiting'][0]['model'] == 'timestral_pm'
    assert second['crossings'] == [dict(weight=Fraction(3), below=[2], above=[1])]
    assert review(search, 10, 100, Fraction(4))['leaders'][0]['dates'] == ('2026-03-01',)
    assert not second['cases'][-1]['feasible']
    exported = list(csv.DictReader(StringIO(export(second, '합성 사례').decode('utf-8-sig'))))
    assert len(exported) == 7 and exported[-1]['전환 전 최저'] == '2026-03-02'
    assert exported[-1]['전환 후 최저'] == '2026-03-01' and exported[-1]['최소 기준일 대응'] == '7'


def test_fixed_amount_is_part_of_the_view_cache_but_the_ratio_is_not(monkeypatch):
    from clicomap.assistant.forecast_notice_response_weight_input import _fixed_choice
    from clicomap.dashboard import forecast_action_rule_view as view

    session = {'cw_thread_id': 'test'}
    monkeypatch.setattr(view.st, 'session_state', session)
    parent = dict(action_rule_review=dict(view='advance', advance=dict(notice_search_query={'scope': '공지'},
                                                                       notice_budget=800)))
    scope = dict(previous_choice=parent, notice_amount=552, ratio='2')
    fixed = Mock(return_value=('advance', {'notice_search': {'rows': []}}, ()))
    monkeypatch.setattr(view.intake, 'resolve', fixed)
    doc = {'region': '당진시'}
    view._resolve_view(doc, _fixed_choice(scope))
    view._resolve_view(doc, _fixed_choice(dict(scope, ratio='5', switches=True)))
    assert fixed.call_count == 1
    view._resolve_view(doc, _fixed_choice(dict(scope, notice_amount=560)))
    assert fixed.call_count == 2 and parent['action_rule_review']['advance']['notice_budget'] == 800


def test_notice_dialogue_confirms_a_fixed_amount_and_restores_the_range(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))

    def ask(state, text, **options):
        return respond(state, text, data, today='2026-11-10', **options)

    start = ask(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.')
    frozen = deepcopy(start['result'])

    def forbidden(*args, **kwargs):
        raise AssertionError('Use the saved dates, archived forecasts and local calculation')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    active = start
    for question in (
        '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, 도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?',
        '공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. 고농도 최소 9일, 평상시 최대 20일',
        '같은 후보 예보별 비교',
        '예산을 8억원까지 늘리면 목표를 맞출 수 있어?',
    ):
        active = ask(active, question, use_llm=True, config=object())
        assert active['result'] == frozen
    parent = active['forecast_context']['replay_choice']
    doc = frozen['document']
    caches = {}

    def resolver(document, choice):
        from clicomap.planning.documents import fingerprint

        key = fingerprint(choice)
        if key not in caches:
            caches[key] = action_resolve(document, choice)
        return caches[key]

    def follow(state, question):
        updated = ask(state, question, use_llm=True, config=object(), action_review_resolver=resolver)
        assert updated['result'] == frozen and updated['revision'] == start['revision']
        return updated, updated['forecast_context']['replay_choice']

    waiting, choice = follow(active, '같은 공지일 후보에서 고농도일을 놓치는 게 평상시 시행보다 두 배 더 부담이면 뭐가 나아?')
    assert choice['ratio'] == '2' and choice['notice_weight'] and choice['notice_amount'] is None
    assert '어느 한 금액' in waiting['messages'][-1]['content'] and not caches
    out_of_range, choice = follow(waiting, '9억원')
    assert '800,000,000원 이하' in out_of_range['messages'][-1]['content'] and not caches
    current, choice = follow(waiting, CURRENT)
    status, report, _ = resolve(doc, choice, resolver)
    assert status == 'result' and report['budget'] == 500_000_000 and not report['leaders']
    assert report['settings'].min_high == 9 and report['settings'].max_ordinary == 20

    chosen, choice = follow(waiting, MINIMUM)
    assert choice['notice_amount'] == 552_000_000 and choice['previous_choice'] == parent
    status, report, _ = resolve(doc, choice, resolver)
    assert status == 'result' and len(report['cases']) == 12 and len(report['models']) == 4
    _, initial_range, _ = resolver(doc, parent)
    minimum = initial_range['notice_search']['budget_review']
    oracle = {row['dates'] for row in minimum['cases'] if any(a <= report['budget'] <= b for a, b in row['intervals'])}
    assert {row['dates'] for row in report['eligible']} == oracle and oracle

    revisited, choice = follow(chosen, '그럼 다섯 배로 바꾸면?')
    _, after, _ = resolve(doc, choice, resolver)
    assert after['budget'] == report['budget'] and after['weight'] == 5 and len(caches) == 3
    assert [case['dates'] for case in after['cases']] == [case['dates'] for case in report['cases']]
    changed, choice = follow(revisited, '부담 비교 예산은 5억 6천만 원으로')
    assert choice['notice_amount'] == 560_000_000 and '560,000,000원' in changed['messages'][-1]['content']
    returned, choice = follow(revisited, BACK)
    assert choice == parent and '다시 표시' in returned['messages'][-1]['content']

    # Ordinary advance edits continue from the notice context even when leaving the burden view.
    new_range, choice = follow(revisited, '예산을 7억원까지 늘리면 목표를 맞출 수 있어?')
    assert choice['action_rule_review']['advance']['notice_budget'] == 700_000_000
    assert '최소 총예산' in new_range['messages'][-1]['content']
