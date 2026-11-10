from csv import DictReader
from io import StringIO

from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve as resolve_action
from clicomap.assistant.forecast_notice_frontier_question import ALL_MODELS, BACK, OPEN, requested, summarize
from clicomap.assistant.forecast_notice_response_weight_input import resolve
from clicomap.planning.documents import fingerprint
from clicomap.reporting.forecast_notice_frontier import build, evidence, export
from portfolio_support import ADVANCE_OPENING, resources


def test_frontier_matches_outcomes_within_each_forecast_and_preserves_equivalent_dates():
    first, second = 'timestral_pm', 'boosted_pm'

    def candidate(index, a, b, feasible=True):
        forecasts = [dict(model=model, missed=15 - high, ordinary=ordinary, spending=cost)
                     for model, (high, ordinary, cost) in zip((first, second), (a, b), strict=True)]
        return dict(index=index, dates=(f'2026-03-{index:02}',), feasible=feasible, forecasts=forecasts)

    a = candidate(1, (10, 5, 100), (8, 5, 90))
    b = candidate(2, (10, 5, 90), (9, 5, 100))
    c = candidate(3, (9, 6, 110), (7, 7, 110))
    d = candidate(4, (10, 5, 100), (8, 5, 90))
    e = candidate(5, (12, 7, 80), (11, 20, 80), feasible=False)
    report = dict(high=15, budget=120, cases=[a, b, c, d, e], models=(first, second), notices=(), settings=None)
    robust = build(report, priority='high')
    assert robust['frontier'] == [2, 1, 4] and robust['best'] == [2]
    assert robust['profile_count'] == 2
    assert robust['rows'][3]['dominators'] == (1, 2, 4)
    assert not robust['rows'][5]['frontier'] and not robust['rows'][5]['dominators']
    assert evidence(robust, 3)[second] == dict(high=1, ordinary=-2, cost=-20)
    assert build(report, first)['frontier'] == [2]
    assert build(report, second)['frontier'] == [1, 2, 4]
    assert build(report, priority='cost')['best'] == [1, 2, 4]
    assert '무엇을 우선할까요?' in summarize(dict(result=build(report), case=None))


def test_frontier_intake_refuses_changes_and_accuracy_queries_in_the_same_context():
    parent = dict(action_rule_review={'view': 'advance', 'advance': {'notice_query': 'x', 'notice_search_query': 'y'}})
    base = requested(OPEN, parent)
    assert base['priority'] is None
    active = {'frontier_scope': {'notice_weight': True, 'previous_choice': parent, 'frontier': base}}
    assert requested('고농도 대응일을 더 늘리려면?', active)['priority'] == 'high'
    assert requested('Timestral 기준으로 보면?', active)['model'] == 'timestral_pm'
    assert requested('Chronos 기준으로 보면?', active)['model_issue']
    assert requested('왜 후보 3번이 제외됐어?', active)['case'] == 3
    assert requested('고농도 대응을 2일 더 늘리려면?', active) is None
    assert requested('예산을 8억으로 바꾸고 최적 후보', active) is None
    assert requested('Timestral과 비선형 회귀 중 오차가 더 낮은 쪽의 순집행액은?', active) is None
    assert requested('고농도 대응일이 더 많았던 예보는?', active) is None


def test_archived_notice_frontier_keeps_budget_and_document_through_refinements(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    cache = {}

    def resolver(doc, choice):
        key = fingerprint(choice)
        if key not in cache:
            cache[key] = resolve_action(doc, choice)
        return cache[key]

    def ask(state, text):
        return respond(state, text, data, today='2026-11-10', use_llm=state is not None,
                       config=object() if state is not None else None, action_review_resolver=resolver)

    state = ask(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.')
    saved, revision = state['result'], state['revision']

    def forbidden(*args, **kwargs):
        raise AssertionError('Use the saved forecasts and funding')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    for text in (
        '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, 도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?',
        '공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. 고농도 최소 9일, 평상시 최대 20일',
        '같은 후보 예보별 비교',
        '예산을 8억원까지 늘리면 목표를 맞출 수 있어?',
    ):
        state = ask(state, text)
    pending = ask(state, OPEN)
    assert '어느 한 금액' in pending['messages'][-1]['content']
    active = ask(pending, '최소 충족 예산으로')
    assert '세 지표가 같았습니다' in active['messages'][-1]['content']
    assert '시행일과 예약·집행·환급 기록도 같습니다' in active['messages'][-1]['content']
    rank = ask(active, '고농도 대응 우선')
    assert '가장 불리한 값 기준' in rank['messages'][-1]['content']
    scope = rank['forecast_context']['replay_choice']['frontier_scope']
    status, proof, _ = resolve(saved['document'], scope, resolver)
    assert status == 'result' and scope['notice_amount'] == 552_000_000
    report = proof['frontier_review']['result']
    assert len(report['models']) == 4 and len(report['rows']) == 12 and report['best']
    excluded = next(index for index, row in report['rows'].items() if not row['feasible'])
    failed = ask(rank, f'왜 후보 {excluded}번이 제외됐어?')
    assert '기존 대응 목표를 모두 충족하지 못했습니다' in failed['messages'][-1]['content'] and '(목표' in failed['messages'][-1]['content']
    target = next(index for index, row in report['rows'].items() if row['dominators'])
    detail = ask(rank, f'왜 후보 {target}번이 제외됐어?')
    assert '같거나 더 많고' in detail['messages'][-1]['content']
    single = ask(rank, 'Timestral 기준으로 보면?')
    assert 'Timestral PM' in single['messages'][-1]['content']
    assert ask(single, ALL_MODELS)['forecast_context']['replay_choice']['frontier_scope']['frontier']['model'] is None
    assert ask(detail, BACK)['forecast_context']['replay_choice'] == state['forecast_context']['replay_choice']
    edited = ask(detail, '예산을 7억원까지 늘리면 목표를 맞출 수 있어?')
    next_choice = edited['forecast_context']['replay_choice']
    assert 'frontier_scope' not in next_choice
    assert next_choice['action_rule_review']['advance']['notice_budget'] == 700_000_000
    assert all(turn['result'] == saved and turn['revision'] == revision for turn in (active, rank, single, detail))
    rows = list(DictReader(StringIO(export(report, '당진').decode('utf-8-sig'))))
    assert len(rows) == 48 and {row['총예산(원)'] for row in rows} == {'552000000'}
    assert any(row['대체 후보'] for row in rows)

    monkeypatch.setattr('clicomap.dashboard.forecast_action_rule_view._resolve_view', resolver)
    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.forecast_notice_frontier_view import render\n'
                              'render(st.session_state.doc, st.session_state.choice, "case")', default_timeout=60)
    app.session_state['doc'] = saved['document']
    app.session_state['choice'] = detail['forecast_context']['replay_choice']
    app.run()
    assert not app.exception and list(app.dataframe[0].value.columns) == ['예보', '고농도 대응', '평상시 시행', '순집행액']
    assert [button.label for button in app.get('download_button')] == ['절충 비교 CSV']
