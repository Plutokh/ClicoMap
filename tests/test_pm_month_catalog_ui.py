from copy import deepcopy
import pytest
from streamlit.testing.v1 import AppTest
from clicomap.reporting.pm_clock import summary
from clicomap.data_access.pm_clock_catalog import FALLBACK_NOTE
from pm_month_catalog_support import actual_inputs


@pytest.fixture(scope='module')
def actual():return actual_inputs()


def test_monthly_coverage_and_source_views_do_not_change_snapshot(actual):
    doc=actual[2]
    app=AppTest.from_string("""import streamlit as st
from clicomap.dashboard.pm_clock import render
render(st.session_state['fixture_doc'])
""",default_timeout=50)
    app.session_state['fixture_doc']=deepcopy(doc);app.run();assert not app.exception
    notice=summary(doc['pm_clock_context'])
    assert any(m.value==notice for m in app.markdown)
    assert all(not any(m.value==notice for m in e.markdown) for e in app.expander)
    frame=next(f.value for f in app.dataframe if '필요한월' in f.value.columns)
    assert list(frame['필요한월'])==['2023-01','2023-02','2022-01','2022-02','2021-01','2021-02','2020-01','2020-02']
    assert list(frame['지역원문시간행'])==[48,312]*4
    app.selectbox(key='qh_pm_clock_window').set_value('prior-2020').run()
    app.selectbox(key='qh_pm_clock_cell_date').set_value('2020-02-01').run()
    assert not app.exception and app.session_state['fixture_doc']==doc
    assert any('2020-01-30' in m.value and '<svg' in m.value for m in app.markdown)


def test_catalog_fallback_notice_is_visible_outside_details(actual):
    doc=deepcopy(actual[2]);doc['source_snapshot']['pm_catalog_status']=FALLBACK_NOTE
    app=AppTest.from_string("""import streamlit as st
from clicomap.dashboard.pm_clock import render
render(st.session_state['fixture_doc'])
""",default_timeout=50)
    app.session_state['fixture_doc']=doc;app.run()
    assert not app.exception and any(n.value==FALLBACK_NOTE for n in app.info)
    assert all(not any(n.value==FALLBACK_NOTE for n in e.info) for e in app.expander)


def test_real_year_boundary_dates_remain_visible_without_markdown_strike():
    doc=actual_inputs('26110','airkorea_755','2022-12-31')[2]
    app=AppTest.from_string("""import streamlit as st
from clicomap.dashboard.pm_clock import render
render(st.session_state['fixture_doc'])
""",default_timeout=50)
    app.session_state['fixture_doc']=deepcopy(doc);app.run();assert not app.exception
    root=next(m.value for m in app.markdown if '과거 비교 창의 PM 시간대 완비일' in m.value)
    assert '2021-12-31–2022-01-14 14/15일' in root
    assert '2020-12-31–2021-01-14 12/15일' in root and '~' not in root
    assert app.session_state['fixture_doc']==doc
