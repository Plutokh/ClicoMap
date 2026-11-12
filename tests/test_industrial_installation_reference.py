import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard.policy_process_cases import load
from clicomap.planning.industrial_installation_reference import benchmark


@pytest.fixture
def case():
    return next(item for item in load() if item['id'] == 'kei_small_facility_replacements')


def test_reference_matches_lifetime_table_and_caps_one_installation_at_lifetime(case):
    facility = case['facilities'][0]
    assert sum(facility['installations'] for facility in case['facilities']) == case['matched_installations'] == 3582
    reference = benchmark(case, facility, 1_000_000_000, 1976, 20)
    assert reference == {'reference_hours': 1976, 'years_used': 13, 'tonnes': {'TSP': 111.5}}
    reduced = benchmark(case, facility, 1_000_000_000, 988, 5)
    assert reduced['tonnes'] == {'TSP': pytest.approx(111.5 * 0.5 * 5 / 13)}
    assert 'PM2.5' not in reduced['tonnes']


@pytest.mark.parametrize('inputs', [(0, 1976, 1), (10**9, 8761, 1), (10**9, 1976, float('nan'))])
def test_reference_requires_physical_and_finite_inputs(case, inputs):
    with pytest.raises(ValueError, match='범위'):
        benchmark(case, case['facilities'][0], *inputs)


def test_rto_keeps_reported_thc_without_converting_it_to_voc_or_conflicting_sox(case):
    rto = next(facility for facility in case['facilities'] if '(RTO)' in facility['name'])
    assert benchmark(case, rto, 1_000_000_000, 1976, 10.3)['tonnes'] == {'THC': 717.0}


def test_public_case_renders_observed_cost_and_a_separate_conditional_estimate(case):
    app = AppTest.from_string('from clicomap.dashboard.policy_process_cases import render\nrender()',
                              default_timeout=25).run()
    app.selectbox[0].set_value(case).run()
    assert not app.exception
    assert [metric.value for metric in app.metric] == ['1,402건', '7,865만원', '471 m³/분']
    assert not any('누적 참고 추정' in item.value for item in app.markdown)
    app.number_input(key='cw_industry_ref_cost').set_value(1000.).run()
    assert any('42.88t' in item.value for item in app.markdown)
