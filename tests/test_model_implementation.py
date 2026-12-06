from copy import deepcopy
import json

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.data_access.regional_iam import load_regional_iam
from clicomap.data_access.voc import load_voc
from clicomap.reporting.concentration_comparison import published_pair
from clicomap.reporting.model_input_policy import rows as input_policy_rows
from clicomap.reporting.model_implementation import (
    FORMULA_READINGS, METHODS, forecast_observation_features, forecast_review_pairs, method_for, source_excerpt,
)
from clicomap.reporting.worked_model import substitutions
from clicomap.reporting.portfolio_selection import explain as explain_selection


PIPELINE_HEADINGS = ['### 사용자 질문', '### 입력 구조화', '### 검증·조건 확정', '### 모델 계산', '### 결과·계산 기록']


def test_projection_uses_only_the_days_preceding_the_target_and_leaves_gaps():
    features = forecast_observation_features({
        'target_date': '2026-04-08',
        'history': [{'date': f'2026-04-{day:02d}', 'pm25': day if day != 3 else None} for day in range(1, 9)],
    })
    values = {row['변수']: row['값 (µg/m³)'] for row in features}
    assert values == {'pm_lag_1': 7, 'pm_lag_2': 6, 'pm_lag_7': 1, 'pm_prior_mean_7': None, 'pm_prior_mean_30': None}


def test_voc_record_stays_bound_to_its_inputs_and_views_show_actual_intermediates():
    state = respond(None, 'VOC 용제 기준 사용량 1000L 대안 사용량 1200L 기준 함유량 500g/L '
                    '대안 함유량 200g/L 기준 공기배출분율 80% 대안 공기배출분율 50%',
                    {'regions': [], 'capss': None, 'versions': {}, 'voc': load_voc()}, today='2026-11-16')
    saved = deepcopy(state['result'])
    _, equations, outputs = substitutions(saved)
    assert [line.expression for line in equations] == [
        '1,000 × 500 ÷ 1,000 ≈ 500 kg', '500 × 0.8 ≈ 400 kg',
        '1,200 × 200 ÷ 1,000 ≈ 240 kg', '240 × 0.5 ≈ 120 kg',
        '500 − 240 ≈ 260 kg', '400 − 120 ≈ 280 kg',
    ]
    assert outputs[-1].analysis_value == '280 kg'
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                              'render(st.session_state["saved_state"], archived=st.session_state["is_archive"])',
                              default_timeout=20)
    app.session_state['saved_state'] = state
    app.session_state['is_archive'] = False
    app.run()
    assert not app.exception and app.selectbox[0].value == '현재 계산 기록'
    summary = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert all(heading in summary for heading in ('실제 적용값', '숫자를 대입한 식', '분석 화면 결과'))
    assert '400 − 120 ≈ 280 kg' in summary and '<dd>280 kg</dd>' in summary
    assert set(FORMULA_READINGS) == set(METHODS)
    for name, method in METHODS.items():
        assert tuple(bool(stage.equation) for stage in method.stages) == tuple(map(bool, FORMULA_READINGS[name]))
    assert [button.label for button in app.button] == ['모형 설명 열기']
    assert not app.tabs and not app.dataframe
    assert not any(heading.value in PIPELINE_HEADINGS for heading in app.markdown)
    assert any('진행 상태 · 계산 기록 확인 가능' == caption.value for caption in app.caption)
    app.button[0].click().run()
    assert not app.exception and not app.tabs
    assert [heading.value for heading in app.markdown if heading.value in PIPELINE_HEADINGS]==PIPELINE_HEADINGS
    assert any('LLM은 이 단계에만 사용' in caption.value for caption in app.caption)
    for note in FORMULA_READINGS['voc']:
        assert any(note == caption.value for caption in app.caption)
    step_headings = ['#### 1 · 입력 변환','#### 2 · 함수와 모델 통합','#### 3 · 출력과 검증']
    assert [heading.value for heading in app.markdown if heading.value in step_headings]==step_headings
    input_policy = next(node.proto.body for node in app.get('html') if 'cw-input-policy' in node.proto.body)
    assert all(detail in input_policy for detail in ('기준 80% · 대안 50%', '기준 500 · 대안 240 kg',
                                                   '280 kg · 기준−대안', '지역 PM2.5 농도·건강편익'))
    frame = next(table.value for table in app.dataframe if '공기 방출비 (0~1)' in table.value)
    assert frame['공기 방출비 (0~1)'].to_list() == [.8, .5]
    assert frame['함유 VOC (kg)'].to_list() == [500, 240]
    assert frame['방출 VOC (kg)'].to_list() == [400, 120]
    assert 'def _side(segment,prefix)' in source_excerpt('clicomap/planning/voc.py', '_side')[1]
    assert any('입력' in table.value.columns for table in app.dataframe)
    output = next(table.value for table in app.dataframe if '출력' in table.value)
    assert 280 in output['값'].to_list()
    assert app.session_state['saved_state']['result'] == saved
    app.session_state['is_archive'] = True
    app.run()
    assert not app.exception and app.selectbox[0].value == '열어 본 과거 계산 기록'
    assert not app.dataframe
    next(button for button in app.button if button.label=='모형 설명 열기').click().run()
    output = next(table.value for table in app.dataframe if '출력' in table.value)
    assert 280 in output['값'].to_list()

    state['result']['document']['rows'][0]['base']['conditional_air_voc_kg'] = 999
    app.session_state['saved_state'] = state
    app.run()
    assert not app.dataframe and any('대조할 수 없어' in w.value for w in app.warning)


