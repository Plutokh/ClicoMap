"""Opt-in evidence, fiscal cost precedence, save/replay, stale and mode journeys."""
from copy import deepcopy
from dataclasses import asdict
import pandas as pd

from planning_support import doc, data
from clicomap.planning.compound_comparison import defaults
from clicomap.planning.documents import make_document, dumps, parse_document
from clicomap.planning.economics import compare_costs
from clicomap.scenarios.regional import PolicyScenario


def test_compound_ui_cost_edit_snapshot_modes_and_opt_out(app, monkeypatch):
    geo, capss, edges, weather = data.load_inputs()
    road = capss.loc[capss.sector.eq('도로이동오염원')]
    base = capss.loc[~capss.sector.isin(['에너지산업 연소', '생산공정'])]
    complete = pd.concat([base, road.assign(sector='에너지산업 연소'), road.assign(sector='생산공정')], ignore_index=True)
    monkeypatch.setattr(data, 'load_inputs', lambda: (geo, complete, edges, weather))
    from clicomap.dashboard.planning_calculation import clear_calculation_cache
    clear_calculation_cache()
    app.radio(key='pw_mode').set_value('short_term').run()
    d = deepcopy(doc(app, 'short_term')['draft'])
    d['b_enabled'] = True
    for plan in ('A', 'B'):
        d['plans'][plan] = [asdict(PolicyScenario('vehicle_restriction', (d['region'],), d['start'], d['end'],
            40. if plan == 'A' else 50., effect_mode='temporary', target_group='UI 합성 차량군',
            compliance_fraction=.8, pollutants=('NOx',))),
            asdict(PolicyScenario('industrial_control', (d['region'],), d['start'], d['end'], 20.,
                effect_mode='temporary', efficiency=.7, pollutants=('NOx',)))]
    app.session_state['planning_documents']['short_term'] = make_document(d)
    app.session_state['planning_pending_import'] = 'short_term'
    app.run()
    app.radio(key='pw_analysis_type').set_value('compound').run()
    assert not app.exception
    assert any('복합 공공 집행비' in item.value for item in app.markdown)
    assert any('이 후보 탐색은 차량 단독' in item.value for item in app.info)
    # Missing costs still allow mass/sensitivity, while monetary ranking is held.
    app.button(key='pw_calculate').click().run()
    calc = doc(app, 'short_term')['calculation']
    assert calc['compound_analysis']['cases'][1]['preferred_cost_effectiveness'] == 'incomplete'
    for plan in ('A', 'B'):
        for key in ('vehicle', 'industry', 'shared'):
            app.text_input(key=f'pw_compound_{plan}_{key}_source').set_value('UI 합성 비용 근거').run()
            app.number_input(key=f'pw_compound_{plan}_{key}_fixed').set_value(1.).run()
            app.number_input(key=f'pw_compound_{plan}_{key}_daily').set_value(2.).run()
    app.button(key='pw_calculate').click().run()
    assert not app.exception
    calc = deepcopy(doc(app, 'short_term')['calculation'])
    assert compare_costs(calc['input'], calc)[0]['total_cost'] == 45.
    assert any(item.label=='NOx 1t당 집행비' for item in app.metric)
    assert not any(item.label=='건강효과 · 회피건수' for item in app.metric)
    app.radio(key='pw_outcome_view').set_value('물리 단위 중심').run()
    assert not any(item.label=='NOx 1t당 집행비' for item in app.metric)
    app.radio(key='pw_outcome_view').set_value('금액과 물리 단위').run()
    restored, _ = parse_document(dumps(doc(app, 'short_term')), geo.sgg_code.tolist(), [])
    assert dumps(restored['calculation']) == dumps(calc)
    app.number_input(key='pw_compound_A_vehicle_daily').set_value(3.).run()
    assert doc(app, 'short_term')['calculation'] == calc
    assert any('이전 계산' in item.value for item in app.warning)
    saved = deepcopy(doc(app, 'short_term')['draft']['compound_comparison'])
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='pw_mode').set_value('short_term').run()
    assert not app.exception
    assert doc(app, 'short_term')['draft']['compound_comparison'] == saved
    assert app.number_input(key='pw_compound_A_vehicle_daily').value == 3.
    app.radio(key='pw_analysis_type').set_value('standard').run()
    assert 'compound_comparison' not in doc(app, 'short_term')['draft']
    app.button(key='pw_calculate').click().run()
    assert not app.exception
    assert 'compound_analysis' not in doc(app, 'short_term')['calculation']
