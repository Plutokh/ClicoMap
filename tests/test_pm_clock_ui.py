from copy import deepcopy
from datetime import date
import pytest
from streamlit.testing.v1 import AppTest
from clicomap.planning.question_history import assess
from clicomap.data_access.question_history import load_policy_cases
from pm_clock_support import actual_inputs


@pytest.fixture(scope='module')
def actual():return actual_inputs()


def test_clock_pm_graph_and_source_view_leave_snapshot_unchanged_and_reset_with_new_record(actual):
    data,request,doc=actual
    app=AppTest.from_string("""import streamlit as st
from clicomap.dashboard.pm_clock import render
render(st.session_state['fixture_doc'])
""",default_timeout=50)
    app.session_state['fixture_doc']=deepcopy(doc);app.run();assert not app.exception
    assert next(e for e in app.expander if e.label=='PM 시간대의 완결성·시계열·원문').proto.expanded is False
    assert app.selectbox(key='qh_pm_clock_window').value=='requested'
    assert app.selectbox(key='qh_pm_clock_cell_date').value=='2025-01-22'
    app.selectbox(key='qh_pm_clock_window').set_value('prior-2024').run()
    assert any('2024-01-15' in m.value and '<svg' in m.value for m in app.markdown)
    assert app.session_state['fixture_doc']==doc
    app.selectbox(key='qh_pm_clock_cell_date').set_value('2024-01-19').run()
    assert app.session_state['fixture_doc']==doc
    app.selectbox(key='qh_pm_clock_window').set_value('prior-2023').run()
    assert any('시간대 완비 평균 없음' in m.value for m in app.markdown) and app.session_state['fixture_doc']==doc
    app.session_state['fixture_doc']=assess(data,dict(request,question='새로운 실제 질문'));app.run()
    assert not app.exception and app.selectbox(key='qh_pm_clock_window').value=='requested'
    assert app.selectbox(key='qh_pm_clock_cell_date').value=='2025-01-22'


def test_explicit_case_keeps_cost_health_missing_and_new_question_clears_pm_views(monkeypatch,actual):
    from clicomap.dashboard import question_history as ui
    from clicomap.reporting.pm_clock import summary
    data,_,_=actual;monkeypatch.setattr(ui,'_load',lambda *a,**k:deepcopy(data));monkeypatch.setattr(ui,'_cases',lambda *a:load_policy_cases('11680'))
    script="""import streamlit as st
from clicomap.dashboard.question_history import render
q=st.text_input('검수 질문',value='강남구 공고 시간 과거 관측')
st.session_state['pm_test_result']=render(q,{'fields':{'region':'11680'}},[{'code':'11680','name':'서울 강남구'}],review=True,
 requested_targets=['observations','public_cost','health'])
"""
    app=AppTest.from_string(script,default_timeout=50).run();assert not app.exception and not app.get('download_button')
    app.selectbox(key='qh_case_choice').set_value('airkorea_1026').run()
    assert app.date_input(key='qh_start').value is None
    app.button(key='qh_use_case').click().run();assert app.date_input(key='qh_start').value==date(2025,1,15)
    app.button(key='qh_calculate').click().run();assert not app.exception
    doc=app.session_state['pm_test_result'];notice=summary(doc['pm_clock_context'])
    assert any(n.value==notice for n in app.markdown)
    assert all(not any(n.value==notice for n in e.markdown) for e in app.expander)
    assert [r['status'] for r in doc['answer_scope']['items']]==['available','missing','missing']
    assert {'qh_html','qh_csv','qh_json'}<={b.key for b in app.get('download_button')}
    old=doc['content_hash'];app.selectbox(key='qh_pm_clock_window').set_value('prior-2024').run()
    app.selectbox(key='qh_pm_clock_cell_date').set_value('2024-01-19').run()
    assert app.session_state['pm_test_result']['content_hash']==old
    app.date_input(key='qh_start').set_value(date(2025,1,16)).run()
    assert app.session_state['pm_test_result'] is None and not app.get('download_button')
    app.text_input[0].set_value('새 질문·날짜 없음').run()
    assert not app.exception and app.date_input(key='qh_start').value is None
    assert not any(s.key in ('qh_pm_clock_window','qh_pm_clock_cell_date') for s in app.selectbox)


def test_source_unavailable_note_is_visible_without_opening_a_folded_panel(monkeypatch,actual):
    from clicomap.dashboard import question_history as ui
    data=deepcopy(actual[0]);data.pop('pm_clock_data');data['source'].pop('pm_clock')
    notice='합성 검수: PM 시간 원문 미확보이며 기존 일평균 유지'
    data['source']['pm_clock_status']=notice
    monkeypatch.setattr(ui,'_load',lambda *a,**k:deepcopy(data));monkeypatch.setattr(ui,'_cases',lambda *a:load_policy_cases('11680'))
    app=AppTest.from_string("""import streamlit as st
from clicomap.dashboard.question_history import render
st.session_state['pm_test_result']=render('합성미확보UI',{'fields':{'region':'11680'}},[{'code':'11680','name':'서울 강남구'}],
 review=True,requested_targets=['observations'])
""",default_timeout=50).run()
    app.selectbox(key='qh_case_choice').set_value('airkorea_1026').run();app.button(key='qh_use_case').click().run();app.button(key='qh_calculate').click().run()
    assert not app.exception
    doc=app.session_state['pm_test_result'];assert 'pm_clock_context' not in doc and doc['windows'][0]['valid_days']==15
    assert any(n.value==notice for n in app.info) and all(not any(n.value==notice for n in e.info) for e in app.expander)
    assert len(app.get('download_button'))==3
