import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from clicomap.data_access.paths import DataPaths
from clicomap.data_access.pm_outlook import load_outlook
from clicomap.data_access.pm_outlook_autumn import load
from clicomap.reporting.outlook_validation import threshold_summary


def test_autumn_chronological_validation_and_sensitivity_match_archived_pairs():
    _, _, parent = load_outlook(DataPaths.from_environment())
    gyeongju, admission = load('gyeongju', parent)
    local = threshold_summary(gyeongju)
    assert (local['observed'], local['within'], local['high']) == (92, 74, 0)
    assert local['mae'] == pytest.approx(2.93162898)
    gates = admission['source']['gates']
    assert not gates['41115']['accepted'] and gates['47130']['accepted']
    assert gates['47130']['max_center_shift'] < .30 < gates['41115']['max_center_shift']

    seoul, study = load('seoul', parent)
    assert not study['original_source_check']['passed']
    paired = seoul.dropna(subset=['observed', 'center'])
    high = paired.loc[paired.observed.gt(paired.training_p80)]
    assert (len(paired), len(high), high.date.nunique(), paired.observed.gt(35).sum()) == (2296, 23, 3, 0)
    rise, drop = paired.q95-paired.q50, paired.q50-paired.q05
    certain = paired.observed.between(np.maximum(0, paired.center_max-drop), paired.center_min+rise)
    possible = paired.observed.between(np.maximum(0, paired.center_min-drop), paired.center_max+rise)
    assert (certain.sum(), possible.sum()) == (2040, 2112)
    assert (certain.loc[high.index].sum(), possible.loc[high.index].sum()) == (1, 1)
    row = study['traces'][0]
    assert row['center'] == pytest.approx(sum(row[key] for key in ('intercept', 'prior_pm', 'calendar', 'weather', 'floor')))


def test_autumn_view_marks_source_scope_and_keeps_observations_available():
    app = AppTest.from_string(
        'from clicomap.dashboard.adopted_model_view import render_overview\nrender_overview()',
        default_timeout=20,
    ).run()
    app.segmented_control(key='adopted_validation_scope').set_value('다른 기간 검증').run()
    assert app.dataframe[0].value.shape[0] == 3
    app.segmented_control(key='adopted_extension_period').set_value('8~10월 경주 검증').run()
    assert not app.exception and [metric.value for metric in app.metric] == ['2.93 µg/m³', '74/92일', '0일']
    assert any('수원 팔달구' in message.value and '보류' in message.value for message in app.markdown)
    assert len(app.get('plotly_chart')) == len(app.get('download_button')) == 1
    app.segmented_control(key='adopted_extension_period').set_value('8~10월 서울 강수 민감도').run()
    assert not app.exception
    assert any('2,296건' in message.value and '88.9%~92.0%' in message.value for message in app.markdown)
    assert any('23건' in message.value and '1건입니다' in message.value for message in app.caption)
    assert any('서울 서초구' in message.value and '27.2' in message.value for message in app.markdown)
    assert any('사전 기준 0.30을 초과' in message.value for message in app.markdown)
    assert len(app.get('plotly_chart')) == len(app.get('download_button')) == 1
