import json
from statistics import mean

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.data_access.paired_daily_pm25 import (
    CASE_ID, ROTATION_CASE_ID, SEOUL_CASE_ID, case_dates, load_case, load_clock_review, load_rotation_case,
    load_rotation_weather, load_seoul_case, rotation_average, rotation_weather_series,
)


def test_archived_pair_matches_the_observation_calendar_and_keeps_the_effect_signed():
    manifest, rows = load_case()
    assert manifest['model']['grid']['source_grid_id'] == '51_25'
    assert manifest['model']['model_day_timezone_verified'] is False
    assert tuple(row['day'] for row in rows) == case_dates()
    assert len(rows) == 123 and sum(row['observed'] is not None for row in rows) == 119
    assert all(row['effect'] == row['base'] - row['policy'] for row in rows)
    assert mean(row['effect'] for row in rows) == pytest.approx(.57941727)
    assert min(row['effect'] for row in rows) < 0
    peak = max(rows, key=lambda row: row['effect'])
    assert peak['day'].isoformat() == '2017-01-13'
    assert peak['effect'] == pytest.approx(3.62035820)


def test_seoul_model_view_preserves_the_two_independently_sourced_series():
    data = load_seoul_case()
    assert mean(row['observed'] for row in data['rows']) == pytest.approx(74.83166667)
    assert data['reported_day'] == {'observed': 74.8, 'estimated_without': 76.3}
    assert max(row['estimated_without'] - row['observed'] for row in data['rows']) == pytest.approx(6.14)
    app = AppTest.from_string('from clicomap.dashboard.model_implementation import render\nrender({})', default_timeout=15)
    app.query_params['case'] = SEOUL_CASE_ID
    app.run()
    assert not app.exception
    graph = next(chart for chart in app.get('plotly_chart') if chart.key == 'cw_model_seoul_policy')
    observed, no_policy, difference = json.loads(graph.proto.spec)['data']
    assert observed['x'] == no_policy['x'] == difference['x'] == list(range(1, 25))
    assert observed['yaxis'] == no_policy['yaxis'] == 'y'
    assert difference['yaxis'] == 'y2' and difference['y'][14] == pytest.approx(6.14)
    assert any('시행 조건의 독립 모의' in caption.value for caption in app.caption)


def test_seosan_audit_does_not_plot_unverified_slots_as_dated_observations():
    audit = load_clock_review()
    assert audit['observed_hours'] == 24 and audit['observed'] == pytest.approx(9.79166667)
    assert [window['mean'] for window in audit['baseline_windows']] == pytest.approx([71.83855, 62.44538, 46.12327])
    assert audit['neighborhood'] == pytest.approx([43.16132, 74.10490])
    app = AppTest.from_string('from clicomap.dashboard.model_implementation import render\nrender({})', default_timeout=15)
    app.query_params['case'] = CASE_ID
    app.run()
    assert not app.exception
    assert not app.get('plotly_chart')
    assert '43.16–74.10' in app.dataframe[0].value['PM₂.₅ (µg/m³)'].to_list()
    assert any('날짜와 시간대가 확인되지 않아' in caption.value for caption in app.caption)


def test_vehicle_rotation_matches_the_model_tables_and_district_measurements():
    case = load_rotation_case()
    count, aggregate = rotation_average(case)
    assert count == 24 and all(row['observed'] is not None for row in aggregate)
    assert case['issued_days'] == ['2018-01-15', '2018-01-17', '2018-01-18']
    assert aggregate[4]['change'] == pytest.approx(-1.4975)
    assert aggregate[4]['observed'] == pytest.approx(88.2179574)
    _, district = rotation_average(case, '강남구')
    assert district[4]['date'] == '2018-01-17'
    assert [district[4][key] for key in ('base', 'applied', 'change', 'observed')] == pytest.approx(
        (58.36, 56.239, -2.121, 88.125)
    )
    assert rotation_average(case, '서대문구')[1][0]['observed'] is None


def test_vehicle_rotation_places_the_three_dated_series_on_one_chart():
    app = AppTest.from_string('from clicomap.dashboard.model_implementation import render\nrender({})', default_timeout=15)
    app.query_params['case'] = ROTATION_CASE_ID
    app.run()
    assert not app.exception
    app.selectbox(key='cw_model_rotation_district').select('강남구').run()
    assert not app.exception
    chart = next(item for item in app.get('plotly_chart') if item.key == 'cw_model_rotation_policy')
    observed, base, applied, change = json.loads(chart.proto.spec)['data']
    assert observed['x'] == base['x'] == applied['x'] == change['x'] == list(range(13, 19))
    assert observed['yaxis'] == base['yaxis'] == applied['yaxis'] == 'y'
    assert (observed['y'][4], base['y'][4], applied['y'][4], change['y'][4]) == pytest.approx((88.125, 58.36, 56.239, 2.121))
    assert change['yaxis'] == 'y2'
    assert any('50% 줄인 경우' in caption.value for caption in app.caption)


