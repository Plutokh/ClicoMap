from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard import conversation_workspace as ui
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.assistant.pathway_edits import PUBLIC
from compound_pathway_support import BASE,CASES
from portfolio_support import resources
from municipal_support import context


@pytest.fixture
def app(monkeypatch,tmp_path):
    owner=new_id()
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *a:context())
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True))
    monkeypatch.setattr(ui,'HistoryStore',lambda *a:HistoryStore(tmp_path/'history.sqlite3'))
    return AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=60).run()


def send(app,text):
    app.chat_input(key='cw_message').set_value(text).run()
    assert not app.exception


def confirm(app):
    next(button for button in app.button if button.label==PUBLIC).click().run()
    assert not app.exception and app.session_state['cw_state']['result']


def open_details(app, tab='결과 표'):
    app.button(key='cw_result_details').click().run()
    if tab!='결과 표':
        app.radio(key='cw_result_detail_tab').set_value(tab).run()
    assert not app.exception


def pathway_tab_labels(app):
    summary_tabs = {'현재 분석', '서울 사례 추세'}
    return [tab.label for tab in app.tabs if tab.label not in summary_tabs]


def test_chat_calculation_has_scoped_conditions_and_past_observations_without_opening_editor(app):
    send(app,BASE+CASES['different_lags']);confirm(app)
    result=app.session_state['cw_state']['result']
    assert app.session_state['cw_view']=='결과'
    assert 'cw_result_pathway_trend' in {x.key for x in app.get('plotly_chart')}
    p={p['id']:p for p in result['document']['request']['policies']}
    assert p['bus']['lag_months']==6 and p['boiler']['lag_months']==2
    assert result['observation_context']['available'] and result['observation_context']['policy_effect'] is False
    open_details(app)
    assert 'pathway_observation_chart' in {x.key for x in app.get('plotly_chart')}
    assert any('과거 관측과 정책 인과효과는 별도' in c.value for c in app.caption)
    open_details(app,'저장')
    assert len(app.get('download_button'))==3
    old=deepcopy(result)
    send(app,'2027년3월 보일러 가동률120%')
    assert app.session_state['cw_view']=='대화'
    send(app,'2027년3월 보일러 가동률80%')
    assert app.session_state['cw_view']=='결과'
    assert app.session_state['cw_state']['history'][-1]['result']==old


def test_pathway_recalculation_keeps_the_requested_old_brief_seal(app):
    from clicomap.assistant.conversation_state import result_revision
    from clicomap.assistant.meeting_brief_question import VIEW, selected_record

    send(app,BASE+CASES['different_lags']);confirm(app)
    initial = app.session_state['cw_state']
    original = initial['result']
    revision = result_revision(initial)
    send(app,f'2027년3월 보일러 가동률80%로 바꾸고, 계산 기록 #{revision}을 회의용 한 장으로 보여줘.')
    updated = app.session_state['cw_state']
    assert app.session_state['cw_view']==VIEW and selected_record(updated)==(revision,original)
    assert updated['result']['observation_context']['available'] and updated['result']['seal']!=original['seal']
    boiler = next(policy for policy in updated['result']['document']['request']['policies'] if policy['id']=='boiler')
    assert boiler['duty'][2]==.8
    summary = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert all(heading in summary for heading in ('실제 적용값','숫자를 대입한 식','분석 화면 결과'))


def test_performance_question_prioritizes_branch_and_keeps_curve_and_history_tabs(app):
    send(app,BASE+'2027년12월 참여율70%미만이면 2028년1월부터 전체 예산50%, 2027년12월 참여율60%로 가정')
    confirm(app)
    open_details(app)
    tabs = pathway_tab_labels(app)
    assert tabs[0]=='성과별 예산'
    assert {'효과 경로','과거 관측'}<=set(tabs)
    table=app.dataframe[0].value
    assert table.iloc[0]['구분']=='미래 가정' and table.iloc[0]['분기후예산_원']==100000000
    send(app,'2027년12월 참여율80%로 가정')
    open_details(app)
    table=app.dataframe[0].value
    assert table.iloc[0]['분기']=='미적용' and table.iloc[0]['분기후예산_원']==200000000
    open_details(app,'저장')
    assert len(app.get('download_button'))==3


