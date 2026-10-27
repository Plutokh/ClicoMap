"""Actual Streamlit conditions, source/mode switches and stale-download boundaries."""
from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.shore_power import is_candidate, suggested_year


@pytest.fixture
def app(monkeypatch):
    from clicomap.dashboard import planning_data
    from clicomap.assistant import provider
    def missing():
        raise OSError('합성 지역자료 없음')
    monkeypatch.setattr(planning_data, 'load_inputs', missing)
    monkeypatch.setattr(provider, 'configured', lambda: False)
    a = AppTest.from_string('from clicomap.dashboard.policy_assistant import render\nrender()', default_timeout=30).run()
    a.button(key='assistant_shore_example').click().run()
    return a


def public(app):
    app.selectbox(key='sp_use').select('published_case').run()
    app.text_area(key='sp_site_note').set_value('나라호 한 척2023년 공개집계 검토')
    app.checkbox(key='sp_confirmed').check()
    return app


def low(app):
    public(app)
    app.selectbox(key='sp_method').select('low_load_test').run()
    app.number_input(key='sp_eta').set_value(.9)
    app.number_input(key='sp_density').set_value(.8504)
    app.checkbox(key='sp_proxy').check()
    return app


def test_explicit_scope_record_source_year_and_download_invalidation(app):
    assert not app.exception
    assert app.selectbox(key='sp_use').value is None
    assert app.selectbox(key='sp_year').value == 2023
    public(app).button(key='sp_calculate').click().run()
    assert not app.exception and not app.error
    x = app.session_state['sp_record']['results']
    assert x['shore_cost_krw'] == 68406000 and x['fuel_l'] is None
    assert {'sp_html', 'sp_csv', 'sp_json'} <= {b.key for b in app.get('download_button')}
    app.selectbox(key='sp_year').select(2019).run()
    assert not app.get('download_button') and any('변경' in x.value for x in app.warning)
    app.button(key='sp_calculate').click().run()
    assert app.session_state['sp_record']['results']['shore_cost_krw'] == 48116000
    app.checkbox(key='sp_confirmed').uncheck().run()
    assert not app.get('download_button')


def test_conditional_missing_grid_and_price_then_zero_price(app):
    low(app).button(key='sp_calculate').click().run()
    assert not app.exception and not app.error
    x = app.session_state['sp_record']['results']
    assert x['fuel_l'] == pytest.approx(462204/130*80)
    assert x['fuel_cost_krw'] is None and x['net_nox_kg'] is None
    app.selectbox(key='sp_price_basis').select('user').run()
    assert not app.get('download_button')
    app.number_input(key='sp_price').set_value(0.)
    app.number_input(key='sp_price_year').set_value(2023)
    app.text_input(key='sp_price_note').set_value('2023 가격시점 설명용 무상 연료 가정')
    app.button(key='sp_calculate').click().run()
    assert not app.exception and not app.error
    assert app.session_state['sp_record']['results']['energy_cost_difference_krw'] == -68406000


def test_other_site_requires_own_energy_and_does_not_scale_annual_bill(app):
    low(app)
    app.selectbox(key='sp_use').select('other_site_proxy').run()
    assert app.number_input(key='sp_energy').value is None
    assert app.number_input(key='sp_period').value is None
    app.button(key='sp_calculate').click().run()
    assert app.error and not app.get('download_button')
    app.text_area(key='sp_site_note').set_value('인천의 다른 선박2일 수요 가정')
    app.number_input(key='sp_energy').set_value(260.)
    app.number_input(key='sp_period').set_value(48.)
    app.button(key='sp_calculate').click().run()
    assert not app.exception and not app.error
    x = app.session_state['sp_record']['results']
    assert x['fuel_l'] == 160 and x['shore_cost_krw'] is None
    app.number_input(key='sp_energy').set_value(390.).run()
    assert not app.get('download_button')


def test_route_goal_switch_keeps_visible_inputs_and_new_question_resets(app):
    low(app).button(key='sp_calculate').click().run()
    from clicomap.planning.documents import fingerprint
    question = app.session_state['assistant_question']
    goal_key = 'assistant_goal_' + fingerprint(question)
    app.radio(key=goal_key).set_value('historical_review').run()
    assert not {'sp_html', 'sp_csv', 'sp_json'} & {b.key for b in app.get('download_button')}
    assert not any(x.key == 'sp_method' for x in app.selectbox)
    app.button(key='sp_calculate').click().run()
    assert app.session_state['sp_record']['results']['onsite_nox_kg'] is None
    assert len(app.get('download_button')) == 3
    app.radio(key=goal_key).set_value('scenario').run()
    assert app.selectbox(key='sp_use').value == 'published_case'
    assert app.text_area(key='sp_site_note').value == '나라호 한 척2023년 공개집계 검토'
    assert app.selectbox(key='sp_method').value == 'low_load_test'
    assert not app.get('download_button')
    app.button(key='assistant_voc_example').click().run()
    assert not app.exception and app.session_state['sp_record'] is None
    assert not {'sp_html', 'sp_csv', 'sp_json'} & {b.key for b in app.get('download_button')}
    app.button(key='assistant_shore_example').click().run()
    assert app.selectbox(key='sp_use').value is None


def test_source_version_change_hides_downloads(app, monkeypatch):
    public(app).button(key='sp_calculate').click().run()
    from clicomap.dashboard import shore_power
    data = deepcopy(shore_power.load_shore_power())
    data['versions']['test-new-source'] = 'new'
    monkeypatch.setattr(shore_power, 'load_shore_power', lambda: deepcopy(data))
    app.run()
    assert not app.exception and not app.get('download_button')


def test_candidate_and_year_are_bounded():
    for question in ('부산항 육상전원 비용', '선박 AMP를 도입', '나라호 육상 전력', 'shore power for a ship'):
        assert is_candidate(question)
    for question in ('항만 하역장비 전환', '샴푸', 'example stamp', '도로 차량규제',
                     '선박 전기추진 전환 투자비', '선박 전기 추진선 도입'):
        assert not is_candidate(question)
    assert suggested_year('나라호2020년') == 2020
    for question in ('2020~2023년', '2025년', '이틀 간', '120230'):
        assert suggested_year(question) is None


def test_electric_propulsion_is_not_silently_replaced_with_shore_power(app):
    app.text_area(key='assistant_question_text').set_value('선박 전기추진 전환 투자비가 얼마나 들까?')
    app.selectbox(key='assistant_context_mode').select('new')
    next(b for b in app.button if b.label == '질문 해석하기').click().run()
    assert not app.exception
    assert not any(w.key == 'sp_use' for w in app.selectbox)
    assert any(w.key == 'proposal_mechanism' for w in app.text_area)
    assert not {'sp_html', 'sp_csv', 'sp_json'} & {b.key for b in app.get('download_button')}
