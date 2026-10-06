"""Scope diagnosis and incremental comparisons must preserve calculation meaning."""
from copy import deepcopy
import pytest
from clicomap.dashboard.planning_guidance import scope_notices, incremental_values, money_label
from clicomap.dashboard.planning_settings import download_signature
from clicomap.planning.drafts import new_draft
from clicomap.planning.policy_goals import make_goal
from clicomap.planning.economics import empty_economics
from clicomap.planning.documents import dumps, document_for_save
from planning_support import doc, data


def draft_with_policy():
    d = new_draft('emissions', '11110', 2023, 'long_term')
    d.update(year=2026, end_year=2028)
    d['plans']['A'] = [make_goal('ev_transition', 'persistent', ['11110'], '2024-01-01', '2024-12-31', 'NOx', 10.)]
    return d


def test_scope_uses_targets_species_and_persistent_effect():
    d = draft_with_policy()
    names = {'11110': '종로구', '41117': '영통구'}
    assert scope_notices(d, names) == []  # Completed deployment keeps its effect.
    d['region'] = '41117'
    message = scope_notices(d, names)[0]
    assert '영통구에 적용된 정책이 없습니다' in message and '종로구 대상' in message
    d['region'], d['pollutant'] = '11110', 'SOx'
    assert 'SOx가 포함되지 않습니다' in scope_notices(d, names)[0]
    d['plans']['A'][0]['pollutants'] = None
    assert scope_notices(d, names) == []


def test_temporary_schedule_and_lag_are_not_treated_as_region_mismatch():
    d = draft_with_policy()
    p = d['plans']['A'][0]
    p.update(policy_type='industrial_control', effect_mode='temporary')
    assert '평가기간' in scope_notices(d, {})[0]
    p.update(start_date='2026-01-01', end_date='2028-12-31', active_dates=['2026-01-02'])
    assert scope_notices(d, {}) == []
    p.update(implementation_lag_months=36, active_dates=None)
    assert '가동 지연' in scope_notices(d, {})[0]


def test_incremental_cost_uses_discounted_net_cost_and_central_health():
    d = draft_with_policy()
    d.update(b_enabled=True, end_year=2026)
    costs = empty_economics()
    costs.update(enabled=True, discount_pct=10.)
    costs['plans'] = {'A': dict(investment=100., operating=11., savings=0., disruption=0.),
                      'B': dict(investment=200., operating=44., savings=11., disruption=0.)}
    d['decision_support'] = dict(version=1, economics=costs)
    c = dict(input=d, records=[dict(region='11110', plan='B', reduction_tonnes=30.),
                             dict(region='11110', plan='A', reduction_tonnes=10.)],
             impact={'welfare': [dict(plan='B', case='low', health_benefit_pv_million_krw=2.),
                                  dict(plan='A', case='central', health_benefit_pv_million_krw=10.),
                                  dict(plan='B', case='central', health_benefit_pv_million_krw=40.)]})
    assert incremental_values(c) == dict(reduction=20., cost=pytest.approx(120.), health=30.)
    c['records'][1]['reduction_tonnes'] = None
    costs['plans']['B']['investment'] = None
    c['impact']['welfare'] = []
    assert incremental_values(c) == dict(reduction=None, cost=None, health=None)
    d['b_enabled'] = False
    assert incremental_values(c) is None


@pytest.mark.parametrize('value,expected', [(None, '미산출'), (float('nan'), '미산출'),
    (0, '0원'), (1000., '10.00억 원'), (-.25, '−25만 원')])
def test_money_missing_zero_and_sign(value, expected):
    assert money_label(value) == expected


def test_copy_edit_scope_and_download_state_journey(app):
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='long_term_rp_input_mode').set_value('emission_goal').run()
    app.number_input(key='long_term_rp_goal_reduction').set_value(10.).run()
    app.button(key='long_term_rp_submit').click().run()
    app.button(key='pw_copy_b').click().run()
    assert app.session_state['long_term_rp_package'] == 'regional_policies_b'
    app.button(key='edit_regional_policies_b_0').click().run()
    app.number_input(key='long_term_rp_goal_reduction').set_value(20.).run()
    app.button(key='long_term_rp_submit').click().run()
    app.button(key='pw_calculate').click().run()
    before = deepcopy(doc(app, 'long_term'))
    assert before['draft']['plans']['A'][0]['reduction_pct'] == 10.
    assert before['draft']['plans']['B'][0]['reduction_pct'] == 20.
    downloaded = document_for_save(before)
    downloaded['saved_at'] = '2020-01-01T00:00:00+00:00'
    app.session_state['planning_download_requests'] = {'long_term': download_signature(dumps(downloaded))}
    app.run()
    assert any('내려받기를 요청했습니다' in x.value for x in app.caption)
    app.number_input(key='pw_rep_population').set_value(120000.).run()
    assert any('마지막 내려받기 이후 내용이 바뀌었습니다' in x.value for x in app.caption)
    assert any('조정하거나 직접 입력한 수치 1개' in x.value for x in app.caption)
    app.selectbox(key='pw_region').set_value(data.load_geography().sgg_code.iloc[1]).run()
    app.button(key='pw_calculate').click().run()
    assert any('적용된 정책이 없습니다' in x.value for x in app.warning)
    assert not any('서로 다른 규모' in x.value for x in app.info)
    assert doc(app, 'long_term')['draft']['plans'] == before['draft']['plans']
