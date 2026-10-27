from copy import deepcopy
from datetime import date
import pytest
from streamlit.testing.v1 import AppTest
from clicomap.data_access.question_history import load_history,load_policy_cases
from clicomap.planning.question_history import assess


@pytest.fixture(scope='module')
def real():
    data=load_history('11680',event_id='airkorea_1026')
    request=dict(question='합성 UI 질문 · 실제 원문 관측 검수',region='11680',region_name='서울 강남구',
        start='2025-01-15',days=15,event_id='airkorea_1026',requested_targets=['observations','public_cost','investment'])
    return data,request,assess(data,request)


def test_folded_clock_source_view_is_presentation_only_and_new_record_resets_date(real):
    data,request,doc=real
    app=AppTest.from_string("""import streamlit as st
from clicomap.dashboard.traffic_clock import render
render(st.session_state['fixture_doc'])
""",default_timeout=50)
    app.session_state['fixture_doc']=deepcopy(doc);app.run()
    assert not app.exception
    panel=next(e for e in app.expander if e.label=='공고 시간대의 완결성·과거 비교·원문 셀')
    assert panel.proto.expanded is False
    assert app.selectbox(key='qh_clock_cell_date').value=='2025-01-22'
    assert any('499,656' in p.value for p in app.markdown)
    app.selectbox(key='qh_clock_cell_date').set_value('2024-01-20').run()
    assert app.session_state['fixture_doc']==doc
    updated=assess(data,dict(request,question='다른 질문으로 같은 공고를 검토'))
    app.session_state['fixture_doc']=updated;app.run()
    assert not app.exception and app.selectbox(key='qh_clock_cell_date').value=='2025-01-22'
    assert app.session_state['fixture_doc']['content_hash']==updated['content_hash']


def test_explicit_case_drives_clock_and_condition_new_question_invalidates_exports(monkeypatch,real):
    from clicomap.dashboard import question_history as ui
    data,_,_=real
    monkeypatch.setattr(ui,'_load',lambda *a,**k:deepcopy(data))
    monkeypatch.setattr(ui,'_cases',lambda *a:load_policy_cases('11680'))
    script="""import streamlit as st
from clicomap.dashboard.question_history import render
q=st.text_input('검수 질문',value='강남구 공고 전후 과거 관측')
st.session_state['clock_test_result']=render(q,{'fields':{'region':'11680','days':2}},
 [{'code':'11680','name':'서울 강남구'},{'code':'11110','name':'서울 종로구'}],review=True,
 requested_targets=['observations','public_cost','investment'])
"""
    app=AppTest.from_string(script,default_timeout=50).run()
    assert not app.exception and app.date_input(key='qh_start').value is None
    assert not app.get('download_button')
    app.selectbox(key='qh_case_choice').set_value('airkorea_1026').run()
    assert app.date_input(key='qh_start').value is None
    app.button(key='qh_use_case').click().run()
    assert app.date_input(key='qh_start').value==date(2025,1,15) and app.number_input(key='qh_days').value==15
    app.button(key='qh_calculate').click().run()
    assert not app.exception
    doc=app.session_state['clock_test_result']
    assert doc['traffic_clock_context']['reference_announcement']['id']=='airkorea_1026'
    from clicomap.reporting.traffic_clock import summary
    notice=summary(doc['traffic_clock_context'])
    assert any(n.value==notice for n in app.markdown)
    assert all(not any(n.value==notice for n in e.markdown) for e in app.expander)
    assert [r['status'] for r in doc['answer_scope']['items']]==['available','missing','missing']
    assert {'qh_html','qh_csv','qh_json'}<={b.key for b in app.get('download_button')}
    old=doc['content_hash'];app.selectbox(key='qh_clock_cell_date').set_value('2024-01-20').run()
    assert app.session_state['clock_test_result']['content_hash']==old and app.get('download_button')
    app.date_input(key='qh_start').set_value(date(2025,1,16)).run()
    assert app.session_state['clock_test_result'] is None and not app.get('download_button')
    app.text_input[0].set_value('다른 질문 · 관측 기간 미입력').run()
    assert not app.exception and app.date_input(key='qh_start').value is None
    assert app.selectbox(key='qh_case_choice').value is None and not app.get('download_button')
    assert not any(s.key=='qh_clock_cell_date' for s in app.selectbox)


def test_unavailable_clock_notice_is_visible_without_opening_any_expander(monkeypatch,real):
    from clicomap.dashboard import question_history as ui
    material=deepcopy(real[0]);material.pop('traffic_clock_data');material.pop('traffic_data')
    material['source'].pop('traffic_clock');material['source'].pop('traffic_history')
    notice='합성 미확보 안내 · 이 지역 시간대 원장 없음. 다른 지역으로 대신 채우지 않습니다.'
    material['source']['traffic_clock_status']=notice;material['source']['traffic_history_status']='합성 전일 교통 원장 미확보'
    monkeypatch.setattr(ui,'_load',lambda *a,**k:deepcopy(material))
    monkeypatch.setattr(ui,'_cases',lambda *a:load_policy_cases('11680'))
    script="""import streamlit as st
from clicomap.dashboard.question_history import render
st.session_state['unavailable_clock_result']=render('합성 자료 미확보 지역의 공고 검토',
 {'fields':{'region':'11680','days':15}},[{'code':'11680','name':'합성 서울'}],review=True,requested_targets=['observations'])
"""
    app=AppTest.from_string(script,default_timeout=50).run()
    app.selectbox(key='qh_case_choice').set_value('airkorea_1026').run()
    app.button(key='qh_use_case').click().run();app.button(key='qh_calculate').click().run()
    assert not app.exception and app.session_state['unavailable_clock_result']['windows'][0]['valid_days']==15
    assert 'traffic_clock_context' not in app.session_state['unavailable_clock_result']
    assert any(n.value==notice for n in app.info)
    assert all(not any(n.value==notice for n in e.info) for e in app.expander)
    assert {'qh_html','qh_csv','qh_json'}<={b.key for b in app.get('download_button')}
