"""Coverage, map selection and selected-year journeys, without imputed observations."""
from pathlib import Path
import json
from urllib.parse import unquote

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
from clicomap.dashboard import data_explorer as ui
from clicomap.mock.variable_values import generate_bau_prediction
from clicomap.utils.data_loader import aggregate_observed_annual, load_sgg_geojson


@pytest.fixture
def geo():
    return load_sgg_geojson().iloc[:3].copy()


@pytest.fixture
def hist(geo):
    codes = geo.sgg_code.tolist()
    return pd.DataFrame([
        {'sgg_code': c, 'sgg_name': c, 'sido': '테스트', 'year': y,
         'pm25': value, 'data_source': 'observed_daily',
         'valid_days': 300 if pd.notna(value) else 0, 'expected_days': 366 if y == 2024 else 365,
         'coverage': .82 if pd.notna(value) else 0.,
         'value_status': '관측 연평균' if pd.notna(value) else '관측값 없음'}
        for y, values in [(2024, [20., np.nan, 0.]), (2025, [10., 30., np.nan])]
        for c, value in zip(codes, values)])


def test_boundary_universe_includes_absent_rows_and_zero_is_a_value(geo, hist):
    frame = ui.complete_map_frame(geo, hist.iloc[:2], 2024, 'Historical')
    assert frame.sgg_code.tolist() == geo.sgg_code.tolist()
    assert frame.pm25.notna().sum() == 1
    assert frame.value_status.iloc[2] == '관측값 없음'
    full = ui.complete_map_frame(geo, hist, 2024, 'Historical')
    deck = ui.build_map(geo, full, 'Historical')
    layer = json.loads(deck.to_json())['layers'][0]
    props = [f['properties'] for f in layer['data']['features']]
    assert {p['sgg_code'] for p in props if p['available']} == {geo.sgg_code.iloc[0], geo.sgg_code.iloc[2]}
    assert [p['sgg_code'] for p in props if not p['available']] == [geo.sgg_code.iloc[1]]
    assert props[2]['value_label'] == '0.00 μg/m³'
    assert props[1]['fill_color'] == ui._rgb(ui.MISSING_COLOR)
    assert layer['pickable'] is True
    assert {p['sgg_code'] for p in props} == set(geo.sgg_code)
    assert deck.map_style.startswith('data:application/json,')
    assert json.loads(unquote(deck.map_style.split(',', 1)[1]))['sources'] == {}
    assert layer['lineWidthUnits'] == 'pixels'


def test_all_missing_year_still_has_clickable_geometry(geo, hist):
    frame = ui.complete_map_frame(geo, hist, 2030, 'Historical')
    deck = ui.build_map(geo, frame, 'Historical')
    assert frame.pm25.isna().all()
    layer = json.loads(deck.to_json())['layers'][0]
    props = [f['properties'] for f in layer['data']['features']]
    assert layer['pickable'] is True
    assert all(p['fill_color'] == ui._rgb(ui.MISSING_COLOR) for p in props)
    assert {p['sgg_code'] for p in props} == set(geo.sgg_code)


def test_duplicate_region_year_rejected(geo, hist):
    with pytest.raises(pd.errors.MergeError):
        ui.complete_map_frame(geo, pd.concat([hist, hist.iloc[:1]]), 2024, 'Historical')


def test_annual_coverage_counts_calendar_days_and_keeps_absent_regions(geo):
    daily = pd.DataFrame({'sgg_code': geo.sgg_code.iloc[0], 'date': pd.date_range('2024-01-01', periods=275), 'pm25': 0.})
    annual = aggregate_observed_annual(daily, geo)
    assert len(annual) == len(geo)
    assert annual.pm25.iloc[0] == 0
    assert annual.expected_days.iloc[0] == 366
    assert annual.coverage.iloc[0] == pytest.approx(275 / 366)
    assert annual.value_status.iloc[1] == '관측값 없음'
    daily.loc[274, 'pm25'] = np.inf
    annual = aggregate_observed_annual(daily, geo)
    assert annual.pm25.iloc[0] == 0
    assert annual.pm25.iloc[1:].isna().all()
    assert annual.valid_days.iloc[0] == 274
    assert '274/366' in annual.value_status.iloc[0]
    assert '75% 미만' in annual.value_status.iloc[0]
    with pytest.raises(ValueError, match='Duplicate'):
        aggregate_observed_annual(pd.concat([daily, daily.iloc[:1]]), geo)


