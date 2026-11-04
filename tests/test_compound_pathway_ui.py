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


def test_chat_calculation_has_scoped_conditions_and_past_observations_without_opening_editor(app):
    send(app,BASE+CASES['different_lags']);confirm(app)
    result=app.session_state['cw_state']['result']
    assert app.session_state['cw_view']=='결과' and len(app.get('download_button'))==3
    p={p['id']:p for p in result['document']['request']['policies']}
    assert p['bus']['lag_months']==6 and p['boiler']['lag_months']==2
    assert result['observation_context']['available'] and result['observation_context']['policy_effect'] is False
    assert 'pathway_observation_chart' in {x.key for x in app.get('plotly_chart')}
    assert any('과거 관측과 정책 인과효과는 별도' in c.value for c in app.caption)
    old=deepcopy(result)
    send(app,'2027년3월 보일러 가동률120%')
    assert app.session_state['cw_view']=='대화'
    send(app,'2027년3월 보일러 가동률80%')
    assert app.session_state['cw_view']=='결과'
    assert app.session_state['cw_state']['history'][-1]['result']==old


def test_performance_question_prioritizes_branch_and_keeps_curve_and_history_tabs(app):
    send(app,BASE+'2027년12월 참여율70%미만이면 2028년1월부터 전체 예산50%, 2027년12월 참여율60%로 가정')
    confirm(app)
    assert app.tabs[0].label=='성과별 예산'
    assert {'효과 경로','과거 관측'}<={tab.label for tab in app.tabs}
    table=app.dataframe[0].value
    assert table.iloc[0]['구분']=='미래 가정' and table.iloc[0]['분기후예산_원']==100000000
    send(app,'2027년12월 참여율80%로 가정')
    table=app.dataframe[0].value
    assert table.iloc[0]['분기']=='미적용' and table.iloc[0]['분기후예산_원']==200000000
    assert len(app.get('download_button'))==3


def test_missing_future_indicator_reasks_in_chat_and_cannot_be_skipped_with_editor(app):
    send(app,BASE+CASES['performance_branch'])
    assert not app.session_state['cw_state']['result']
    assert app.button(key='pathway_run_1').disabled
    send(app,'2027년12월 참여율70%미만이면 2028년1월부터 전체 예산50%')
    assert '미래 가정값' in app.session_state['cw_state']['clarification']['prompt']
    send(app,'2027년12월 참여율60%로 가정');confirm(app)
    assert app.session_state['cw_view']=='결과' and app.tabs[0].label=='성과별 예산'


def test_fiscal_question_starts_with_policy_caps_and_keeps_cost_history_exports(app):
    send(app,BASE+'첫해 버스 지출 상한8천만원, 보일러 지출 상한2천만원.');confirm(app)
    assert app.tabs[0].label=='지출 상한'
    assert {'효과 경로','과거 관측','운영비 구성'}<={tab.label for tab in app.tabs}
    doc=app.session_state['cw_state']['result']['document']
    assert doc['schema']==2 and all(x['status']=='pass' for x in doc['policy_spend_limits'])
    send(app,'첫해 버스 지출 상한4천만원')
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
