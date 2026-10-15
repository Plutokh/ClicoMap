"""Direct B creation and independent draft buffers, with explicit computation."""
from copy import deepcopy
from planning_support import doc


def test_b_from_empty_and_independent_unsubmitted_inputs(app):
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='long_term_rp_input_mode').set_value('policy_action_v1').run()
    app.number_input(key='long_term_rp_action_amount').set_value(25.).run()
    app.button(key='pw_select_B').click().run()
    assert not app.exception
    assert app.number_input(key='long_term_rp_action_amount').value==0.
    app.number_input(key='long_term_rp_action_amount').set_value(50.).run()
    app.button(key='long_term_rp_submit').click().run()
    assert len(doc(app,'long_term')['draft']['plans']['B'])==1
    assert not doc(app,'long_term')['draft']['plans']['A']
    app.button(key='pw_select_A').click().run()
    assert app.number_input(key='long_term_rp_action_amount').value==25.
    app.button(key='long_term_rp_submit').click().run()
    app.button(key='pw_calculate').click().run()
    assert not app.exception
    current=doc(app,'long_term')
    assert current['draft']['plans']['A'][0]['reduction_pct']==25.
    assert current['draft']['plans']['B'][0]['reduction_pct']==50.
    assert current['calculation'] is not None


def test_purpose_switch_preserves_editor_and_skips_inactive_comparison(app,monkeypatch):
    from clicomap.dashboard import planning_results
    app.radio(key='pw_mode').set_value('short_term').run()
    app.radio(key='short_term_rp_input_mode').set_value('policy_action_v1').run()
    app.number_input(key='short_term_rp_action_amount').set_value(30.).run()
    before=deepcopy(doc(app,'short_term')['draft'])
    calls=[]
    monkeypatch.setattr(planning_results,'render',lambda *a,**kw:calls.append(True))
    app.session_state['planning_purpose_short_term']='예산 내 정책 찾기';app.run()
    assert not app.exception and not calls
    assert app.button(key='cx_search') and not app.button(key='cx_search').disabled
    assert '시행 준비비 (백만원)' in [v.label for v in app.number_input]
    app.session_state['planning_purpose_short_term']='정책 비교';app.run()
    assert not app.exception and calls
    assert app.number_input(key='short_term_rp_action_amount').value==30.
    assert doc(app,'short_term')['draft']['plans']==before['plans']


def test_long_budget_can_apply_b_without_losing_unsaved_a(app):
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='long_term_rp_input_mode').set_value('policy_action_v1').run()
    app.number_input(key='long_term_rp_action_amount').set_value(30.).run()
    app.session_state['planning_purpose_long_term']='예산 내 정책 찾기';app.run()
    app.number_input(key='lt_budget').set_value(50.)
    app.number_input(key='lt_cost_ev_transition').set_value(100.)
    app.number_input(key='lt_cost_industrial_control').set_value(80.)
    app.text_input(key='lt_source').set_value('합성 검수용 선형 비용 가정')
    app.button(key='FormSubmitter:lt_search_form-예산 내 후보 찾기').click().run()
    assert not app.exception and not app.button(key='lt_apply').disabled
    app.radio(key='lt_destination').set_value('B').run()
    app.button(key='lt_apply').click().run()
    assert not app.exception
    assert doc(app,'long_term')['draft']['plans']['B']
    assert not doc(app,'long_term')['draft']['plans']['A']
    app.button(key='pw_select_A').click().run()
    assert app.number_input(key='long_term_rp_action_amount').value==30.
