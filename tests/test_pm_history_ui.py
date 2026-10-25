from copy import deepcopy
import pytest
from streamlit.testing.v1 import AppTest
from clicomap.reporting.pm_clock import summary
from pm_history_support import actual_inputs


@pytest.fixture(scope='module')
def actual():return actual_inputs()


def test_proxy_notice_and_original_addresses_visible_with_immutable_views(actual):
    doc=actual[2]
    app=AppTest.from_string("""import streamlit as st
from clicomap.dashboard.pm_clock import render
render(st.session_state['fixture_doc'])
""",default_timeout=50)
    app.session_state['fixture_doc']=deepcopy(doc);app.run();assert not app.exception
    notice=summary(doc['pm_clock_context'])
    assert any(m.value==notice for m in app.markdown)
    assert all(not any(m.value==notice for m in e.markdown) for e in app.expander)
    assert next(e for e in app.expander if e.label=='PM 시간대의 완결성·시계열·원문').proto.expanded is False
    frame=app.dataframe[0].value
    assert '대용' in frame.iloc[0]['대조방식'] and '서울 강남구 학동로 426' in frame.iloc[0]['원문주소']
    assert app.selectbox(key='qh_pm_clock_cell_date').value=='2025-01-22'
    app.selectbox(key='qh_pm_clock_window').set_value('prior-2023').run()
    assert any('2023-01-15' in m.value and '<svg' in m.value for m in app.markdown)
    app.selectbox(key='qh_pm_clock_cell_date').set_value('2022-01-22').run()
    assert app.session_state['fixture_doc']==doc and not app.exception


def test_new_question_clears_history_views_and_downloads(monkeypatch,actual):
    from clicomap.dashboard import question_history as ui
    from clicomap.data_access.question_history import load_policy_cases
    monkeypatch.setattr(ui,'_load',lambda *a,**k:deepcopy(actual[0]))
    monkeypatch.setattr(ui,'_cases',lambda *a:load_policy_cases('11680'))
    app=AppTest.from_string("""import streamlit as st
from clicomap.dashboard.question_history import render
q=st.text_input('검수 질문',value='강남구 과거 원문 검수')
st.session_state['history_result']=render(q,{'fields':{'region':'11680'}},[{'code':'11680','name':'서울 강남구'}],review=True,
 requested_targets=['observations','public_cost','health'])
""",default_timeout=50).run()
    app.selectbox(key='qh_case_choice').set_value('airkorea_1026').run();app.button(key='qh_use_case').click().run()
    app.button(key='qh_calculate').click().run();assert not app.exception
    d=app.session_state['history_result'];assert d['pm_clock_context']['version']==2
    assert [r['status'] for r in d['answer_scope']['items']]==['available','missing','missing']
    assert len(app.get('download_button'))==3
    app.selectbox(key='qh_pm_clock_cell_date').set_value('2023-01-22').run()
    assert app.session_state['history_result']==d
    app.text_input[0].set_value('새 질문, 기간 없음').run()
    assert not app.exception and app.session_state['history_result'] is None and not app.get('download_button')
    assert not any(s.key in ('qh_pm_clock_cell_date','qh_pm_clock_window') for s in app.selectbox)


def test_fallback_notice_is_outside_folded_panels(actual):
    from clicomap.data_access.pm_clock_history import FALLBACK_NOTE
    doc=deepcopy(actual[2]);doc['source_snapshot']['pm_history_status']=FALLBACK_NOTE
    app=AppTest.from_string("""import streamlit as st
from clicomap.dashboard.pm_clock import render
render(st.session_state['fixture_doc'])
""",default_timeout=50)
    app.session_state['fixture_doc']=doc;app.run()
    assert not app.exception and any(n.value==FALLBACK_NOTE for n in app.info)
    assert all(not any(n.value==FALLBACK_NOTE for n in e.info) for e in app.expander)
