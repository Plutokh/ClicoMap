from copy import deepcopy
from streamlit.testing.v1 import AppTest
from weather_clock_support import real_inputs


def test_weather_views_are_display_only_and_record_change_resets():
    from clicomap.planning.question_history import assess
    data,request,doc=real_inputs()
    app=AppTest.from_string("""import streamlit as st
from clicomap.dashboard.weather_clock import render
render(st.session_state['fixture_doc'])
""",default_timeout=60)
    app.session_state['fixture_doc']=deepcopy(doc);app.run();assert not app.exception
    assert app.expander[0].proto.expanded is False
    assert app.selectbox(key='qh_weather_clock_window').value=='requested'
    app.selectbox(key='qh_weather_clock_window').set_value('prior-2020').run()
    assert any('2020-01-30' in m.value and m.value.count('<svg ')==4 for m in app.markdown)
    app.selectbox(key='qh_weather_clock_date').set_value('2020-02-01').run()
    assert app.session_state['fixture_doc']==doc
    app.session_state['fixture_doc']=assess(data,dict(request,question='변경한 질문'));app.run()
    assert not app.exception and app.selectbox(key='qh_weather_clock_window').value=='requested'
    assert app.selectbox(key='qh_weather_clock_date').value=='2023-02-06'


def test_missing_archive_notice_keeps_other_question_content():
    app=AppTest.from_string("""from clicomap.dashboard.weather_clock import render
render({'source_snapshot':{'weather_clock_status':'검수 미확보: 기존 PM 조회 유지'}})
""").run()
    assert not app.exception and app.info[0].value=='검수 미확보: 기존 PM 조회 유지' and not app.selectbox