def test_pipeline_shows_the_actual_question_and_missing_condition_before_calculation():
    from clicomap.dashboard.conversation_workspace import _resources

    resources, _ = _resources()
    state = respond(None, '예산 1억원으로 차량 통행규제랑 사업장 가동조정을 이틀 비교해줘.',
                    resources, today='2026-11-19')
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                              'render(st.session_state["saved_state"])')
    app.session_state['saved_state'] = state
    app.run()
    assert not app.exception and app.selectbox[0].value == '현재 검토 조건'
    assert not app.tabs
    assert any('조건 확인 중' in caption.value for caption in app.caption)
    app.button[0].click().run()
    assert not app.exception and not app.tabs
    assert any('예산 1억원' in line.value for line in app.get('text'))
    assert any('어느 지역' in line.value for line in app.get('text'))
    assert any('계산 대기' in caption.value for caption in app.caption)
    assert any('계산하면 결과' in caption.value for caption in app.caption)


def test_voc_input_policy_separates_required_values_from_a_missing_fraction_and_derived_outputs():
    material = {'regions': [], 'capss': None, 'versions': {}, 'voc': load_voc()}
    today = '2026-11-19'

    def inputs(state):
        return {row['입력·변수']: row for row in input_policy_rows(state['result'])}

    state = respond(None, 'VOC 용제 사용량 1000L, 기준 함유량 300g/L, 대안 함유량 100g/L, '
                    '기준 공기배출분율 80%', material, today=today)
    initial = inputs(state)
    assert initial['같은 작업 범위의 사용량']['처리 방식'] == '양쪽 공통 요청값'
    assert initial['공기배출분율']['현재 적용'] == '기준 80% · 대안 추가 확인'
    assert initial['공기배출분율']['처리 방식'] == '추가 확인 · 기본값 없음'
    assert initial['공기방출 VOC 변화']['현재 적용'] == '양쪽 분율 확인 후 계산'
    state = respond(state, '대안 공기배출분율은 50%로 봐줘', material, today=today)
    first = inputs(state)
    assert first['공기방출 VOC 변화']['현재 적용'] == '190 kg · 기준−대안'
    state = respond(state, '대안 공기배출분율만 60%로 바꿔줘', material, today=today)
    revised = inputs(state)
    assert revised['같은 작업 범위의 사용량'] == first['같은 작업 범위의 사용량']
    assert revised['함유 VOC'] == first['함유 VOC'] == initial['함유 VOC']
    assert revised['공기배출분율']['현재 적용'] == '기준 80% · 대안 60%'
    assert revised['공기방출 VOC 변화']['현재 적용'] == '180 kg · 기준−대안'