def test_missing_future_indicator_reasks_in_chat_and_cannot_be_skipped_with_editor(app):
    send(app,BASE+CASES['performance_branch'])
    assert not app.session_state['cw_state']['result']
    assert app.button(key='pathway_run_1').disabled
    send(app,'2027년12월 참여율70%미만이면 2028년1월부터 전체 예산50%')
    assert '미래 가정값' in app.session_state['cw_state']['clarification']['prompt']
    send(app,'2027년12월 참여율60%로 가정');confirm(app)
    open_details(app)
    assert app.session_state['cw_view']=='결과' and pathway_tab_labels(app)[0]=='성과별 예산'


def test_fiscal_question_starts_with_policy_caps_and_keeps_cost_history_exports(app):
    send(app,BASE+'첫해 버스 지출 상한8천만원, 보일러 지출 상한2천만원.');confirm(app)
    open_details(app)
    tabs = pathway_tab_labels(app)
    assert tabs[0]=='지출 상한'
    assert {'효과 경로','과거 관측','운영비 구성'}<=set(tabs)
    doc=app.session_state['cw_state']['result']['document']
    assert doc['schema']==2 and all(x['status']=='pass' for x in doc['policy_spend_limits'])
    send(app,'첫해 버스 지출 상한4천만원')
    open_details(app,'저장')
    assert app.session_state['cw_view']=='결과' and len(app.get('download_button'))==3
    assert app.session_state['cw_state']['result']['observation_context']['available']


def test_fiscal_editor_cannot_drop_limits_when_header_duration_changes(app):
    send(app,BASE+'첫해 버스 지출 상한8천만원, 보일러 지출 상한2천만원.');confirm(app)
    before=deepcopy(app.session_state['cw_state']['fields']['pathway_request'])
    app.button(key='cw_to_chat').click().run()
    next(item for item in app.number_input if item.label=='평가 연수').set_value(1).run()
    assert not app.exception
    assert next(b for b in app.button if b.label=='계획표의 조건·가정을 확인하고 계산').disabled
    assert app.session_state['cw_state']['fields']['pathway_request']==before
    assert any('기존 제약을 삭제하지 않았습니다' in warning.value for warning in app.warning)


def test_earmark_conversation_confirms_timing_then_shows_actual_account_table(app):
    import pyarrow as pa
    from clicomap.assistant.pathway_funds import CARRY
    send(app,BASE+CASES['earmarks'])
    assert not app.session_state['cw_state']['result']
    next(b for b in app.button if b.label==CARRY).click().run();confirm(app)
    open_details(app)
    tabs = pathway_tab_labels(app)
    assert tabs[0]=='재원 계정' and {'계정별 월 원장','효과 경로','과거 관측'}<=set(tabs)
    # Read the actual Arrow table directly; avoid the separate AppTest
    # Arrow-to-pandas reader implicated in the mixed-process Windows log.
    rows=pa.ipc.open_stream(pa.BufferReader(app.dataframe[0].proto.arrow_data.data)).read_all().to_pylist()
    assert len(rows)==3 and {r['계정'] for r in rows}=={'공통 재원','버스 전용 재원','보일러 전용 재원'}
    assert sum(r['분기반영교부_원'] for r in rows)==300000000
    open_details(app,'저장')
    assert len(app.get('download_button'))==3
    assert app.session_state['cw_state']['result']['observation_context']['available']
    send(app,'둘째해 버스 전용 교부금1억원')
    assert not app.session_state['cw_state']['result']
    assert next(b for b in app.button if b.label=='계획표의 조건·가정을 확인하고 계산').disabled


def test_fund_specific_performance_chat_prioritizes_correct_account_branch(app):
    import pyarrow as pa
    from clicomap.assistant.pathway_funds import CARRY
    send(app,BASE+CASES['earmarks']);next(b for b in app.button if b.label==CARRY).click().run();confirm(app)
    send(app,'2027년12월 참여율70%미만이면 2028년1월부터 공통 계정 예산50%, 2027년12월 참여율60%로 가정')
    open_details(app)
    assert pathway_tab_labels(app)[0]=='성과별 예산'
    rows=pa.ipc.open_stream(pa.BufferReader(app.dataframe[0].proto.arrow_data.data)).read_all().to_pylist()
    assert rows[0]['계정']=='공통 재원' and rows[0]['입력예산_원']==200000000 and rows[0]['분기후예산_원']==100000000
