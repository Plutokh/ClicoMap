"""Fresh plan exploration, replacement, recalculation and stale transfer gating."""
from copy import deepcopy
import pytest
from planning_support import doc


def test_fresh_short_term_search_transfer_and_stale_edit(app):
    app.radio(key='pw_mode').set_value('short_term').run()
    app.session_state['planning_purpose_short_term']='예산 내 정책 찾기';app.run()
    app.number_input(key='cx_budget').set_value(100.).run()
    app.number_input(key='cx_target').set_value(.1).run()
    app.number_input(key='cx_days').set_value(3).run()
    for key, amount in [('setup', 2.), ('per_day', 1.), ('per_compliance_day', 2.)]:
        app.number_input(key='cx_cost_' + key).set_value(amount).run()
    app.text_area(key='cx_source').set_value('검수용 공공 지출과 감축 목표 가정').run()
    app.button(key='cx_search').click().run()
    assert not app.exception
    result = deepcopy(app.session_state['cx_result'])
    assert result['feasible_count'] > 0 and not app.button(key='cx_apply').disabled
    app.button(key='cx_apply').click().run()
    assert not app.exception
    draft = doc(app, 'short_term')['draft']
    assert draft['b_enabled'] and len(draft['plans']['A']) == len(draft['plans']['B']) == 1
    assert draft['decision_review']['budget_million_krw'] == 100.
    assert 'candidate_explorer' in draft
    app.button(key='pw_calculate').click().run()
    assert not app.exception
    calc = doc(app, 'short_term')['calculation']
    chosen = {r['candidate_id']: r for r in result['candidates']}
    assert calc['records'][0]['reduction_tonnes'] == pytest.approx(chosen[result['cheapest_id']]['reduction_tonnes'])
    app.session_state['planning_purpose_short_term']='예산 내 정책 찾기';app.run()
    app.number_input(key='cx_budget').set_value(1.).run()
    assert app.button(key='cx_apply').disabled
    assert doc(app, 'short_term')['calculation'] == calc
    app.button(key='cx_search').click().run()
    assert not app.exception
    assert app.session_state['cx_result']['feasible_count'] == 0
    assert any('충족한 후보가 없습니다' in item.value for item in app.info)


def test_same_scope_import_and_mode_restore_exact_grid(app):
    from clicomap.planning.candidate_explorer import defaults
    from clicomap.planning.documents import make_document
    app.radio(key='pw_mode').set_value('short_term').run()
    app.session_state['planning_purpose_short_term']='예산 내 정책 찾기';app.run()
    app.text_area(key='cx_source').set_value('원래 탐색 가정').run()
    app.button(key='cx_search').click().run()
    assert not app.exception and app.session_state['cx_result']['feasible_count'] > 0
    draft = deepcopy(doc(app, 'short_term')['draft'])
    config = defaults(draft)
    config.update(source='가져온 탐색의 다른 가정', budget_million_krw=13., compliance_grid=[.375, .625])
    draft['candidate_explorer'] = config
    app.session_state['planning_documents']['short_term'] = make_document(draft)
    app.session_state['planning_pending_import'] = 'short_term'
    app.run()
    assert not app.exception
    assert app.number_input(key='cx_budget').value == 13.
    assert app.multiselect(key='cx_rates').value == [37.5, 62.5]
    assert app.button(key='cx_apply').disabled
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='pw_mode').set_value('short_term').run()
    app.session_state['planning_purpose_short_term']='예산 내 정책 찾기';app.run()
    assert not app.exception
    assert app.multiselect(key='cx_rates').value == [37.5, 62.5]


def test_condition_relaxation_is_explicit_and_requires_fresh_search(app):
    app.radio(key='pw_mode').set_value('short_term').run()
    app.session_state['planning_purpose_short_term']='예산 내 정책 찾기';app.run()
    app.number_input(key='cx_budget').set_value(1.).run()
    app.number_input(key='cx_target').set_value(100.).run()
    app.number_input(key='cx_days').set_value(1).run()
    for key, value in [('setup', 2.), ('per_day', 1.), ('per_compliance_day', 2.)]:
        app.number_input(key='cx_cost_' + key).set_value(value).run()
    app.text_area(key='cx_source').set_value('합성 비용과 목표 가정').run()
    app.button(key='cx_search').click().run()
    assert not app.exception
    original = deepcopy(app.session_state['cx_result'])
    assert original['feasible_count'] == 0
    proposal = original['decision']['relaxations']['joint'][0]['conditions']
    assert app.number_input(key='cx_budget').value == 1.
    app.button(key='cx_relax_apply').click().run()
    assert not app.exception
    assert app.number_input(key='cx_budget').value == proposal['budget_million_krw']
    assert app.session_state['cx_result'] == original
    assert app.button(key='cx_relax_apply').disabled
    app.button(key='cx_search').click().run()
    assert not app.exception and app.session_state['cx_result']['feasible_count'] > 0


def test_common_case_inputs_restore_and_invalidate_previous_result(app):
    app.radio(key='pw_mode').set_value('short_term').run()
    app.session_state['planning_purpose_short_term']='예산 내 정책 찾기';app.run()
    app.text_area(key='cx_source').set_value('합성 탐색 가정').run()
    app.checkbox(key='cx_cases_enabled').check().run()
    app.number_input(key='cx_case_low_compliance').set_value(.5).run()
    app.number_input(key='cx_case_high_cost').set_value(.8).run()
    app.text_area(key='cx_case_source').set_value('독립 실측이 없는 가정 범위').run()
    app.button(key='cx_search').click().run()
    assert not app.exception
    result = deepcopy(app.session_state['cx_result'])
    assert result['decision']['cases'] and result['feasible_count'] > 0
    app.button(key='cx_apply').click().run()
    assert not app.exception
    spec = doc(app, 'short_term')['draft']['candidate_explorer']['decision_cases']
    assert spec['cases'][0]['compliance'] == .5
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='pw_mode').set_value('short_term').run()
    app.session_state['planning_purpose_short_term']='예산 내 정책 찾기';app.run()
    assert app.checkbox(key='cx_cases_enabled').value
    assert app.number_input(key='cx_case_low_compliance').value == .5
    assert app.number_input(key='cx_case_high_cost').value == .8
    app.checkbox(key='cx_cases_enabled').uncheck().run()
    assert not app.exception and app.button(key='cx_apply').disabled
    assert 'decision_cases' not in app.session_state['cx_config']
