from datetime import date
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest
from assistant_support import inputs
from clicomap.dashboard import planning_data as data


@pytest.fixture
def assistant(monkeypatch):
    material = inputs()
    geo = pd.DataFrame(dict(sgg_code=list(material.codes), sido_name=['서울특별시']*2,
                            sgg_short_name=['종로구', '강남구']))
    monkeypatch.setattr(data, 'load_inputs', lambda: (geo, material.capss, material.edges, None))
    monkeypatch.setattr(data, 'data_versions', lambda *args: material.versions)
    monkeypatch.setattr(data, 'input_revision', lambda: ())
    monkeypatch.setattr(data, 'load_target_context', lambda: {})
    from clicomap.data_access import population
    monkeypatch.setattr(population, 'population_context', lambda code: dict(total=100000,
        reference_date='2024-12-31', source='합성 인구', source_url='https://example.test', source_hash='test') if code else None)
    from clicomap.assistant import provider
    monkeypatch.setattr(provider, 'configured', lambda: False)
    return AppTest.from_string('from clicomap.dashboard.policy_assistant import render\nrender()', default_timeout=30).run()


def button(app, label):
    return next(b for b in app.button if b.label == label)


def fill(app):
    app.date_input(key='as_start').set_value(date(2026, 11, 2))
    app.text_input(key='as_target_group').set_value('전체 차량')
    for key, value in [('target_share', 100.), ('restriction', 50.), ('compliance', 80.)]:
        app.number_input(key='as_' + key).set_value(value)
    app.text_area(key='as_source_note').set_value('합성 검증 입력 · 차량별 동등 배출 가정')
    app.checkbox(key='as_confirmed').check()
    return app


def test_complete_question_conditions_results_download_followup_and_missing(assistant):
    app = assistant
    app.button(key='assistant_example').click().run()
    assert not app.exception
    assert app.selectbox(key='as_region').value == '11680'
    assert app.number_input(key='as_days').value == 2
    assert app.date_input(key='as_start').value is None
    button(app, '이 조건으로 계산하기').click().run()
    assert app.error
    fill(app)
    button(app, '이 조건으로 계산하기').click().run()
    assert not app.exception and not app.error
    record = app.session_state['assistant_record']
    assert next(m for m in record['result']['metrics'] if m['key'] == 'emission_reduction')['value'] == pytest.approx(.8)
    assert next(m for m in record['result']['metrics'] if m['key'] == 'public_cost')['status'] == 'missing'
    assert {b.key for b in app.get('download_button')} >= {'assistant_html', 'assistant_csv', 'assistant_json'}
    app.text_area(key='assistant_question_text').set_value('나흘이면? 준수율을 70%로 바꾸면?')
    button(app, '질문 해석하기').click().run()
    assert not app.exception
    assert app.number_input(key='as_days').value == 4
    assert app.number_input(key='as_compliance').value == 70.
    assert not app.session_state['assistant_record']
    button(app, '이 조건으로 계산하기').click().run()
    assert not app.exception
    assert app.session_state['assistant_record']['result']['request']['days'] == 4


def test_explicit_health_cost_and_stale_download(assistant):
    app = assistant.button(key='assistant_example').click().run()
    fill(app)
    app.number_input(key='as_cost_fixed').set_value(1.)
    app.number_input(key='as_cost_daily').set_value(.2)
    app.text_input(key='as_cost_source').set_value('합성 추가 공공 지출 가정')
    app.checkbox(key='as_health').check()
    button(app, '이 조건으로 계산하기').click().run()
    assert not app.exception and not app.error
    metrics = {m['key']: m for m in app.session_state['assistant_record']['result']['metrics']}
    assert metrics['public_cost']['value'] == pytest.approx(1.4)
    assert metrics['avoided_cases']['value'] > 0
    assert metrics['avoided_cases']['status'] == 'conditional'
    app.number_input(key='as_compliance').set_value(60.).run()
    assert any('변경' in w.value for w in app.warning)
    assert 'assistant_html' not in {b.key for b in app.get('download_button')}


