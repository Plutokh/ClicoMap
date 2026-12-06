from streamlit.testing.v1 import AppTest


def test_period_review_reaches_compact_results_history_and_assurance(monkeypatch,tmp_path):
    from clicomap.dashboard import conversation_workspace as ui
    from clicomap.dashboard.conversation_history import HistoryStore,new_id
    from scripts.research.audit_question_flows import resources
    owner=new_id()
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True))
    store=HistoryStore(tmp_path/'review.sqlite3')
    monkeypatch.setattr(ui,'HistoryStore',lambda *a:store)
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=45).run()
    app.chat_input(key='cw_message').set_value('2026년5월부터10월까지 PM2.5 예측 정확도를 비교해줘').run()
    assert not app.exception and not app.session_state['cw_state']['result']
    app.chat_input(key='cw_message').set_value('서울 강남구야').run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert app.session_state['cw_state']['result']['kind']=='forecast_review'
    assert [t.label for t in app.tabs]==['모델별 오차','고농도·급상승','예측·관측','학습 경계·한계']
    assert len(app.dataframe[0].value)==9 and len(app.get('download_button'))==3 and len(app.chat_input)==1
    assert store.analyses(owner)
    app.chat_input(key='cw_message').set_value('고농도인 날은 얼마나 과소예측했어?').run()
    assert not app.exception
    assert app.metric[2].value=='0/1 지역·일'
    app.button(key='cw_to_conditions').click().run()
    assert not app.exception and app.session_state['cw_view']=='조건·근거'
    app.button(key='cw_browse_validation').click().run()
    assert not app.exception
    current=next(tab for tab in app.tabs if tab.label=='이번 질문 검토')
    assert '동결 예측9종' in str(current.dataframe[0].value)


def test_legacy_seven_method_result_still_renders_without_new_unavailable_choices():
    import json
    from pathlib import Path
    fixture=Path(__file__).parent/'fixtures/forecast_review_v1_2026_05_02.json'
    app=AppTest.from_string('import json\nfrom clicomap.dashboard.forecast_review_answer import render\nrender(json.loads('+repr(fixture.read_text(encoding='utf-8'))+'))',default_timeout=45).run()
    assert not app.exception and len(app.dataframe[0].value)==7
    assert len(app.selectbox[0].options)==7


def test_single_day_range_has_visible_extent_and_municipalities_are_not_joined():
    import pandas as pd
    import pytest
    from clicomap.dashboard.forecast_review_answer import series_figure
    row=dict(region='11680',date='2026-05-02',lower=10.,upper=40.,predicted=20.,observed=47.)
    fig=series_figure(pd.DataFrame([row]))
    assert fig.layout.xaxis.type=='category'
    interval=next(t for t in fig.data if t.name=='범위 상·하한')
    assert interval.y[0]-interval.error_y.array[0]==10 and interval.y[0]+interval.error_y.array[0]==40
    with pytest.raises(ValueError,match='서로 다른 구'):series_figure(pd.DataFrame([row,dict(row,region='11110')]))


def test_whole_city_plot_has_explicit_municipality_selection_and_keeps_pooled_scores():
    import json
    app=AppTest.from_string('from clicomap.reporting.forecast_review import build\nfrom clicomap.dashboard.forecast_review_answer import render\nrender(build("SEOUL25","2026-05-02","2026-05-02","PM2.5 고농도일의 과소예측을 그래프로 보여줘"))',default_timeout=45).run()
    assert not app.exception and app.metric[0].value=='25 지역·일'
    assert len(app.selectbox)==2 and len(app.selectbox[1].options)==25
    spec=json.loads(app.get('plotly_chart')[0].proto.spec)
    assert all(len(t['x'])==1 for t in spec['data'])


def test_month_change_shows_the_calendar_result_in_analysis_and_model_record():
    from clicomap.assistant.conversation import respond

    region = {'regions':[{'code':'11680','name':'서울특별시 강남구'}]}
    state = respond(None,'서울 강남구 하루 앞 예측을 2025년 2월로 검토하고 있습니다. 기준은 50 이상입니다.',region,today='2026-11-21')
    state = respond(state,'2월에서 3월로 바꿀 때 예보 입력 기준일이 어떻게 바뀌나요?',region,today='2026-11-21')
    result_app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.forecast_review_answer import render\nrender(st.session_state.saved)',default_timeout=60)
    result_app.session_state['saved'] = state['result']
    result_app.run()
    assert not result_app.exception
    dates = '2025-01-31 ~ 2025-02-27 → 2025-02-28 ~ 2025-03-30'
    assert any(dates in item.value for item in result_app.caption)
    model_app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\nrender(st.session_state.saved)',default_timeout=60)
    model_app.session_state['saved'] = state
    model_app.run()
    assert not model_app.exception
    columns = next(item.proto.body for item in model_app.get('html') if 'cw-calculation-record' in item.proto.body)
    assert '관측 50µg/m³ 이상' in columns and dates in columns
    assert '2025-03-01 − 1일 = 2025-02-28' in columns
