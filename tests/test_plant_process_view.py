from math import fsum

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard.plant_process_view import MODES, figure, load, selected
from clicomap.dashboard.policy_process_cases import load as load_cases


@pytest.mark.parametrize('pollutant', ['NOx', 'SOx', 'total_dust'])
@pytest.mark.parametrize('baseline', [2013, 2012])
def test_inspectable_plant_stages_reconcile_to_frozen_observations(pollutant, baseline):
    evidence = load()
    annual, change = selected(evidence, pollutant, baseline)
    start = next(row for row in annual if int(row['year']) == baseline)
    end = next(row for row in annual if row['year'] == '2015')
    emission, generation = (float(start[key]) for key in ('reported_emissions_kg', 'generation_mwh'))
    post_emission, post_generation = (float(end[key]) for key in ('reported_emissions_kg', 'generation_mwh'))
    expected_activity = (post_generation - generation) * emission / generation
    expected_intensity = post_generation * (post_emission / post_generation - emission / generation)
    chart = figure(evidence, pollutant, baseline, '변화의 구성')
    assert list(chart.data[0].y) == pytest.approx([emission/1000, expected_activity/1000, expected_intensity/1000, 0])
    assert fsum(chart.data[0].y) == pytest.approx(post_emission/1000)
    assert float(change['observed_change_kg']) == pytest.approx(post_emission - emission)
    monthly = figure(evidence, pollutant, baseline, '월별 배출')
    assert len(monthly.data[0].y) == 48
    for row in annual:
        index = int(row['year']) - 2012
        assert fsum(monthly.data[0].y[12*index:12*(index+1)]) == pytest.approx(float(row['reported_emissions_kg'])/1000)
    indexed = figure(evidence, pollutant, baseline, '발전량·집약도')
    assert [trace.y[baseline-2012] for trace in indexed.data] == pytest.approx([100, 100, 100])


def test_case_flow_preserves_transition_scope_and_dust_identity():
    app = AppTest.from_string('from clicomap.dashboard.plant_process_view import render\nrender()').run()
    assert not app.exception
    assert any('총배출 -5.59%' in row.value for row in app.caption)
    app.selectbox[0].set_value('total_dust').run()
    assert not app.exception
    assert any('총배출 +0.30%' in row.value for row in app.caption)
    assert any('PM2.5' in row.value for row in app.markdown)
    app.selectbox[1].set_value(2012).run()
    assert any('총배출 -23.73%' in row.value for row in app.caption)
    for mode in MODES:
        app.selectbox[2].set_value(mode).run()
        assert not app.exception and len(app.get('plotly_chart')) == 1


def test_plant_observations_open_from_the_public_case_selector():
    case = next(row for row in load_cases() if row['id'] == 'namjeju_bio_2014')
    app = AppTest.from_string('from clicomap.dashboard.policy_process_cases import render\nrender()').run()
    assert not app.exception
    app.selectbox[0].set_value(case).run()
    assert not app.exception
    assert any('총배출 -5.59%' in row.value for row in app.caption)
    assert any('기력발전소 전체 200MW' in row.value for row in app.caption)