def test_requested_outputs_do_not_enable_health_and_changing_them_requires_new_report(assistant):
    app=assistant.button(key='assistant_example').click().run()
    targets=next(widget for widget in app.multiselect if widget.label=='답변에서 확인할 항목')
    assert targets.value==['public_cost','health'] and app.checkbox(key='as_health').value is False
    fill(app);button(app,'이 조건으로 계산하기').click().run()
    original=app.session_state['assistant_record']
    assert original['answer_scope']['requested_targets']==['public_cost','health']
    assert all(row['status']=='missing' for row in original['answer_scope']['items'])
    assert not any(expander.label=='계산 전 요청 항목·입력 확인' for expander in app.expander)
    targets=next(widget for widget in app.multiselect if widget.label=='답변에서 확인할 항목')
    targets.set_value(['public_cost','health','investment']).run()
    assert not app.exception and 'assistant_html' not in {widget.key for widget in app.get('download_button')}
    assert any(expander.label=='계산 전 요청 항목·입력 확인' for expander in app.expander)
    assert app.checkbox(key='as_health').value is False
    button(app,'이 조건으로 계산하기').click().run()
    current=app.session_state['assistant_record']
    assert current['result']['metrics']==original['result']['metrics']
    assert current['answer_scope']['items'][-1]['target']=='investment' and current['answer_scope']['items'][-1]['status']=='missing'
    purpose=next(widget for widget in app.radio if widget.label=='이번 질문의 목적')
    purpose.set_value('historical_review').run()
    assert 'assistant_html' not in {widget.key for widget in app.get('download_button')}
    next(widget for widget in app.radio if widget.label=='이번 질문의 목적').set_value('scenario').run()
    assert next(widget for widget in app.multiselect if widget.label=='답변에서 확인할 항목').value==['public_cost','health','investment']
    assert not app.exception


def test_answer_producer_change_invalidates_download_even_if_data_are_the_same(assistant,monkeypatch):
    from clicomap.data_access import question_history as access
    app=assistant.button(key='assistant_example').click().run();fill(app)
    button(app,'이 조건으로 계산하기').click().run()
    assert app.session_state['assistant_record']['answer_scope_source']['contract_version']==1
    assert 'assistant_html' in {widget.key for widget in app.get('download_button')}
    monkeypatch.setattr(access,'answer_scope_source',lambda:dict(contract_version=1,code_sha256={'synthetic-changed':'f'*64}))
    app.run()
    assert not app.exception and 'assistant_html' not in {widget.key for widget in app.get('download_button')}


def test_new_historical_question_clears_previous_vehicle_and_cost_assumptions(assistant):
    app=assistant.button(key='assistant_example').click().run();fill(app)
    app.number_input(key='as_cost_fixed').set_value(2.)
    app.number_input(key='as_cost_daily').set_value(1.)
    app.text_input(key='as_cost_source').set_value('앞선 지역·차량용 합성 비용')
    app.checkbox(key='as_health').check();button(app,'이 조건으로 계산하기').click().run()
    assert app.session_state['assistant_record'] is not None
    app.text_area(key='assistant_question_text').set_value('서울 강남구 2025년1월22일 비상저감조치의 실제 공고와 전후 관측 알려줘')
    button(app,'질문 해석하기').click().run()
    assert not app.exception and app.session_state['assistant_record'] is None
    intake=app.session_state['assistant_intake']
    assert intake['context']['resolved_mode']=='new' and 'days' not in intake['fields']
    assert not {'compliance','restriction','target_share'}&intake['fields'].keys()
    assert app.number_input(key='qh_days').value==30 and app.date_input(key='qh_start').value==date(2025,1,22)
    assert 'as_cost_fixed' not in app.session_state and 'as_health' not in app.session_state
    assert 'assistant_html' not in {widget.key for widget in app.get('download_button')}


def test_historical_followup_uses_current_comparison_inputs_and_keeps_review_purpose(assistant):
    app=assistant.button(key='assistant_example').click().run()
    app.text_area(key='assistant_question_text').set_value('서울 강남구 2025년1월22일 실제 비상저감조치의 전후 관측 알려줘')
    button(app,'질문 해석하기').click().run()
    app.date_input(key='qh_start').set_value(date(2025,1,15));app.number_input(key='qh_days').set_value(90).run()
    app.text_area(key='assistant_question_text').set_value('나흘이면?')
    button(app,'질문 해석하기').click().run()
    assert not app.exception and next(widget for widget in app.radio if widget.label=='이번 질문의 목적').value=='historical_review'
    assert app.number_input(key='qh_days').value==4 and app.date_input(key='qh_start').value==date(2025,1,15)
    assert app.session_state['assistant_intake']['context']['inherited_fields']['start']=='2025-01-15'
    assert not any(widget.label=='이 조건으로 계산하기' for widget in app.button)


def test_explicit_new_slot_question_does_not_reuse_previous_start_or_region(assistant):
    app=assistant.button(key='assistant_example').click().run();fill(app)
    button(app,'이 조건으로 계산하기').click().run()
    app.selectbox(key='assistant_context_mode').select('new')
    app.text_area(key='assistant_question_text').set_value('나흘이면?')
    button(app,'질문 해석하기').click().run()
    assert not app.exception and app.session_state['assistant_intake']['fields']=={'days':4}
    assert app.session_state['assistant_intake']['context']['requested_mode']=='new'
    assert app.session_state['assistant_record'] is None and 'assistant_html' not in {widget.key for widget in app.get('download_button')}


def test_long_historical_period_is_not_forced_into_the_short_road_widget(assistant):
    app=assistant
    app.text_area(key='assistant_question_text').set_value('서울 강남구 2025년1월1일 차량규제의 실제 공고 전후 관측90일 알려줘')
    button(app,'질문 해석하기').click().run()
    assert not app.exception and app.number_input(key='qh_days').value==90
    next(widget for widget in app.radio if widget.label=='이번 질문의 목적').set_value('scenario').run()
    assert not app.exception and app.number_input(key='as_days').value is None
    assert app.number_input(key='qh_days').value==90