def test_result_reference_map_uses_signed_policy_change_and_matched_seoul_dates():
    app = AppTest.from_string(
        "import streamlit as st\n"
        "from clicomap.dashboard.result_concentration import render\n"
        "render(dict(kind='voc', document={}, seal='test'), overview=lambda: st.markdown('현재 분석 결과'))",
        default_timeout=25,
    ).run()
    assert not app.exception and app.toggle(key='cw_result_map_example_test').value
    assert [tab.label for tab in app.tabs] == ['현재 분석', '서울 사례 추세']
    app.selectbox(key='cw_result_rotation_district').select('강남구').run()
    decks = [json.loads(chart.proto.json) for chart in app.get('deck_gl_json_chart')]
    assert len(decks)==1
    displayed = {item['properties']['name']: item['properties'] for item in decks[0]['layers'][0]['data']['features']}
    assert len(displayed)==25 and displayed['강남구']['value']==pytest.approx(-2.121)
    assert displayed['강남구']['width']==3
    assert '미적용 58.36 → 적용 56.24' in displayed['강남구']['value_label']
    assert any('강남구 -2.12' in node.value and '미적용 58.36 → 적용 56.24' in node.value for node in app.markdown)
    chart = next(chart for chart in app.get('plotly_chart') if chart.key=='cw_result_rotation_trend')
    observed, no_policy, applied, _ = json.loads(chart.proto.spec)['data']
    assert [series['y'][4] for series in (observed,no_policy,applied)]==pytest.approx([88.125,58.36,56.239])
    app.selectbox(key='cw_result_rotation_date').select('2018-01-15').run()
    assert not app.exception and len(app.get('deck_gl_json_chart'))==1
    _, district = rotation_average(load_rotation_case(),'강남구')
    new_deck = json.loads(app.get('deck_gl_json_chart')[0].proto.json)
    new_value = next(node['properties']['value'] for node in new_deck['layers'][0]['data']['features']
                     if node['properties']['name']=='강남구')
    assert new_value == pytest.approx(district[2]['change'])


def test_weather_reconstruction_uses_fixed_cohort_and_validated_holdouts():
    case = load_rotation_case()
    weather = load_rotation_weather(case)
    assert weather['training']['end_year'] == 2023
    assert weather['holdout']['overall']['district_days'] == 148 * 24
    assert weather['holdout']['high']['district_days'] == 614
    assert all(stats['weather'] < stats['lag_only'] for stats in weather['holdout'].values())
    _, district = rotation_average(case, '서대문구')
    assert all(row['weather'] is None for row in rotation_weather_series(weather, district, '서대문구'))
    _, total = rotation_average(case)
    enriched = rotation_weather_series(weather, total)
    assert [row['observed'] for row in enriched] == [row['observed'] for row in total]
    assert enriched[4]['weather'] == pytest.approx(mean(v['weather'] for v in weather['rows'][4]['districts'].values()))


def test_weather_figure_and_maps_follow_same_date_without_policy_series():
    from clicomap.dashboard.policy_concentration_map import SEOUL_CASE
    from clicomap.dashboard.rotation_weather import WEATHER_VIEW

    case = load_rotation_case()
    weather = load_rotation_weather(case)
    app = AppTest.from_string(
        "from clicomap.dashboard.policy_concentration_map import render\nrender()", default_timeout=25,
    ).run()
    app.radio(key='cw_concentration_case').set_value(SEOUL_CASE).run()
    app.segmented_control(key='cw_result_rotation_mode').set_value(WEATHER_VIEW).run()
    app.selectbox(key='cw_result_rotation_district').select('강남구').run()
    app.selectbox(key='cw_result_rotation_date').select('2018-01-15').run()
    assert not app.exception
    graphs = {node.key: json.loads(node.proto.spec) for node in app.get('plotly_chart')}
    graph = graphs['cw_result_rotation_trend']
    assert [item['name'] for item in graph['data'][:3]] == ['실제 관측', '전날 관측 기반', '기상 반영 재구성']
    obs, _, fit, signal = graph['data']
    assert signal['yaxis'] == 'y2' and signal['customdata'][2][0] == weather['rows'][2]['signals']['wind_ms']
    assert all(shape['x0'] == 15 for shape in graph['layout']['shapes'])
    decks = [json.loads(chart.proto.json) for chart in app.get('deck_gl_json_chart')]
    observed_map, weather_map = ({f['properties']['name']: f['properties']['value']
                                 for f in deck['layers'][0]['data']['features']} for deck in decks)
    assert observed_map['강남구'] == pytest.approx(obs['y'][2])
    assert weather_map['강남구'] == pytest.approx(fit['y'][2])
    assert weather_map['서대문구'] is None
    assert any('8.94 → 7.64' in text.value for text in app.caption)
