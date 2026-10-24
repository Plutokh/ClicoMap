from datetime import date
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest


@pytest.fixture
def app(monkeypatch):
    from clicomap.dashboard import question_history as ui
    n=370;dates=pd.date_range('2024-01-01',periods=n)
    obs=pd.DataFrame(dict(sgg_code=['11680']*n,date=dates,pm25=[10.]*n,quality_flag=['observed']*n,
        is_real=[True]*n,is_interpolated=[False]*n,timezone=['Asia/Seoul']*n,source_sha256=['a'*64]*n))
    monkeypatch.setattr(ui,'_load',lambda *a:dict(observed=obs,weather=pd.DataFrame(),predictions=pd.DataFrame(),source={'model_status':'합성 관측만 사용'}))
    monkeypatch.setattr(ui,'revisions',lambda *a:())
    script="""import streamlit as st
from clicomap.dashboard.question_history import render
q=st.text_input('질문',value='강남구 차량규제')
r=render(q,{'fields':{'region':'11680','days':2}},[{'code':'11680','name':'서울 강남구'}])
st.session_state['tested_history']=r
"""
    return AppTest.from_string(script,default_timeout=30).run()


def test_explicit_date_compare_reports_and_stale(app):
    assert not app.exception and app.date_input(key='qh_start').value is None
    app.button(key='qh_calculate').click().run();assert app.error
    app.date_input(key='qh_start').set_value(date(2025,1,1))
    app.button(key='qh_calculate').click().run()
    assert not app.exception and not app.error
    assert app.session_state['tested_history']['windows'][0]['valid_days']==2
    assert {'qh_html','qh_csv','qh_json'}<={b.key for b in app.get('download_button')}
    app.number_input(key='qh_days').set_value(3).run()
    assert app.session_state['tested_history'] is None and not app.get('download_button')
    assert any('변경' in w.value for w in app.warning)


def test_future_and_new_question_do_not_reuse_old_context(app):
    app.date_input(key='qh_start').set_value(date(2026,1,1));app.button(key='qh_calculate').click().run()
    assert not app.exception and app.session_state['tested_history']['windows'][0]['valid_days']==0
    app.text_input[0].set_value('강남구 실내정화 정책').run()
    assert not app.exception and app.session_state['tested_history'] is None
    assert app.date_input(key='qh_start').value is None and not app.get('download_button')


def test_source_revision_invalidates_context(app,monkeypatch):
    from clicomap.dashboard import question_history as ui
    app.date_input(key='qh_start').set_value(date(2025,1,1));app.button(key='qh_calculate').click().run()
    monkeypatch.setattr(ui,'revisions',lambda *a:('changed',))
    app.run();assert not app.get('download_button') and app.session_state['tested_history'] is None


def test_timeline_view_is_presentation_only_and_new_result_resets_selection(app):
    app.date_input(key='qh_start').set_value(date(2025,1,1));app.button(key='qh_calculate').click().run()
    assert not app.exception and app.selectbox(key='qh_plot_window').value=='requested'
    before=app.session_state['tested_history']['content_hash']
    app.selectbox(key='qh_plot_window').select('prior-2024').run()
    assert not app.exception and app.session_state['tested_history']['content_hash']==before
    assert app.session_state['tested_history']['request']['start']=='2025-01-01'
    assert {'qh_html','qh_csv','qh_json'}<={b.key for b in app.get('download_button')}
    app.number_input(key='qh_days').set_value(3).run()
    assert not app.get('download_button')
    app.button(key='qh_calculate').click().run()
    assert not app.exception and app.selectbox(key='qh_plot_window').value=='requested'