def test_example_preserves_missing_baseline_and_uses_actual_horizon(hist):
    full = generate_bau_prediction(baseline_2024=hist)
    subset = generate_bau_prediction(years=[2030], baseline_2024=hist)
    pd.testing.assert_frame_equal(subset.reset_index(drop=True), full.loc[full.year == 2030].reset_index(drop=True))
    assert subset.pm25_bau.iloc[0] == round(20 * .98 ** 6, 2)
    assert pd.isna(subset.pm25_bau.iloc[1])
    assert subset.pm25_bau.iloc[2] == 0
    assert subset.baseline_status.iloc[1] == '관측값 없음'
    assert subset.data_source.eq('illustrative_projection').all()


@pytest.fixture
def app(monkeypatch, geo, hist):
    monkeypatch.setattr(ui, 'load_sgg_geojson', lambda: geo)
    monkeypatch.setattr(ui, 'load_pm25_historical', lambda: hist)
    monkeypatch.setattr(ui, 'load_bau_prediction', lambda: generate_bau_prediction(baseline_2024=hist))
    return AppTest.from_string('''
import streamlit as st
from clicomap.dashboard import header, data_explorer
from clicomap.dashboard.data_explorer import _persist_map_selection
if st.session_state.get('map_event'):
    _persist_map_selection('map_event')
    st.session_state.pop('map_event')
mode = header.render(default_mode=st.session_state.get('view_mode', 'Historical'))
if mode != 'Scenario':
    data_explorer.render(mode)
''', default_timeout=30).run()


def metrics(app):
    assert not app.exception
    return {m.label: m.value for m in app.metric}


def test_retired_view_recovers_and_research_requires_explicit_entry():
    app = AppTest.from_string('''
import streamlit as st
from clicomap.dashboard import header
st.write(header.render(st.session_state.get('view_mode', 'Scenario')))
''')
    app.session_state['view_mode'] = 'BAU'
    app.run()
    assert not app.exception
    assert app.radio(key='view_mode').value == 'Historical'
    assert app.radio(key='view_mode').options == ['정책 비교', '관측 자료']
    app.button(key='open_emission_research').click().run()
    assert not app.exception
    assert app.radio(key='view_mode').value == 'EmissionForecast'
    app.radio(key='view_mode').set_value('Scenario').run()
    assert app.radio(key='view_mode').options == ['정책 비교', '관측 자료']


def test_sparse_observations_are_averaged_shown_and_used_as_example_baseline(app, monkeypatch, geo):
    # Missing days must neither erase available measurements nor enter the divisor as zeros.
    daily = pd.DataFrame({'sgg_code': [geo.sgg_code.iloc[0]] * 4 + [geo.sgg_code.iloc[1]],
        'date': pd.to_datetime(['2024-01-01', '2024-06-01', '2024-06-02', '2024-12-31', '2024-01-01']),
        'pm25': [10., 30., np.nan, -1., 5.]})
    annual = aggregate_observed_annual(daily, geo)
    assert annual.pm25.iloc[0] == 20.
    assert annual.valid_days.iloc[0] == 2
    assert annual.pm25.iloc[1] == 5.  # Even one valid day is displayed.
    assert annual.valid_days.iloc[1] == 1
    assert pd.isna(annual.pm25.iloc[2])
    monkeypatch.setattr(ui, 'load_pm25_historical', lambda: annual)
    app.run()
    assert metrics(app)['값이 있는 지역'] == '2 / 3곳'
    app.selectbox(key='explorer_region').set_value(geo.sgg_code.iloc[0]).run()
    assert metrics(app)['2024년 관측 연평균'] == '20.00 μg/m³'
    assert any('75% 미만이어도' in c.value for c in app.caption)
    frame = ui.complete_map_frame(geo, annual, 2024, 'Historical')
    assert '75% 미만' in ui._table(frame, 'Historical')['자료 상태'].iloc[0]
    features = json.loads(ui.build_map(geo, frame, 'Historical').to_json())['layers'][0]['data']['features']
    assert features[0]['properties']['available'] is True
    assert features[0]['properties']['fill_color'] != ui._rgb(ui.MISSING_COLOR)
    example = generate_bau_prediction(years=[2025], baseline_2024=annual)
    assert example.pm25_bau.iloc[0] == 19.6
    assert '75% 미만' in example.baseline_status.iloc[0]
    assert pd.isna(example.pm25_bau.iloc[2])