def test_calendar_view_uses_its_monthly_activity_path_and_saved_values():
    from calendar_support import resources
    from clicomap.assistant.portfolio_parse import CONFIRM

    material = resources()
    state = respond(None, '서울 강남구에서2026-11-01부터6개월간 LNG 보일러100대를 교체하는 효과를 계산해줘. 가스단가1200원/m³',
                    material, today='2026-10-29')
    state = respond(state, CONFIRM, material, today='2026-10-29')
    result = state['result']
    assert method_for(result) == 'calendar'
    inputs, equations, outputs = substitutions(result)
    assert inputs[-1].expression == '1,200 원/m³'
    assert '80% ÷ 92.3%' in equations[0].expression
    assert [output.analysis_value for output in outputs[:2]] == ['44.889 kg', '6,000 만원']
    assert '1,200 원/m³' in outputs[2].expression
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                              'render(st.session_state["saved_state"])', default_timeout=25)
    app.session_state['saved_state'] = state
    app.run()
    assert not app.exception
    original = result['document']['unit_response']['monthly_unit_activity']
    assert not app.get('plotly_chart')
    next(button for button in app.button if button.label=='모형 설명 열기').click().run()
    frame = next(table.value for table in app.dataframe if '가동 일수' in table.value)
    assert frame['가동 일수'].to_list() == [row['active_days'] for row in original]
    figure = next(chart for chart in app.get('plotly_chart') if chart.key == 'cw_model_calendar_activity')
    series = json.loads(figure.proto.spec)['data']
    for line, field in zip(series, ('seasonal_reference_gas_m3', 'uniform_reference_gas_m3')):
        assert line['y'] == pytest.approx([row[field] for row in original])


def test_public_health_substitution_matches_the_selected_receptor_and_saved_metrics():
    state = respond(None, '수도권 공개 연간 사례의 건강편익과 농도 변화를 보여줘',
                    {'regions': [], 'capss': None, 'versions': {}, 'regional_iam': load_regional_iam()}, today='2026-11-17')
    inputs, equations, outputs = substitutions(state['result'])
    assert inputs[0].expression == '-2 µg/m³ · 대안−기준'
    assert 'exp(' in equations[-1].expression
    assert [row.analysis_value for row in outputs] == ['43.19 명/년', '363.87 억원']


def test_budget_mix_reconciles_one_common_case_and_reports_the_limits():
    from clicomap.assistant.portfolio_parse import CONFIRM
    from portfolio_support import resources

    material = resources()
    question = ('서울 강남구에서 예산 8천만원으로 향후 3년간 어떤 정책을 실행하면 NOx를 가장 많이 줄일 수 있어? '
                '단일 정책과 조합을 비교해줘. 버스3대 보일러60대')
    state = respond(None, question, material, today='2026-11-17')
    state = respond(state, CONFIRM, material, today='2026-11-17')
    result = state['result']
    trace = explain_selection(result)
    assert trace['quantities'] == [3, 54]
    assert [row['cost'] for row in trace['rows']] == [47_325_000, 32_400_000]
    assert trace['remaining'] == 275_000
    assert trace['constraints']['bus_pm_nox'] == ('물량 상한 도달', '총예산 잔액 부족')
    assert trace['constraints']['lng_boiler'] == ('총예산 잔액 부족',)
    assert trace['total_kg'] == pytest.approx(3752.416519887)
    assert sum(row['contribution_kg'] for row in trace['rows']) == pytest.approx(trace['total_kg'])
    assert len(trace['alternatives']) == 2 and all(row['difference_kg'] > 0 for row in trace['alternatives'])

    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                              'render(st.session_state["saved_state"])', default_timeout=25)
    app.session_state['saved_state'] = state
    app.run()
    assert not app.exception
    html = next(element.proto.body for element in app.get('html') if 'cw-model-selection' in element.proto.body)
    assert all(value in html for value in ('7,972.5만원', '27.5만원', '3.752t', '물량 상한 도달'))
    next(button for button in app.button if button.label=='모형 설명 열기').click().run()
    assert not app.exception and not app.tabs
    assert [heading.value for heading in app.markdown if heading.value in PIPELINE_HEADINGS]==PIPELINE_HEADINGS


def test_calendar_mix_explains_an_earmarked_fund_from_the_saved_plan():
    from calendar_support import material, request
    from clicomap.planning.funded_calendar_policy import assess

    doc = assess(material(), request(mode='max_reduction', goal='NOx', budget_krw=80_000_000,
                                     bus_capacity=3, boiler_capacity=60, bus_quantity=None, boiler_quantity=None,
                                     policy_fund_caps_krw={'boiler': 3_600_000}, policy_focus='both'))
    trace = explain_selection(dict(kind='calendar', document=doc))
    assert trace['quantities'] == [3, 6]
    assert trace['resources'][0]['amount'] == 3_600_000
    assert trace['constraints']['lng_boiler'] == ('보일러 전용 재원 잔액 부족',)
    assert sum(row['contribution_kg'] for row in trace['rows']) == pytest.approx(trace['total_kg'])


