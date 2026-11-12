import csv
from io import StringIO
from unittest.mock import Mock

from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve as action_resolve
from clicomap.assistant.forecast_notice_response_weight_input import resolve
from clicomap.assistant.forecast_operation_question import BACK, DATES
from clicomap.planning.documents import fingerprint
from clicomap.reporting.forecast_notice_operation import export
from portfolio_support import ADVANCE_OPENING, resources


def test_notice_candidate_operation_reuses_confirmed_conditions_and_exact_observations(monkeypatch):
    from clicomap.assistant import forecast_notice_operation_question as question
    from clicomap.reporting import forecast_notice_day_evidence as evidence

    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    cache = {}

    def resolver(doc, choice):
        key = fingerprint(choice)
        if key not in cache:
            cache[key] = action_resolve(doc, choice)
        return cache[key]

    def ask(state, text):
        return respond(state, text, data, today='2026-11-10', use_llm=state is not None,
                       config=object() if state is not None else None, action_review_resolver=resolver)

    state = ask(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.')
    initial, revision = state['result'], state['revision']

    def forbidden(*args, **kwargs):
        raise AssertionError('Use the same saved forecast, policy and funding')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    for text in (
        '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, 도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?',
        '공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. 고농도 최소 9일, 평상시 최대 20일',
        '같은 후보 예보별 비교',
        '예산을 8억원까지 늘리면 목표를 맞출 수 있어?',
    ):
        state = ask(state, text)
    compare = Mock(wraps=question.build)
    monkeypatch.setattr(question, 'build', compare)
    pending = ask(state, 'Timestral과 비선형 회귀 중 더 정확한 쪽이 더 많이 대응했어?')
    assert '어느 한 금액' in pending['messages'][-1]['content'] and not compare.called
    pending = ask(pending, '최소 충족 예산으로')
    assert '어느 공지일 후보' in pending['messages'][-1]['content'] and not compare.called
    pending_choice = pending['forecast_context']['replay_choice']
    doc = initial['document']
    status, value, _ = resolve(doc, pending_choice['notice_scope'], resolver)
    assert status == 'result' and value['budget'] == 552_000_000
    case = next(row for row in value['cases'] if row['dates'] == ('2026-03-28', '2026-04-04'))
    active = ask(pending, f'후보 {case["index"]}번')
    assert active['result'] == initial and active['revision'] == revision
    choice = active['forecast_context']['replay_choice']
    assert choice['notice_scope']['notice_amount'] == 552_000_000
    assert choice['forecast_operation_pair']['models'] == ['timestral_pm', 'boosted_pm']
    _, value, _ = resolve(doc, choice['notice_scope'], resolver)
    report = value['operation_review']['result']
    assert compare.call_count == 1 and set(report['skill']) == {1, 2}
    assert report['clocks'] == {'traffic': 2, 'water': 1} and report['recheck']
    for horizon, record in report['skill'].items():
        for only_high, score in record['scores'].items():
            assert score['evidence']['horizon'] == horizon
            assert score['evidence']['dates'] == (value['high'] if only_high else 120)
            for model, mae in score['mae'].items():
                rows = [row for row in doc['daily'] if row['horizon'] == horizon and row['model'] == model
                        and (not only_high or row['event'])]
                assert mae == sum(abs(row['predicted'] - row['observed']) for row in rows) / len(rows)
    current = compare.call_args.args[1]
    archived = next(ledger for model, _, ledger, _ in evidence.candidate_replays(doc, current, value, case, ['timestral_pm']))
    refund = next(row for row in archived['rows'] if (row['day'], row['action']) == ('2026-04-04', 'water'))
    assert refund['status'] == 'notice_cancelled' and refund['refund_credited_krw'] == 2_000_000
    rows = list(csv.DictReader(StringIO(export(report, '당진').decode('utf-8-sig'))))
    assert len(rows) == 2 * len(report['changed']) > 0
    assert all(row['공지 후보'] == str(case['index']) and row['총예산(원)'] == '552000000' for row in rows)
    assert {row['예보 관측 시점(일 전)'] for row in rows} == {'1', '2'}
    assert any(row['순집행액(원)'] != '0' for row in rows)

    from clicomap.assistant.forecast_notice_day_question import BACK as DAY_BACK, CASH

    cash_prompt = ask(active, CASH)
    assert '어느 시행일' in cash_prompt['messages'][-1]['content']
    cash_result = ask(cash_prompt, '4월 4일')
    cash_choice = cash_result['forecast_context']['replay_choice']
    assert cash_choice['notice_return'] == choice
    assert cash_choice['notice_day']['case'] == case['index']
    assert cash_choice['notice_amount'] == 552_000_000
    assert cash_result['result'] == initial and cash_result['revision'] == revision
    _, cash_value, _ = resolve(doc, cash_choice, resolver)
    assert cash_value['day_review']['day'] == '2026-04-04'
    group = cash_value['day_review']['evidence']['2026-04-04', 'water']['models']
    assert [row['model'] for row in group] == ['timestral_pm', 'boosted_pm']
    assert group[0]['ledger']['cash_evidence']['decision']['required_krw'] == 4_000_000
    assert 'service' not in group[0]['ledger']['cash_evidence']
    cash_follow = ask(cash_result, '그날은 왜 예산이 부족했어?')
    assert cash_follow['forecast_context']['replay_choice']['notice_day']['resolved'] == '2026-04-04'
    assert ask(cash_follow, DAY_BACK)['forecast_context']['replay_choice'] == choice
    water_cash = ask(active, '4월 4일 도로 살수 예산 흐름 보기')
    assert '도로 살수에 사용 가능한 계정' in water_cash['messages'][-1]['content']
    assert '공지 후 예약 취소' in water_cash['messages'][-1]['content']

    from clicomap.assistant.forecast_notice_clock_question import BACK as CLOCK_BACK, MODES

    clock = ask(active, '하루 일찍 판단하면 같은 예산에서 대응이 어떻게 달라져?')
    assert '무엇을 정할까요' in clock['messages'][-1]['content']
    clock = ask(clock, next(label for label, mode in MODES.items() if mode == 'observation'))
    assert '어느 조치' in clock['messages'][-1]['content']
    clock = ask(clock, '도로 살수')
    clock_scope = clock['forecast_context']['replay_choice']['clock_scope']
    status, comparison, _ = resolve(doc, clock_scope, resolver)
    assert status == 'result' and comparison['budget'] == 552_000_000
    timing = comparison['clock_review']
    assert timing['case'] == case['index'] and timing['mode'] == 'observation'
    assert (timing['clock_before'], timing['clock_after'], timing['lead_before'], timing['lead_after']) == (1, 2, 1, 1)
    assert timing['recheck'] and [v['model'] for v in timing['models']] == choice['forecast_operation_pair']['models']
    assert clock['result'] == initial and clock['revision'] == revision
    assert timing['changed'] and any(v['action'] == 'water' for v in timing['changed'])
    assert all(v['before']['ledger']['decision_day'] == v['after']['ledger']['decision_day'] for v in timing['changed'])
    assert ask(clock, CLOCK_BACK)['forecast_context']['replay_choice'] == choice

    booking = ask(active, '도로 살수 예약 확정일을 하루 앞당겨 비교')
    assert '시행 2일 전 확정에 사용할 수 없습니다' in booking['messages'][-1]['content']
    both = ask(booking, next(label for label, mode in MODES.items() if mode == 'both'))
    both_scope = both['forecast_context']['replay_choice']['clock_scope']
    _, comparison, _ = resolve(doc, both_scope, resolver)
    timing = comparison['clock_review']
    assert (timing['clock_before'], timing['clock_after'], timing['lead_before'], timing['lead_after']) == (1, 2, 1, 2)
    assert any(v['before']['ledger']['decision_day'] != v['after']['ledger']['decision_day'] for v in timing['changed'])

    overlap = report['response_overlap']
    a, b = report['cases']
    assert sum(overlap.values()) == report['high']
    assert overlap['both'] + overlap['first_only'] == a['served']
    assert overlap['both'] + overlap['second_only'] == b['served']
    score = ask(active, '이틀 전 고농도일만 보면?')
    assert '비선형 회귀 쪽이 2.31µg/m³ 낮았습니다' in score['messages'][-1]['content']
    assert '**주의사항**' in score['messages'][-1]['content']
    assert score['result'] == initial and score['revision'] == revision
    assert ask(score, '예보 점수 차이와 추론시간 보기')['forecast_context']['replay_choice']['notice_scope']['notice_amount'] == 552_000_000
    assert score['forecast_context']['replay_choice']['forecast_operation_pair']['view'] == 'skill'
    assert ask(score, DATES)['forecast_context']['replay_choice']['forecast_operation_pair']['view'] == 'dates'
    episodes = ask(score, '고농도가 시작하는 날과 이어지는 날의 대응을 비교해줘')
    episode_choice = episodes['forecast_context']['replay_choice']
    assert episode_choice['forecast_operation_pair']['view'] == 'episodes'
    assert episode_choice['notice_scope']['notice_amount'] == 552_000_000
    assert episode_choice['forecast_operation_pair']['case'] == case['index']
    assert '552,000,000원' in episodes['messages'][-1]['content'] and '이틀 안 대응' in episodes['messages'][-1]['content']
    assert ask(episodes, '이틀 전 고농도일만 보면?')['forecast_context']['replay_choice']['forecast_operation_pair']['view'] == 'skill'
    returned = ask(score, BACK)
    assert returned['forecast_context']['replay_choice'] == state['forecast_context']['replay_choice']
    assert returned['result'] == initial and compare.call_count == 1

    monkeypatch.setattr('clicomap.dashboard.forecast_action_rule_view._resolve_view', resolver)
    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.forecast_notice_operation_view import render\n'
                              'render(st.session_state.doc, st.session_state.choice, "case")', default_timeout=60)
    app.session_state['doc'] = doc
    app.session_state['choice'] = score['forecast_context']['replay_choice']
    app.run()
    assert not app.exception
    assert '첫 방법 − 둘째' in app.dataframe[0].value.columns
    assert any('이틀 전 · 25일' in row.value for row in app.caption)
    assert any('차량 운행제한 이틀 전' in row.value and '도로 살수 전날' in row.value for row in app.caption)
    assert [row.label for row in app.get('download_button')] == ['달라진 날짜 CSV']


def test_notice_operation_followup_does_not_read_a_budget_edit_as_a_case_selection():
    from clicomap.assistant.forecast_notice_operation_question import requested

    previous = dict(notice_scope={'notice_weight': True}, forecast_operation_pair={'case': 3})
    assert requested('후보 9번', previous)['case'] == 9
    assert requested('후보 9번에서 예산을 8억으로 바꾸면?', previous) is None
    assert requested('후보 3번의 예보 정확도와 대응 차이 비교', None)['case'] == 3