def test_new_policy_proposal_never_executes_previous_vehicle(assistant):
    app = assistant.button(key='assistant_example').click().run()
    app.text_area(key='assistant_question_text').set_value('강남구 혼잡통행료를 부과하고 대중교통을 증편하면?')
    button(app, '질문 해석하기').click().run()
    assert not app.exception
    assert not any(b.label == '이 조건으로 계산하기' for b in app.button)
    app.text_area(key='proposal_mechanism').set_value('통행료와 증편의 수단 전환을 검토')
    button(app, '정책 제안 정리하기').click().run()
    assert not app.exception
    assert app.session_state['assistant_proposal']['calculable'] is False
    assert 'assistant_proposal_download' in {b.key for b in app.get('download_button')}


def test_cohort_question_flow_proxy_calculation_download_and_stale(assistant):
    app=assistant.button(key='assistant_example').click().run()
    app.radio(key='assistant_emissions_method').set_value('차량군 주행·배출계수').run()
    assert not app.exception
    app.radio(key='vc_activity_mode').set_value('공식 시도 평균 대용값').run()
    app.date_input(key='vc_start').set_value(date(2026,11,2))
    app.number_input(key='vc_count').set_value(100)
    app.text_input(key='vc_model').set_value('2010-01')
    for key,value in [('policy_km',18.6),('temperature',15.),('ref_speed1',15.),('ref_speed2',40.),
                      ('ref_share',40.),('pol_speed1',20.),('pol_speed2',45.),('pol_share',40.)]:
        app.number_input(key='vc_'+key).set_value(value)
    app.text_input(key='vc_device_note').set_value('합성 시나리오: 추가 저감장치 없음')
    app.text_area(key='vc_note').set_value('합성 대수·연식·속도·정책 주행. 주행 기준만 공식 시도평균 대용')
    app.checkbox(key='vc_confirmed').check()
    button(app,'차량군 주행·배출계수로 계산').click().run()
    assert not app.exception and not app.error
    record=app.session_state['vc_record']
    assert record['result']['totals']['NOx']['reduction_kg']>0
    assert record['context']['proxy']['status']=='survey_proxy'
    assert record['result']['health_benefit'] is None
    assert {'vc_html','vc_csv','vc_json'} <= {b.key for b in app.get('download_button')}
    app.number_input(key='vc_count').set_value(101).run()
    assert any('변경' in w.value for w in app.warning)
    assert 'vc_html' not in {b.key for b in app.get('download_button')}


def test_actual_announcement_question_routes_to_review_without_assumed_vehicle_result(assistant):
    app=assistant
    question='서울 강남구에서 2025년1월22일 비상저감조치 차량규제의 실제 공고와 전후 관측을 알려줘'
    app.text_area(key='assistant_question_text').set_value(question);button(app,'질문 해석하기').click().run()
    assert not app.exception
    purpose=next(r for r in app.radio if r.label=='이번 질문의 목적')
    assert purpose.value=='historical_review'
    assert app.date_input(key='qh_start').value==date(2025,1,22)
    assert 'days' not in app.session_state['assistant_intake']['fields']
    assert not any(b.label in ('이 조건으로 계산하기','정책 제안 정리하기') for b in app.button)
    purpose.set_value('scenario').run()
    assert not app.exception and app.date_input(key='as_start').value==date(2025,1,22)
    assert app.date_input(key='as_start').proto.set_value
    assert app.number_input(key='as_days').value is None
    assert any(b.label=='이 조건으로 계산하기' for b in app.button)


def test_purpose_switch_hides_calculation_and_preserves_user_inputs(assistant):
    app=assistant.button(key='assistant_example').click().run();fill(app)
    app.number_input(key='as_cost_fixed').set_value(1.)
    app.number_input(key='as_cost_daily').set_value(.2)
    app.text_input(key='as_cost_source').set_value('합성 직접 비용 가정')
    button(app,'이 조건으로 계산하기').click().run();assert app.session_state['assistant_record']
    next(r for r in app.radio if r.label=='이번 질문의 목적').set_value('historical_review').run()
    assert not app.exception and app.session_state['assistant_record'] is None
    assert not any(b.label=='이 조건으로 계산하기' for b in app.button)
    assert 'assistant_json' not in {b.key for b in app.get('download_button')}
    next(r for r in app.radio if r.label=='이번 질문의 목적').set_value('scenario').run()
    assert not app.exception and app.number_input(key='as_cost_fixed').value==1.
    assert app.number_input(key='as_cost_fixed').proto.set_value
    assert app.text_input(key='as_cost_source').value=='합성 직접 비용 가정'
    assert app.number_input(key='as_compliance').value==80.
