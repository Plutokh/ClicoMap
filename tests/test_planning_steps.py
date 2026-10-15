"""Stage changes preserve unfinished alternatives and frozen calculation results."""
from copy import deepcopy

import pytest

from planning_support import doc
from clicomap.dashboard.planning_navigation import STEPS


@pytest.mark.parametrize('mode', ['long_term', 'short_term'])
def test_step_navigation_preserves_independent_inputs_and_results(app, mode):
    app.radio(key='pw_mode').set_value(mode).run()
    app.radio(key=mode + '_rp_input_mode').set_value('policy_action_v1').run()
    stage = 'planning_step_' + mode
    app.button(key='pw_context_next').click().run()
    assert app.session_state[stage] == STEPS[1]

    app.number_input(key=mode + '_rp_action_amount').set_value(20.).run()
    app.button(key='pw_select_B').click().run()
    app.number_input(key=mode + '_rp_action_amount').set_value(40.).run()
    app.button(key='pw_policy_next').click().run()
    assert app.session_state[stage] == STEPS[2]
    assert app.button(key='pw_calculate').disabled
    assert not doc(app, mode)['draft']['plans']['B']

    app.button(key='pw_return_to_editor').click().run()
    assert app.session_state[stage] == STEPS[1]
    assert app.number_input(key=mode + '_rp_action_amount').value == 40.
    app.button(key=mode + '_rp_submit').click().run()
    app.button(key='pw_select_A').click().run()
    assert app.number_input(key=mode + '_rp_action_amount').value == 20.
    app.button(key=mode + '_rp_submit').click().run()
    app.button(key='pw_policy_next').click().run()
    app.button(key='pw_calculate').click().run()
    before = deepcopy(doc(app, mode))
    assert before['calculation'] is not None
    assert before['draft']['plans']['A'][0]['reduction_pct'] == 20.
    assert before['draft']['plans']['B'][0]['reduction_pct'] == 40.

    app.session_state[stage] = STEPS[0]
    app.run()
    app.button(key='pw_context_next').click().run()
    assert doc(app, mode) == before
    other = 'short_term' if mode == 'long_term' else 'long_term'
    app.radio(key='pw_mode').set_value(other).run()
    app.radio(key='pw_mode').set_value(mode).run()
    assert not app.exception
    assert app.session_state[stage] == STEPS[1]
    assert doc(app, mode) == before


@pytest.mark.parametrize('mode', ['long_term', 'short_term'])
def test_results_stage_is_available_after_budget_search(app, mode):
    app.radio(key='pw_mode').set_value(mode).run()
    app.button(key='pw_context_next').click().run()
    app.session_state['planning_purpose_' + mode] = '예산 내 정책 찾기'
    app.run()
    assert not app.exception
    app.session_state['planning_step_' + mode] = STEPS[2]
    app.run()
    assert not app.exception
    assert app.button(key='pw_calculate')
    assert app.session_state['planning_purpose_' + mode] == '예산 내 정책 찾기'


def test_zero_action_keeps_named_save_and_explains_why_disabled(app):
    app.radio(key='pw_mode').set_value('short_term').run()
    app.radio(key='short_term_rp_input_mode').set_value('policy_action_v1').run()
    app.button(key='pw_select_B').click().run()
    assert app.button(key='short_term_rp_submit').label == 'B안에 저장'
    assert app.button(key='short_term_rp_submit').disabled
    assert any('B안에 저장하려면' in item.value for item in app.caption)
    app.number_input(key='short_term_rp_action_amount').set_value(40.).run()
    assert not app.button(key='short_term_rp_submit').disabled
