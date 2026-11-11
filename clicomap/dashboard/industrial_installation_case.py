"""Separate observed historical installation costs from model-based abatement estimates."""
import streamlit as st

from clicomap.planning.industrial_installation_reference import benchmark


POLLUTANTS = {'TSP': '총먼지(TSP)', 'SOx': '황산화물(SOx)', 'NOx': '질소산화물(NOx)', 'THC': '총탄화수소(THC)'}


def render(case):
    facility = st.selectbox('방지시설 종류', case['facilities'], format_func=lambda item: item['name'])
    first, second, third = st.columns(3)
    first.metric('비용·배출 매칭 표본', f"{facility['installations']:,}건")
    second.metric('건당 평균 총설치비', f"{facility['mean_installation_krw'] / 10_000:,.0f}만원",
                  help='방지시설과 IoT 설치비. 공공지원금과 민간 자부담을 포함한 당시 실적입니다.')
    third.metric('평균 처리용량', f"{facility['mean_capacity_m3_min']:,} m³/분")
    st.caption(f"전체 설치 {case['eligible_installations']:,}건 중 사업장·설비 종류·설치연도가 일치한 "
               f"{case['matched_installations']:,}건의 비용과 배출 자료를 연결했습니다.")
    rates = facility['tonnes_per_billion']
    values = ' · '.join(f'{POLLUTANTS[name]} {rate:g}t' for name, rate in rates.items())
    st.markdown(f'**총설치비 10억 원당 수명기간 감축 추정** · {values}')
    st.caption(f"설치 전후 배출구 농도 차이 × 처리용량 × 연 {case['assumed_days_per_year']}일·일 "
               f"{case['assumed_hours_per_day']}시간 가동 가정 × 평균 사용연수 {facility['lifetime_years']:g}년. "
               'PM2.5와 VOC 배출량은 입경·성분 자료가 있어야 각각 산정할 수 있습니다.')
    if 'lifetime_sample' in facility:
        st.caption(f"평균 사용연수를 산정한 교체 기록은 {facility['lifetime_sample']}건입니다.")
    estimate, source = st.columns(2)
    with estimate.popover('설치비·가동조건으로 환산'):
        st.caption('같은 종류의 설비를 같은 구성으로 도입하고, 시간당 감축이 일정하다고 가정한 참고 계산입니다. '
                   '총설치비에는 민간 자부담을 포함합니다. 공공지원 예산이나 운영비는 따로 확인하세요.')
        cost = st.number_input('총설치비 (백만원)', min_value=1.0, max_value=1e9, value=None, step=10.,
                               key='cw_industry_ref_cost', placeholder='금액 입력')
        hours = st.number_input('연간 가동시간', min_value=1, max_value=8760,
                                value=case['assumed_days_per_year'] * case['assumed_hours_per_day'],
                                key='cw_industry_ref_hours')
        years = st.number_input('평가기간 (년)', min_value=0.1, max_value=100., value=5., step=1.,
                                key='cw_industry_ref_years')
        if cost is not None:
            result = benchmark(case, facility, cost * 1_000_000, hours, years)
            shown = ' · '.join(f'{POLLUTANTS[name]} {value:,.2f}t' for name, value in result['tonnes'].items())
            st.markdown(f"**{result['years_used']:g}년 누적 참고 추정** · {shown}")
            st.caption(f"보고서 기준값 × 설치비 {cost / 1000:g}배 × 가동 {hours:,}/{result['reference_hours']:,}시간 "
                       f"× {result['years_used']:g}/{facility['lifetime_years']:g}년")
            if result['years_used'] < years:
                st.caption('한 번 설치한 설비의 평균 사용연수까지만 적용했습니다. 이후 교체는 별도입니다.')
    with source.popover('근거와 적용 범위'):
        st.write('한국환경연구원 기본연구 2025-19 · 표 4-11(설치비), 4-13(수명), 4-14(비용효과)')
        st.caption('현장 가동시간과 유지관리비, 주변 대기농도·건강 변화는 추가 자료가 필요합니다. '
                   '비용효과 표에 수치가 있는 대상 물질을 표시합니다. RTO의 SOx는 보고서 본문과 표가 일치하지 않아 추가 확인이 필요합니다.')
        st.link_button('한국환경연구원 보고서 열기', case['source'])
