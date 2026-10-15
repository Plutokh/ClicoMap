"""Compact inputs and transparent reference values for emergency planning."""
from .evidence_notes import caption as evidence_caption
from copy import deepcopy
import streamlit as st
from clicomap.planning.acute_health import default_profile, validate_profile, NOTE, RISK_SOURCE
from .planning_guidance import money_label


def render_inputs(draft):
    if draft.get('project_kind') != 'short_term':
        return
    with st.expander('단기 건강편익 · 대표 가정 조정', expanded=False):
        st.session_state.setdefault('pw_acute_enabled', 'acute_health' in draft)
        if not st.checkbox('단기 연구 대표값으로 건강편익 보기', key='pw_acute_enabled'):
            draft.pop('acute_health', None)
            st.session_state.pop('pw_acute_health', None)
            return
        p = deepcopy(draft.get('acute_health', default_profile()))
        from clicomap.data_access.population import population_context
        previous_region = st.session_state.get('pw_acute_region')
        if previous_region != draft['region']:
            current, previous = population_context(draft['region']), population_context(previous_region)
            old_value = st.session_state.get('pw_acute_population', p['population'])
            if current and (previous_region is None or (previous and old_value == previous['total'])):
                if previous_region is not None or 'acute_health' not in draft:
                    p['population'] = float(current['total'])
                    st.session_state['pw_acute_population'] = p['population']
            st.session_state['pw_acute_region'] = draft['region']
        evidence_caption('건강 위험은 국내 단기 연구 계수, 농도 환산은 예시 가정입니다. 장기 뇌졸중 편익과 합산하지 않습니다.')
        for key, label, high, step in [
            ('pm25_per_1000_tpy', '배출 1,000 t/년 상당 감축 시 PM2.5 감소 가정 (µg/m³)', 100., .1),
            ('population', '단기 건강평가 인구 · 전 연령 (명)', 1e8, 1000.),
            ('annual_deaths_per_100k', '연간 비사고 사망률 근사값 (10만 명당)', 100000., 10.),
            ('vsl_million_krw', '사망위험 감소 가치 대표값 (백만원/통계적 사망)', 1e6, 10.)]:
            widget = 'pw_acute_' + key
            st.session_state.setdefault(widget, float(p[key]))
            p[key] = st.number_input(label, min_value=0., max_value=high, step=step, key=widget)
        st.session_state.setdefault('pw_acute_note', p['note'])
        p['note'] = st.text_area('단기 편익 가정·출처 메모', key='pw_acute_note', max_chars=4000)
        evidence_caption(f'적용 위험비: PM2.5 10 µg/m³당 {p["rr_per_10"]:g} '
                   f'(계수 범위 {p["rr_low"]:g}~{p["rr_high"]:g}). 국내 연구 기본값은 1.0033, 1.0016~1.0050입니다. '
                   '당일·전일 평균, 종료 다음 날까지 계산합니다.')
        evidence_caption('전국 2024 외인 제외 조사망률 근사값 644.3/10만명/년. 지역·계절별 사망률과 사인 코드 차이는 미보정입니다.')
        st.link_button('국내 단기 연구 확인', RISK_SOURCE)
        draft['acute_health'] = p
        st.session_state['pw_acute_health'] = deepcopy(p)
        try:
            validate_profile(p)
        except ValueError as exc:
            st.warning(str(exc))


def render_results(calculation):
    result = calculation.get('acute_health_result')
    if result is None:
        return
    st.markdown('#### 단기 건강편익 · 연구 대표값')
    evidence_caption('농도 감소 가정을 전제로 한 참고 계산 · 실측 정책효과 아님')
    columns = st.columns(len(result['plans']))
    for column, row in zip(columns, result['plans']):
        with column:
            st.markdown('**' + row['plan'] + '안**')
            if row['status'] != 'complete':
                st.info(row['reason'])
                continue
            money = st.session_state.get('pw_outcome_view', '금액과 물리 단위') == '금액과 물리 단위'
            if money:
                st.metric('사망위험 감소의 금전 환산', money_label(row['benefit_million_krw']['central']))
            st.metric('회피 사망 기대값', f'{row["avoided_cases"]["central"]:.4f} 건')
            bounds = (f'{money_label(row["benefit_million_krw"]["low"])}~{money_label(row["benefit_million_krw"]["high"])}'
                      if money else f'{row["avoided_cases"]["low"]:.5f}~{row["avoided_cases"]["high"]:.5f} 건')
            evidence_caption(f'PM2.5 일평균 감소 가정 {row["mean_pm25_reduction"]:.3f} µg/m³ · 연구 계수만 바꾼 범위 {bounds}')
    evidence_caption('소수점 건수는 인구 전체의 통계적 기대값입니다. 실제로 특정 인원을 구했다는 뜻이 아닙니다.')
    with st.expander('단기 편익의 계산식·연구·한계'):
        st.write('일별 배출 감축 → 가정한 PM2.5 감소 → 당일·전일 평균 → 일별 기준 사망 기대값 × 위험 감소율 → 금전 환산')
        evidence_caption(result['profile']['note'])
        evidence_caption(result['baseline_note'])
        p = result['profile']
        evidence_caption(f'적용 위험비 {p["rr_per_10"]:g} / PM2.5 10 µg/m³ · '
                   f'환산 가정 {p["pm25_per_1000_tpy"]:g} µg/m³ / 배출 1,000 t/년 상당 · '
                   f'가치 대표값 {p["vsl_million_krw"]:,.3f} 백만원/통계적 사망')
        evidence_caption(f'전 연령 {result["profile"]["population"]:,.0f}명 · {result["profile"]["price_year"]}년 가격 · 종료 다음 날 {result["followup_end"]}까지 지연 효과 포함')
        st.write(NOTE)
        for index, url in enumerate(result['sources']):
            st.link_button(['단기 위험 연구', '기준 사망률 통계', '가치 대표값 연구'][index], url)
