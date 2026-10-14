"""Small editable scalar panels for clearly labelled reference assumptions."""
from .evidence_notes import caption as evidence_caption
from copy import deepcopy
import streamlit as st

from clicomap.planning.representative import default_profile, default_cost_profile, NOTICE


@st.cache_data(show_spinner=False)
def defaults():
    return default_profile()


def impact_inputs(profile, region=None):
    p = deepcopy(profile)
    from .observed_reference import with_observed_reference
    reference = p.get('reference_pm25_context', {})
    if reference.get('mode') == 'observed' and reference.get('region') != region:
        updated = with_observed_reference(p, region)
        if updated.get('reference_pm25_context', {}).get('region') == region:
            p = updated
        else:
            p.pop('reference_pm25_context', None)
        st.session_state['pw_rep_reference_pm25'] = float(p['reference_pm25'])
    from clicomap.data_access.population import with_regional_population
    context = p.get('population_context', {})
    if context.get('mode') == 'regional' and context.get('region') != region:
        p = with_regional_population(p, region)
        st.session_state['pw_rep_population'] = float(p['population'])
        context = p.get('population_context', {})
    st.info(NOTICE)
    evidence_caption('시나리오의 계산된 배출 변화로 농도·노출을 산정합니다. 연간 건강·편익은 장기 계획에서만 계산합니다.')
    labels = [('reference_pm25', '기준 PM2.5 가정 (µg/m³)', 0., 500., .1),
              ('emission_scale_tpy', '농도 반응의 참고 배출규모 (t/년)', 1., 1e8, 100.),
              ('full_reduction_pm25', '참고 배출규모 감축 시 PM2.5 감소 가정 (µg/m³)', 0., 100., .1),
              ('population', '평가 인구 · 65세 이상 (명)', 0., 1e8, 1000.),
              ('beta', '건강 반응계수 β (1/µg/m³)', 0., 1., .0001),
              ('baseline_rate', '65세 이상 뇌졸중 사망률 (10만명당/년)', 0., 100000., .1),
              ('vsl', '통계적 사망 1건의 가치 (백만원)', 0., 1e9, 1.)]
    for field, label, low, high, step in labels:
        p[field] = st.number_input(label, low, high, value=float(p[field]), step=step,
                                   format='%.6f' if field == 'beta' else '%.2f', key=f'pw_rep_{field}')
    p['price_year'] = st.number_input('건강편익 가격 기준연도', 2000, 2100, value=p['price_year'], key='pw_rep_price_year')
    reference = p.get('reference_pm25_context', {})
    if reference and p['reference_pm25'] != reference['mean']:
        reference['mode'] = 'manual'
    if reference:
        evidence_caption(f'기준농도 출처: {reference["year"]}년 {reference["region"]} 유효 실측 '
                   f'{reference["valid_days"]}/{reference["expected_days"]}일. '
                   + ('직접 수정값을 사용합니다.' if reference['mode']=='manual' else '과거 관측 참고값이며 미래 예측·정책 미시행 반사실이 아닙니다.'))
    if st.button('선택 지역의 최근 유효 연평균 관측 적용', key='pw_reference_restore'):
        updated = with_observed_reference(p, region)
        if updated.get('reference_pm25_context', {}).get('region') == region:
            updated['reference_pm25_context']['mode'] = 'observed'
            st.session_state['pw_population_pending'] = updated
            st.rerun()
        else:
            st.info('관측률 75% 이상인 연도가 없어 값을 바꾸지 않았습니다.')
    if context and p['population'] != context['age65']:
        p['population_context']['mode'] = 'manual'
    if context:
        evidence_caption(f'인구 출처: {context["source"]} · {context["reference_date"]}. 직접 수정한 인구는 자동으로 덮어쓰지 않습니다.')
    else:
        evidence_caption('이 계획의 인구는 직접 입력 또는 표준인구 가정입니다.')
    if st.button('선택 지역 인구 다시 적용', key='pw_population_restore'):
        updated = with_regional_population(p, region)
        st.session_state['pw_population_pending'] = updated
        st.rerun()
    evidence_caption('농도 반응은 검증되지 않은 참고 가정입니다. 기준농도는 출처에 따라 과거 실측 또는 직접 입력값입니다. 인구 밀도는 총인구÷경계 면적으로 표시하며 건강편익에 다시 곱하지 않습니다.')
    with st.expander('기본값 출처·계산식'):
        st.write('농도 변화 = 평균 배출률 변화(t/년) ÷ 참고 배출규모 × 농도 반응 가정. 기본은 1000t/년 감소당 1 µg/m³ 감소입니다. 선택 지역의 직접 배출만 적용합니다.')
        st.write('건강효과 = 평가 인구 × 기저 사망률 ÷ 100,000 × (1 − exp(β × 농도 변화)). 65세 이상 뇌졸중 사망 한 항목만 평가합니다.')
        st.markdown('[국내 역학연구](https://doi.org/10.4178/epih.e2025028) · [국내 VSL 참고연구](https://doi.org/10.5620/eht.e2017020)')
        evidence_caption(p['baseline_source'])
        evidence_caption(p['value_source'])
    if p['full_reduction_pm25'] > p['reference_pm25']:
        st.error('전량 감축 농도 반응은 기준농도 이하로 설정해 주세요.')
    return p


def cost_inputs(config):
    p = deepcopy(config.get('representative', st.session_state.get('pw_cost_reference', default_cost_profile())))
    evidence_caption('시나리오 계산 후 선택 지역의 감축량에 참고 단가를 곱합니다. 사업별 견적이나 학습한 단가가 아닙니다.')
    for field, label in [('investment_per_tpy', '연간 감축능력 1t당 초기 투자비 (백만원)'),
                          ('operating_per_tonne', '감축 1t당 운영비 (백만원)'),
                          ('savings_per_tonne', '감축 1t당 비건강 절감액 (백만원)'),
                          ('disruption_per_tonne', '감축 1t당 중단손실 (백만원)')]:
        p[field] = st.number_input(label, 0., 1e8, value=float(p[field]), step=.1, key='pw_rep_cost_' + field)
    p['price_year'] = st.number_input('비용 가격 기준연도', 2000, 2100, value=p['price_year'], key='pw_rep_cost_year')
    evidence_caption('장기: 최대 연간 감축량으로 투자비, 평균 연간 감축량으로 반복비용 산정. 단기: 기간 감축량으로 반복비용만 산정하며 신규 설비투자는 제외합니다.')
    evidence_caption('절감액·손실의 기본 0은 해당 항목을 제외하는 가정입니다. 부분 입력한 대안 총액은 우선 적용하며 비어 있는 항목만 자동 산정합니다.')
    return p
