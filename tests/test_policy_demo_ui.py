import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest
from clicomap.dashboard import planning_data as data


@pytest.fixture
def demo(monkeypatch):
    stock=pd.DataFrame([dict(sgg_code=code,year=2023,sector=s,nox_tpy=v) for code in ('11680','31140') for s,v in
        [('도로이동오염원',365.),('에너지산업 연소',100.),('제조업 연소',200.),('생산공정',65.)]])
    geo=pd.DataFrame([dict(sgg_code='11680',sido_name='서울특별시',sgg_short_name='강남구'),
                      dict(sgg_code='31140',sido_name='울산광역시',sgg_short_name='남구')])
    monkeypatch.setattr(data,'load_inputs',lambda:(geo,stock,None,None))
    monkeypatch.setattr(data,'data_versions',lambda *args:{'source':'synthetic'})
    return AppTest.from_string('from clicomap.dashboard.policy_demo import render\nrender()',default_timeout=30).run()


def test_short_question_assumptions_rank_export_stale_and_no_feasible(demo):
    app=demo.button(key='demo_short_example').click().run()
    assert not app.exception
    app.button(key='demo_fill_assumptions').click().run()
    app.checkbox(key='dc_confirmed').check().run()
    app.button(key='demo_calculate').click().run()
    assert not app.exception
    record=app.session_state['dc_record']
    assert record['best_ids']==['B']
    assert len(app.get('download_button'))==3
    app.number_input(key='dc_budget').set_value(1.).run()
    assert not app.get('download_button')
    app.button(key='demo_calculate').click().run()
    assert not app.session_state['dc_record']['best_ids']
    assert any('추천을 확정할 수 없습니다' in x.value for x in app.markdown)


def test_long_question_and_explicit_assumptions(demo):
    app=demo.button(key='demo_long_example').click().run()
    assert not app.exception and app.selectbox(key='dc_group').value=='long'
    app.button(key='demo_fill_assumptions').click().run()
    app.checkbox(key='dc_confirmed').check().run()
    app.button(key='demo_calculate').click().run()
    assert not app.exception and app.session_state['dc_record']['best_ids']==['B']
    assert app.session_state['dc_record']['request']['years']==3
    app.selectbox(key='dc_first_year').select(2028).run()
    assert not app.exception and app.number_input(key='dc_years').value==1
    assert not app.get('download_button')


def test_unknown_policy_requires_explicit_group(demo):
    app=demo
    app.text_area(key='demo_question_text').set_value('도시숲을 만들면 얼마나 건강해질까?')
    next(b for b in app.button if b.label=='질문에서 비교 조건 찾기').click().run()
    assert not app.exception and app.selectbox(key='dc_group').value is None
    assert not app.get('download_button') and not any(b.key=='demo_calculate' for b in app.button)


def test_new_question_resets_confirmation_sources_and_editor_identity(demo):
    app=demo.button(key='demo_short_example').click().run()
    app.button(key='demo_fill_assumptions').click().run()
    app.checkbox(key='dc_confirmed').check().run()
    app.number_input(key='dc_minimum').set_value(5.).run()
    app.number_input(key='dc_discount').set_value(9.).run()
    old=app.session_state['dc_revision']
    app.button(key='demo_long_example').click().run()
    assert not app.exception
    assert app.checkbox(key='dc_confirmed').value is False
    assert app.text_input(key='dc_source').value==''
    assert app.number_input(key='dc_minimum').value is None
    assert app.number_input(key='dc_discount').value==3.
    assert app.session_state['dc_revision']>old
    assert not app.get('download_button')
