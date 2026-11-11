import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.policy_explanations import classify, render
from clicomap.dashboard.policy_process_cases import load
from clicomap.dashboard.road_cleaning_case import measured_changes, workload_rows


def road_case():
    return next(item for item in load() if item['id'] == 'national_road_cleaning_2023')


def test_public_case_keeps_the_measured_concentration_and_program_workload_distinct():
    case = road_case()
    field = case['field']
    assert field['roads'] == 43 and field['regions'] == ['서울', '인천', '경기', '대전']
    assert (field['pre_minutes'], field['post_minutes']) == ([10, 30], [30, 60])
    third, fourth = measured_changes(field)
    assert (third['before'], third['after'], third['published_drop_pct']) == (162, 109, 37.)
    assert (fourth['before'], fourth['after'], fourth['drop_ug_m3'], fourth['published_drop_pct']) == (141, 73, 68, 43.7)
    assert fourth['drop_from_published_means_pct'] == pytest.approx(48.22695035)
    national, *regions = workload_rows(case['program'])
    assert len(regions) == 17
    for field in ('roads', 'designated_km', 'cleaned_km'):
        assert sum(row[field] for row in regions) == pytest.approx(national[field])
    assert (national['roads'], national['cleaned_km']) == (495, 306657)
    assert sum(case['program']['vehicle_counts'].values()) == 1794
    assert case['program']['published_pm10_estimate_t'] == 260


def test_public_case_navigation_exposes_a_regional_workload_without_allocating_national_emissions():
    app = AppTest.from_string('from clicomap.dashboard.policy_process_cases import render\nrender()',
                              default_timeout=25).run()
    app.selectbox[0].set_value(road_case()).run()
    assert not app.exception
    assert any('68 µg/m³ 감소' in m.value and '43.7%' in m.value for m in app.markdown)
    assert any('48.2%' in m.value and '구간별 원자료' in m.value for m in app.markdown)
    app.segmented_control(key='cw_road_case_view').set_value('집행 실적').run()
    app.selectbox(key='cw_road_workload_region').set_value('충청남도').run()
    assert not app.exception
    assert [item.value for item in app.metric] == ['37개', '183.4 km', '15,233 km']
    assert any('전국 PM10 260톤 감축 추정' in m.value for m in app.markdown)
    assert any('지역별 설치비와 운영비' in m.value for m in app.markdown)
    assert len(app.get('download_button')) == 1


def test_existing_explanation_links_the_road_measurement_case():
    key = classify('도로 청소로 수거한 먼지 무게가 대기 중 배출 감축량이야?')
    text = render(key)
    assert key == 'road_collection_boundary'
    assert '시도별 청소거리' in text and 'EPIC_NUM=237859' in text
