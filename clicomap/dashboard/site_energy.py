"""Domestic field-energy evidence and explicitly conditional cost flow."""
from decimal import Decimal

import pandas as pd
import streamlit as st

from clicomap.data_access.site_energy import load_site_energy
from clicomap.planning.documents import dumps, fingerprint
from clicomap.planning.site_energy import assess, measurements, review_investments
from clicomap.reporting.site_energy import html_report, csv_report


def render():
    try:
        data = load_site_energy()
    except (OSError,ValueError,KeyError) as exc:
        st.warning('국내 현장 비용·운전 자료 확인 실패: '+str(exc))
        return
    case = data['case']
    measured = measurements(case)
    st.write('부산 감전동 277세대 · 월별 실측 성능과 신축 대안 비용')
    st.caption('2021년 운전 집계를2022년 연구보고서에서 확보했습니다. 급탕 제외, 계량기 리셋 구간 제외. 원시10분 자료·제외 구간은 미확보입니다.')
    st.write(f"전체 시스템 전력 {measured['totals']['system_electric_kwh']:,.0f} kWh · 합계 기준 COP {measured['annual_system_cop']:.3f}")
    st.caption(f"월별 COP 산술평균 {measured['arithmetic_mean_monthly_system_cop']:.3f}과 다릅니다. 히트펌프만의 COP {measured['annual_heat_pump_cop']:.3f}를 전체 시스템에 쓰면 보조 전력 {measured['totals']['auxiliary_electric_kwh']:,.0f} kWh가 빠집니다.")
    st.dataframe(pd.DataFrame(measured['rows'])[['month','produced_thermal_kwh','system_electric_kwh',
        'heat_pump_electric_kwh','system_cop']].rename(columns={'month':'월','produced_thermal_kwh':'생산열 kWh',
        'system_electric_kwh':'시스템 전력 kWh','heat_pump_electric_kwh':'히트펌프 전력 kWh','system_cop':'시스템 COP'}),
        hide_index=True,column_config={'시스템 COP':st.column_config.NumberColumn(format='%.3f')})
    st.info('비용 계산은 별도의 가구부하 추정 경계입니다. 실측408,620 kWh와 가구 추정179,265 kWh를 섞지 않습니다. 시공비는 운영업체 제공 보고값이고, 유지관리비·전력비는 연구자 가정·요금 산정치입니다.')
    st.caption('지열 시공비 보고21.785억원 · 전통 신축대안 추정15.21308억원. 기존 보일러 교체정책의 회피비용으로 자동 적용할 수 없습니다. 가격연도·VAT 일부 미확인, 현재 견적 아님.')
    years = st.number_input('조건부 비용 분석기간 (년)',min_value=1,max_value=30,value=30,key='se_years')
    discount = st.number_input('조건부 할인율 (%)',min_value=0.,max_value=100.,value=4.5,step=.1,key='se_discount')
    escalation = st.number_input('조건부 연간 비용변화율 (%)',min_value=-99.,max_value=100.,value=1.57,step=.1,key='se_escalation')
    pm = st.number_input('지열 에너지비 배수 (역사 요금 산정치 대비)',min_value=0.,max_value=10.,value=1.,step=.1,key='se_project_multiplier')
    bm = st.number_input('전통대안 에너지비 배수 (역사 요금 산정치 대비)',min_value=0.,max_value=10.,value=1.,step=.1,key='se_baseline_multiplier')
    indoor = st.checkbox('실내 기계실 장비 수명을30년에서10년으로 가정',key='se_indoor')
    st.caption('표4-1 수명30년과 본문의10년 교체 설명이 달라 별도로 비교합니다. 다른 설비도 수명마다 교체비가 발생합니다. 분석 마지막 연도 신규 교체·잔존가치·금융·세금은 제외합니다.')
    confirmed = st.checkbox('신축대안·가구부하 비용배분·과거 요금·유지관리 가정임을 확인했습니다',key='se_confirm')
    if confirmed:
        try:
            doc = assess(data,confirmed=True,years=int(years),
                         discount_rate=float(Decimal(str(discount))/100),
                         escalation_rate=float(Decimal(str(escalation))/100),project_energy_multiplier=pm,
                         baseline_energy_multiplier=bm,indoor_ten_years=indoor)
        except ValueError as exc:
            st.info(str(exc))
        else:
            projection = doc['projection']
            st.warning('조건부 LCC 결과입니다. 실제 실현 수익·정책 인과효과·건강편익이 아닙니다.')
            st.write(f"조건부 비용 현재가치 차액 (전통−지열): {projection['cost_benefit_pv_krw']:,.0f}원")
            st.caption('양수는 이 계산 범위의 지열 비용 우위, 음수는 비용 증가입니다. 소유자·입주자·공용부문 부담은 아직 분리하지 못했습니다.')
            cost_frame = pd.DataFrame(projection['comparison'])
            for column in cost_frame.columns:
                if column != 'year':
                    cost_frame[column] = cost_frame[column].map(lambda value:f'{value:,.0f}')
            st.dataframe(cost_frame.rename(columns={'year':'연차',
                'project_cost_pv_krw':'지열 비용 PV 원','baseline_cost_pv_krw':'전통 비용 PV 원',
                'benefit_pv_krw':'차액 PV 원','cumulative_benefit_pv_krw':'누적 차액 PV 원'}),hide_index=True)
            st.caption('실제 연간 O&M·실현 NPV·순 NOx·순 PM2.5·건강편익·원/kg·사회적 BCR은 미산출입니다.')
            st.caption('입력·결과 지문: '+fingerprint(doc))
            st.download_button('국내 현장 운전·비용 보고서 HTML',html_report(doc,data['sources']),
                               'site-energy-review.html','text/html',key='se_html')
            st.download_button('국내 현장 운전·비용 근거 CSV',csv_report(doc),
                               'site-energy-review.csv','text/csv',key='se_csv')
            st.download_button('국내 현장 운전·비용 입력·결과 JSON',dumps(doc),
                               'site-energy-review.json','application/json',key='se_json')
    with st.expander('추가 국내 투자사례10건·원문 불일치·미확보 자료'):
        rows = review_investments(data['review'])
        st.write('ESCO4건 · 산업 도입2건 · 회사 사업군4건을 확보했습니다. 회사 사업군은 개별 현장이 아닙니다.')
        st.dataframe(pd.DataFrame(rows),hide_index=True)
        st.caption('식품 압축기 전후차396.75와 원문절감397.75 toe/년을 함께 보존했습니다. ESCO TOE→kWh 환산기준·측정연도는 미확보입니다.')
        st.caption('세진 건조 전기화는 LNG74,378Nm³ 감소와 전력132,000kWh 증가를 함께 계산합니다. 원부자재 편익을 빼면 투자/에너지차액의 단순비율이 길어집니다. 미세먼지 감축량은 별도 미산출입니다.')
        for note in case['limitations']:
            st.caption(note)
        for source in data['sources'].values():
            st.markdown('['+source['title']+']('+source['url']+')')
        for gap in data['manifest']['unavailable']:
            st.caption('미확보: '+gap['item']+' · '+gap['reason'])
    from clicomap.dashboard.field_costs import render as render_field_costs
    render_field_costs()
    from clicomap.dashboard.field_settlements import render as render_field_settlements
    render_field_settlements()
