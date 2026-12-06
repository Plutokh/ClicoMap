from copy import deepcopy
import csv
from io import StringIO
from unittest.mock import Mock

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve as action_resolve
from clicomap.assistant.forecast_notice_day_question import BACK, requested
from clicomap.assistant.forecast_notice_response_weight_input import resolve
from clicomap.assistant.forecast_response_weight_question import PEAK
from clicomap.dashboard.forecast_notice_model_date_view import export
from clicomap.planning.documents import fingerprint
from portfolio_support import ADVANCE_OPENING, resources


def test_candidate_date_intake_stays_with_the_existing_policy():
    scope = {'notice_weight': True}
    first = requested('후보 7번의 4월 4일 판단 근거', scope)
    assert first['notice_day'] == {'case': 7, 'parts': [4, 4]}
    assert requested('후보 9번 날짜 근거', scope)['notice_day'] == {'case': 9, 'parts': []}
    assert requested('후보 9번', scope) is None
    assert requested('후보 9번', first)['notice_day'] == {'case': 9, 'parts': [4, 4]}
    assert requested('후보 9번의 4월 4일 판단 근거, 예산을 8억으로', first) is None
    assert requested('왜 그날 대응 안 했어?', scope)['notice_day']['case'] is None
    assert requested(BACK, first) == scope


def test_same_budget_notice_evidence_reproduces_the_reservation_and_refund(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.assistant import forecast_notice_day_question as questions

    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    cache = {}

    def resolver(doc, choice):
        key = fingerprint(choice)
        if key not in cache:
            cache[key] = action_resolve(doc, choice)
        return cache[key]

    def ask(state, question):
        return respond(state, question, data, today='2026-11-10', use_llm=state is not None,
                       config=object() if state is not None else None, action_review_resolver=resolver)

    state = ask(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.')
    original = deepcopy(state['result'])
    revision = state['revision']

    def forbidden(*args, **kwargs):
        raise AssertionError('Use the saved archive, budget and local intake')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    proof = Mock(wraps=questions.compare)
    monkeypatch.setattr(questions, 'compare', proof)
    for question in (
        '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, 도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?',
        '공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. 고농도 최소 9일, 평상시 최대 20일',
        '같은 후보 예보별 비교',
        '예산을 8억원까지 늘리면 목표를 맞출 수 있어?',
        PEAK,
        '최소 충족 예산으로',
    ):
        state = ask(state, question)
        assert state['result'] == original and state['revision'] == revision
    doc = original['document']
    choice = state['forecast_context']['replay_choice']
    status, report, _ = resolve(doc, choice, resolver)
    assert status == 'result' and report['budget'] == 552_000_000
    index = next(case['index'] for case in report['eligible'] for model in case['forecasts']
                 if model['model'] == 'timestral_pm' and any(row[:3] == ('2026-04-04', 'water', 'notice_cancelled')
                                                            for row in model['trace']))
    pending = ask(state, '4월 4일은 왜 대응하지 않았어?')
    assert '어느 공지일 후보' in pending['messages'][-1]['content'] and not proof.called
    candidate = ask(pending, f'후보 {index}번')
    focus = candidate['forecast_context']['replay_choice']
    assert focus['notice_day']['resolved'] == '2026-04-04' and focus['notice_amount'] == 552_000_000
    assert candidate['result'] == original and candidate['revision'] == revision
    assert '2026-04-07' in candidate['messages'][-1]['content']
    status, after, _ = resolve(doc, focus, resolver)
    assert status == 'result' and after['eligible'] == report['eligible']
    assert proof.call_count == 1
    review = after['day_review']
    key = ('2026-04-04', 'water')
    group = review['evidence'][key]
    actual = next(item for item in group['models'] if item['model'] == 'timestral_pm')
    ledger = actual['ledger']
    assert ledger['status'] == 'notice_cancelled' and ledger['cancelled_on'] == '2026-04-04'
    assert ledger['hold_krw'] == 4_000_000 and ledger['refund_krw'] == 2_000_000
    assert ledger['refund_credit_day'] == '2026-04-07' and ledger['refund_credited_krw'] == 2_000_000
    assert ledger['spent_krw'] == 2_000_000
    archived = next(row for row in doc['daily'] if row['date'] == review['day']
                    and row['model'] == 'timestral_pm' and row['horizon'] == 1)
    assert actual['signal'] == archived[group['field']]
    assert group['observed'] == archived['observed'] and ledger['as_of'] == '2026-04-03'
    rows = list(csv.DictReader(StringIO(export(key, group, case=index, budget=after['budget']).decode('utf-8-sig'))))
    assert len(rows) == 4 and all(row['후보 번호'] == str(index) and row['총예산(원)'] == '552000000' for row in rows)
    assert any(row['환급 예정일'] == '2026-04-07' and row['기간 내 입금액(원)'] == '2000000' for row in rows)

    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.forecast_notice_day_view import render\n'
                              'render(st.session_state.proof, 552000000, "case", lambda text: None)', default_timeout=60)
    app.session_state['proof'] = review
    app.run()
    assert not app.exception and list(app.dataframe[0].value.columns) == ['예보', '예보값(µg/m³)', '판정', '확정 전 가용액']
    assert [item.label for item in app.get('download_button')] == ['당일 근거 CSV']
    returned = ask(candidate, BACK)
    assert returned['forecast_context']['replay_choice'] == choice and returned['result'] == original
