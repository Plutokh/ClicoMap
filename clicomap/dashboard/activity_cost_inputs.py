"""Editable physical stocks and prices, kept inside the advanced cost panel."""
from copy import deepcopy
import streamlit as st
from clicomap.planning.activity_costs import default_profile, region_defaults, NOTICE
from clicomap.data_access.population import population_context


def with_region(profile, region):
    profile = deepcopy(profile)
    context = population_context(region)
    if region not in profile['regions'] and context:
        profile['regions'][region] = region_defaults(context['total'])
    return profile


def inputs(config, draft):
    p = with_region(config.get('activity', st.session_state.get('pw_activity_saved', default_profile())), draft['region'])
    st.caption(NOTICE)
    st.caption('A/B에 같은 대상 수량과 단가를 적용합니다. 실행 비율·대상 범위·도입 일정은 각 정책을 따릅니다. '
               '장비 효율은 배출 효과에만 적용하며 설치 비용을 줄이지 않습니다.')
    row = p['regions'].get(draft['region'])
    if row is None:
        st.warning('선택 지역의 인구 자료가 없어 대상 수량을 채우지 못했습니다.')
        return p
    with st.expander('대상 수량·차량 가격·설비 단가 수정', expanded=False):
        ev_col, industry_col = st.columns(2)
        for column, group, stock_key, source_key, title, stock_label in (
            (ev_col, 'ev', 'vehicles', 'vehicle_source', '전기차 전환', '전환 검토 대상 내연기관 차량 (대)'),
            (industry_col, 'industry', 'sites', 'site_source', '산업 저감시설', '설치 검토 대상 사업장 (곳)')):
            with column:
                st.markdown(f'**{title}**')
                previous = row[stock_key]
                row[stock_key] = st.number_input(stock_label, 0., 1e8, value=float(previous), step=1.,
                                                key=f'pw_activity_{draft["region"]}_{stock_key}')
                if row[stock_key] != previous and not row[source_key].startswith('사용자 수정'):
                    row[source_key] = '사용자 수정 수량. 초기 참고: ' + row[source_key]
                st.caption(row[source_key])
                fields = ([('incremental_price', '차량당 추가 구입비 (백만원/대)', .01),
                           ('vehicles_per_charger', '충전기 1기당 차량 수 (대)', 1.),
                           ('charger_price', '충전기 설치 포함 단가 (백만원/기)', .1),
                           ('annual_operating', '차량당 연 추가 운영비 (백만원/대·년)', .1),
                           ('annual_savings', '차량당 연 운영·연료 절감액 (백만원/대·년)', .1)] if group == 'ev' else
                          [('units_per_site', '사업장당 설비 수 (대/곳)', 1.),
                           ('capacity_per_unit', '설비 1대의 처리용량', 10.),
                           ('price_per_capacity', '처리용량 1단위당 설비비 (백만원)', .01),
                           ('installation_pct', '설치 부대비 (설비비 대비 %)', 1.),
                           ('annual_om_pct', '연 유지비 (설치 포함 투자비 대비 %)', 1.),
                           ('annual_savings_per_unit', '설비당 연 절감액 (백만원/대·년)', .1)])
                if group == 'industry':
                    p[group]['equipment'] = st.text_input('설비 종류·모델', value=p[group]['equipment'], max_chars=200, key='pw_activity_equipment')
                    p[group]['capacity_unit'] = st.text_input('처리용량 단위', value=p[group]['capacity_unit'], max_chars=80, key='pw_activity_capacity_unit')
                for key, label, step in fields:
                    p[group][key] = st.number_input(label, .01 if key in ('vehicles_per_charger', 'capacity_per_unit') else 0.,
                        1e8, value=float(p[group][key]), step=step, key=f'pw_activity_{group}_{key}')
                p[group]['source'] = st.text_area(f'{title} 단가 출처·적용 조건', value=p[group]['source'], max_chars=4000,
                                                key=f'pw_activity_{group}_source')
        p['price_year'] = st.number_input('실행량 비용 가격 기준연도', 2000, 2100, value=p['price_year'], key='pw_activity_price_year')
        st.caption('차량 가격 차액 기본 20.56백만원은 2024 코나 두 모델의 판매가 비교 예시입니다. '
                   '차종·세금·잔존가치를 보정한 사회적 자원비용은 아닙니다. 보조금은 총비용에서 빼지 않습니다. '
                   '충전시설·산업시설 가격과 사업장 수는 예시이며, 운영비·절감액 기본 0은 제외 가정입니다.')
    return p
