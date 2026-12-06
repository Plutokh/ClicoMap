from copy import deepcopy
from unittest.mock import Mock

from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.dashboard import forecast_action_rule_view as view
from clicomap.dashboard.conversation_history import HistoryStore, new_id
from clicomap.dashboard.conversation_workspace import NOTICE_BUDGET_VIEW_CACHE
from clicomap.planning.documents import fingerprint
from portfolio_support import ADVANCE_OPENING, resources


def test_reuse_is_bound_to_the_document_choice_and_session_and_never_caches_prompts(monkeypatch):
    session = {'cw_thread_id': 'a'}
    monkeypatch.setattr(view.st, 'session_state', session)
    resolve = Mock(return_value=('advance', {'notice_search': {'budget_review': {}}}, ()))
    monkeypatch.setattr(view.intake, 'resolve', resolve)
    doc = {'region': '당진시', 'fixed': 500}
    choice = {'action_rule_review': {'view': 'advance', 'advance': {'notice_search_query': {'scope': '공지'},
                                                                   'notice_budget': 800}}}

    def render(document=doc, request=choice):
        return view._resolve_view(document, request, fingerprint(request))

    assert render() == render(deepcopy(doc), deepcopy(choice)) and resolve.call_count == 1
    changed = dict(doc, fixed=600)
    render(changed)
    assert resolve.call_count == 2
    session['cw_thread_id'] = 'b'
    render(changed)
    assert resolve.call_count == 3
    monkeypatch.setattr(view.st, 'session_state', {'cw_thread_id': 'b'})
    render(changed)
    assert resolve.call_count == 4

    resolve.return_value = ('prompt', '확인할 예산을 알려주세요.', ())
    request = deepcopy(choice)
    request['action_rule_review']['advance']['notice_budget'] = 600
    assert render(changed, request)[0] == render(changed, request)[0] == 'prompt'
    assert resolve.call_count == 6 and NOTICE_BUDGET_VIEW_CACHE not in view.st.session_state


def test_budget_edge_reply_first_render_and_tabs_share_one_ledger(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    state = None
    for question in (
        ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.',
        '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, 도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?',
        '공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. '
        '고농도 최소 9일, 평상시 최대 20일, 취소 비용 최소',
        '같은 후보 예보별 비교',
        '예산을 8억원까지 늘리면 목표를 맞출 수 있어?',
    ):
        state = respond(state, question, data, today='2026-11-10')
    resolve = Mock(wraps=view.intake.resolve)
    monkeypatch.setattr(view.intake, 'resolve', resolve)
    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.forecast_action_rule_view import render\n'
                              'from clicomap.dashboard.conversation_workspace import _send\n'
                              'if question := st.session_state.pop("edge_question", None):\n'
                              '    _send(question, st.session_state.resources, None, False)\n'
                              'state = st.session_state.cw_state\n'
                              'render(state["result"]["document"], state["forecast_context"]["replay_choice"], '
                              'state["result"]["seal"], "당진시")', default_timeout=60)
    app.session_state['cw_state'] = state
    app.session_state['cw_transcript'] = deepcopy(state['messages'])
    app.session_state['cw_history_store'] = HistoryStore()
    app.session_state['cw_history_owner'] = new_id()
    app.session_state['cw_thread_id'] = new_id()
    app.session_state['resources'] = data
    app.session_state['edge_question'] = '왜 이 금액부터 목표를 맞춰?'
    app.run()
    assert not app.exception and resolve.call_count == 1
    assert any('552,000,000원' in item.value for item in app.caption)
    assert '미충족에서 충족' in app.session_state['cw_state']['messages'][-1]['content']
    panel = next(item for item in app.segmented_control if item.key.startswith('notice_edge_panel_'))
    panel.set_value('예보별 목표').run()
    assert not app.exception and resolve.call_count == 1
    assert any(value == '8 → 9일' for value in app.dataframe[0].value['고농도'])
    app.segmented_control(key=panel.key).set_value('바뀐 조치').run()
    assert not app.exception and resolve.call_count == 1
    assert any('03-30' in value for value in app.dataframe[0].value['시행일·조치'])

    app.session_state['edge_question'] = '왜 예산을 더 늘리면 목표를 못 맞춰?'
    app.run()
    assert not app.exception and resolve.call_count == 2
    assert any('697,000,000원' in item.value for item in app.caption)
    assert any('04-13' in value for value in app.dataframe[0].value['시행일·조치'])
    assert '충족에서 미충족' in app.session_state['cw_state']['messages'][-1]['content']