def test_forecast_review_pairs_match_the_selected_clock_model_and_subset():
    doc = {'focus': {'reference': 'timestral_pm'}, 'input_clock': {'horizon': 2}, 'daily': [
        {'date': '2026-01-01', 'horizon': 1, 'model': 'timestral_pm', 'selected': True},
        {'date': '2026-01-01', 'horizon': 2, 'model': 'ridge_pm', 'selected': True},
        {'date': '2026-01-01', 'horizon': 2, 'model': 'timestral_pm', 'selected': False},
        {'date': '2026-01-02', 'horizon': 2, 'model': 'timestral_pm', 'selected': True},
    ]}
    assert forecast_review_pairs(doc) == [doc['daily'][3]]


def test_replay_uses_the_actual_plan_ledger_and_distinguishes_released_cash():
    from portfolio_support import resources

    question = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
                '차량 운행제한과 도로 살수. 차량 운행제한은 일당 2천만원, 도로 살수는 일당 800만원. '
                '도로 살수 발동 기준 55µg/m³ 이상. 하루 지연, 예측 상한 기준, 예산 5억원, Timestral만. '
                '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
                '분할 지급: 2026-01-01 1천만원, 2026-04-30 4억9000만원')
    state = respond(None, question, resources(), today='2026-11-09')
    result = state['result']
    assert method_for(result) == 'forecast_policy_replay'
    replay = result['document']['policy_replay']
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                              'render(st.session_state["saved_state"], archived=True)', default_timeout=60)
    app.session_state['saved_state'] = state
    app.run()
    chooser = next(widget for widget in app.selectbox if widget.label == '대응 시나리오')
    for index in (0, next(i for i, case in enumerate(replay['scenarios']) if case['release_profile'] == 'upfront')):
        chooser.set_value(index).run()
        assert not app.exception
        case = replay['scenarios'][index]
        rows = [row for row in replay['daily'] if row['plan_id'] == case['plan_id']]
        summary = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
        assert f"<dt>가정 비용</dt><dd>{case['spent_krw']:,}원</dd>" in summary
        assert f"<dt>고농도일 대응</dt><dd>{case['events_served']}일 · 전체 시행 {case['response_days']}일</dd>" in summary
        applied = '시작일 전액 지급' if case['release_profile'] == 'upfront' else '지정일별 지급'
        assert applied in summary
        if case['release_profile'] == 'upfront':
            cash = rows[-1]
        else:
            cash = next(row for row in rows if 'release' in row['actions'].values())
        assert cash['date'] in summary and '날짜별 가용 재원' in summary
        assert (f"가용 {cash['available_krw']:,}원 · 미지급 {cash['unreleased_krw']:,}원 · "
                f"총잔액 {cash['remaining_krw']:,}원") in summary
        assert f"{cash['cumulative_release_krw']:,} − {500_000_000-cash['remaining_krw']:,} = {cash['available_krw']:,}원" in summary
        if opener := next((button for button in app.button if button.label=='모형 설명 열기'), None):
            opener.click().run()
        assert any(button.label=='모형 설명 닫기' for button in app.button)
        figure = next(chart for chart in app.get('plotly_chart') if chart.key == 'cw_model_replay_budget')
        series = json.loads(figure.proto.spec)['data']
        assert series[0]['y'] == pytest.approx([row['remaining_krw']/1e6 for row in rows])
        assert series[1]['y'] == pytest.approx([row['available_krw']/1e6 for row in rows])
        table = next(table.value for table in app.dataframe if 'available_krw' in table.value)
        assert table.iloc[0]['latest_observation_date'] == '2025-12-30'
        chooser = next(widget for widget in app.selectbox if widget.label == '대응 시나리오')


def test_policy_concentration_keeps_absolute_and_reference_relative_values_distinct():
    evidence, _ = load_regional_iam()
    assert published_pair(evidence, 'ALL') == ('전국', 19.3, 17.7, -1.6, True)
    assert published_pair(evidence, 'SMA') == ('수도권', 0.0, -1.8, -1.8, False)
    assert published_pair(evidence, 'SMA', population_weighted=True) == ('수도권', 0.0, -2.0, -2.0, False)
def test_without_result_model_screen_shows_confirmed_scope_and_next_required_field():
    from portfolio_support import resources

    state = respond(None, 'NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘', resources(), today='2026-11-12')
    assert state['result'] is None
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                              'render(st.session_state["saved_state"])', default_timeout=20)
    app.session_state['saved_state'] = state
    app.run()
    assert not app.exception and app.selectbox[0].value == '현재 검토 조건'
    summary = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert '지금까지 확인한 조건' in summary and '계산 전에 확인할 내용' in summary and '시군구' in summary
    assert 'NOx 최소 감축량' in summary and '100 kg' in summary
    assert '분석 화면 결과' not in summary
