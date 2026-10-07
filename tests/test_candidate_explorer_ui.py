"""Fresh plan exploration, replacement, recalculation and stale transfer gating."""
from copy import deepcopy
import pytest
from planning_support import doc


def test_fresh_short_term_search_transfer_and_stale_edit(app):
    app.radio(key='pw_mode').set_value('short_term').run()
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
    assert not app.exception
    assert app.multiselect(key='cx_rates').value == [37.5, 62.5]