def test_year_region_and_mode_changes_stay_in_sync(app, geo):
    assert metrics(app)['2025년 시군구 평균'] == '20.00 μg/m³'
    app.selectbox(key='explorer_year_Historical').set_value(2024).run()
    assert metrics(app)['2024년 시군구 평균'] == '10.00 μg/m³'
    missing_code = geo.sgg_code.iloc[1]
    app.selectbox(key='explorer_region').set_value(missing_code).run()
    assert metrics(app)['2024년 관측 연평균'] == '자료 부족'
    assert app.session_state['selected_sgg'] == missing_code
    app.button(key='explorer_recent').click().run()
    assert app.selectbox(key='explorer_year_Historical').value == 2025
    assert metrics(app)['2025년 관측 연평균'] == '30.00 μg/m³'
    assert 'BAU' not in app.radio(key='view_mode').options
    app.radio(key='view_mode').set_value('Scenario').run()
    app.radio(key='view_mode').set_value('Historical').run()
    assert app.radio(key='view_mode').value == 'Historical'
    assert app.selectbox(key='explorer_region').value == missing_code
    assert metrics(app)['2025년 관측 연평균'] == '30.00 μg/m³'
    app.selectbox(key='explorer_region').set_value('').run()
    assert app.session_state['selected_sgg'] is None
    assert len(metrics(app)) == 3


def test_map_click_selects_missing_region_then_another_region(app, geo):
    # Streamlit AppTest cannot click a WebGL polygon; exercise the real callback event contract.
    for code in geo.sgg_code.iloc[1:]:
        app.session_state['map_event'] = {'selection': {'objects': {'regions': [{'properties': {'sgg_code': code}}]}}}
        app.run()
        assert not app.exception
        assert app.selectbox(key='explorer_region').value == code
    assert app.session_state['_map_selection_version'] == 2


def test_single_year_all_missing_and_empty_source_have_clear_states(app, monkeypatch, hist):
    missing = hist.loc[hist.year == 2024].assign(pm25=np.nan)
    monkeypatch.setattr(ui, 'load_pm25_historical', lambda: missing)
    app.run()
    assert app.selectbox(key='explorer_year_Historical').value == 2024
    assert metrics(app)['2024년 시군구 평균'] == '미산출'
    assert metrics(app)['자료 부족 지역'] == '3곳'
    assert any('표시할 연도별 값이 없습니다' in i.value for i in app.info)
    monkeypatch.setattr(ui, 'load_pm25_historical', lambda: hist.iloc[:0])
    app.run()
    assert not app.exception
    assert any('표시할 연도 자료가 없습니다' in i.value for i in app.info)


def test_no_baseline_does_not_generate_mock_fallback(geo, hist):
    result = generate_bau_prediction(baseline_2024=hist.loc[hist.year == 2025])
    assert result.empty
    assert 'pm25_bau' in result.columns


def test_download_has_missing_reason_and_trend_does_not_bridge_gap(geo, hist):
    frame = ui.complete_map_frame(geo, hist, 2024, 'Historical')
    table = ui._table(frame, 'Historical')
    assert len(table) == 3 and table['관측 PM2.5 (μg/m³)'].isna().sum() == 1
    assert table['자료 상태'].iloc[1] == '관측값 없음'
    fig = ui.trend_figure(pd.DataFrame({'year': [2023, 2024, 2025], 'pm25': [50., np.nan, 40.]}), 'Historical', 2024)
    assert fig.data[0].connectgaps is False
    assert fig.layout.yaxis.range is None  # No old 45 µg/m³ clipping.
