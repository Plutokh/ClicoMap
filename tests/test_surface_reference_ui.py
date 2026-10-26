from copy import deepcopy
from datetime import date
from streamlit.testing.v1 import AppTest
from surface_reference_support import real_case


def test_source_views_preserve_numbers_and_new_record_resets_choices():
    from clicomap.planning.question_history import assess
    data,request,doc=real_case()
    app=AppTest.from_string("""import streamlit as st
from clicomap.dashboard.surface_reference import render
render(st.session_state['fixture_doc'])
""",default_timeout=60)
    app.session_state['fixture_doc']=deepcopy(doc);app.run()
    assert not app.exception and not app.expander[0].proto.expanded
    assert app.selectbox(key='qh_surface_reference_method').value=='three_hour'
    app.selectbox(key='qh_surface_reference_window').set_value('prior-2020').run()
    app.selectbox(key='qh_surface_reference_method').set_value('hourly').run()
    app.selectbox(key='qh_surface_reference_date').set_value('2020-02-01').run()
    assert not app.exception and app.session_state['fixture_doc']==doc
    assert any('2020-01-30' in m.value and m.value.count('<svg ')==2 for m in app.markdown)
    app.session_state['fixture_doc']=assess(data,dict(request,question='사용자가 변경한 질문'));app.run()
    assert not app.exception
    assert app.selectbox(key='qh_surface_reference_window').value=='requested'
    assert app.selectbox(key='qh_surface_reference_method').value=='three_hour'
    assert app.selectbox(key='qh_surface_reference_date').value=='2023-01-30'


def test_missing_surface_reference_is_explicit():
    app=AppTest.from_string("""from clicomap.dashboard.surface_reference import render
render({'source_snapshot':{'surface_reference_status':'검수 지점 미확보: 다른 도시 대체 없음'}})
""").run()
    assert not app.exception and app.info[0].value=='검수 지점 미확보: 다른 도시 대체 없음'
    assert not app.selectbox


def test_full_question_flow_freezes_surface_reference_and_invalidates_downloads(monkeypatch):
    from clicomap.dashboard import question_history as ui
    data,request,_=real_case()
    monkeypatch.setattr(ui,'_load',lambda *args,**kwargs:deepcopy(data))
    monkeypatch.setattr(ui,'revisions',lambda *args:())
    app=AppTest.from_string("""import streamlit as st
from clicomap.dashboard.question_history import render
st.session_state['tested_history']=render('과거 공고의 관측을 검토해줘',
 {'fields':{'region':'11680','days':15}},[{'code':'11680','name':'서울 강남구'}],review=True)
""",default_timeout=60).run()
    app.selectbox(key='qh_case_choice').select(request['event_id']).run()
    app.button(key='qh_use_case').click().run()
    app.button(key='qh_calculate').click().run()
    assert not app.exception
    doc=app.session_state['tested_history'];before=deepcopy(doc)
    assert doc['surface_reference_context']['station']=='47108099999'
    assert {'qh_html','qh_csv','qh_json'}<={b.key for b in app.get('download_button')}
    app.selectbox(key='qh_surface_reference_method').select('hourly').run()
    assert not app.exception and app.session_state['tested_history']==before
    app.number_input(key='qh_days').set_value(14).run()
    assert not app.exception and not app.get('download_button') and app.session_state['tested_history'] is None
