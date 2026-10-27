from copy import deepcopy
from streamlit.testing.v1 import AppTest
from ghcnh_reference_support import real_case


def test_views_are_presentation_only_and_new_snapshot_resets_them():
    from clicomap.planning.question_history import assess
    data,request,doc=real_case()
    app=AppTest.from_string("""import streamlit as st
from clicomap.dashboard.ghcnh_reference import render
render(st.session_state['fixture_doc'])
""",default_timeout=60)
    app.session_state['fixture_doc']=deepcopy(doc);app.run()
    assert not app.exception and not app.expander[0].proto.expanded
    assert app.selectbox(key='qh_ghcnh_method').value=='three_hour'
    app.selectbox(key='qh_ghcnh_window').set_value('prior-2019').run()
    app.selectbox(key='qh_ghcnh_method').set_value('hourly').run()
    app.selectbox(key='qh_ghcnh_source_date').set_value('2020-01-02').run()
    assert not app.exception and app.session_state['fixture_doc']==doc
    assert any('2019-12-31' in m.value and m.value.count('<svg ')==2 for m in app.markdown)
    app.session_state['fixture_doc']=assess(data,dict(request,question='다른 질문의 명시적인 새 기록'));app.run()
    assert not app.exception and app.selectbox(key='qh_ghcnh_window').value=='requested'
    assert app.selectbox(key='qh_ghcnh_method').value=='three_hour'
    assert app.selectbox(key='qh_ghcnh_source_date').value=='2022-12-31'


def test_actual_case_and_explicit_source_selection_invalidate_downloads(monkeypatch):
    from clicomap.dashboard import question_history as ui
    data,request,_=real_case();without=deepcopy(data);without.pop('ghcnh_reference_data')
    for key in list(without['source']):
        if key.startswith('ghcnh_reference'):without['source'].pop(key)
    seen=[]
    def load(*args,**kwargs):
        seen.append(kwargs)
        return deepcopy(data if kwargs.get('ghcnh_reference') else without)
    monkeypatch.setattr(ui,'_load',load);monkeypatch.setattr(ui,'revisions',lambda *args:())
    app=AppTest.from_string("""import streamlit as st
from clicomap.dashboard.question_history import render
st.session_state['record_under_test']=render('대전의 실제 공고 관측을 검토해줘',
 {'fields':{'region':'30140','days':15}},[{'code':'30140','name':'대전 중구'}],review=True,
 requested_targets=['observations','health','public_cost'])
""",default_timeout=60).run()
    assert app.checkbox(key='qh_ghcnh_reference').disabled
    app.selectbox(key='qh_case_choice').select(request['event_id']).run()
    app.button(key='qh_use_case').click().run()
    assert not app.checkbox(key='qh_ghcnh_reference').disabled
    app.button(key='qh_calculate').click().run()
    assert not app.exception and 'ghcnh_reference_context' not in app.session_state['record_under_test']
    assert {'qh_html','qh_csv','qh_json'}<={b.key for b in app.get('download_button')}
    app.checkbox(key='qh_ghcnh_reference').check().run()
    assert not app.get('download_button') and app.session_state['record_under_test'] is None
    app.button(key='qh_calculate').click().run()
    assert not app.exception and seen[-1].get('ghcnh_reference') is True
    doc=deepcopy(app.session_state['record_under_test'])
    assert doc['ghcnh_reference_context']['station']=='KSI0000RKTF'
    app.selectbox(key='qh_ghcnh_method').select('hourly').run()
    assert not app.exception and app.session_state['record_under_test']==doc
    app.checkbox(key='qh_ghcnh_reference').uncheck().run()
    assert not app.exception and not app.get('download_button')
    app.checkbox(key='qh_ghcnh_reference').check().run()
    app.button(key='qh_calculate').click().run()
    app.number_input(key='qh_days').set_value(14).run()
    assert app.checkbox(key='qh_ghcnh_reference').disabled and not app.get('download_button')


def test_missing_ghcnh_is_a_scoped_message_without_source_widgets():
    app=AppTest.from_string("""from clicomap.dashboard.ghcnh_reference import render
render({'source_snapshot':{'ghcnh_reference_status':'후속 자료 미확보: 다른 도시 대체 없음'}})
""").run()
    assert not app.exception and app.info[0].value=='후속 자료 미확보: 다른 도시 대체 없음'
    assert not app.selectbox
