"""Confirm reported completion costs, then optionally calculate explicit assumptions."""
from datetime import date
from decimal import Decimal

import pandas as pd
import streamlit as st

from clicomap.data_access.field_settlements import load_field_settlements
from clicomap.planning.field_settlements import assess
from clicomap.planning.documents import dumps, fingerprint
from clicomap.reporting.field_settlements import html_report, csv_report


def _frame(rows, columns):
    result = []
    for row in rows:
        out = {}
        for key,label in columns.items():
            v = row.get(key)
            if v is None:
                text = '미산출'
            elif type(v) in (int,float):
                text = str(int(v)) if key in ('year','days','burner_count','assumed_service_days','reference_year_days') else (f'{v:,.0f}' if 'krw' in key else f'{v:,.3f}')
            else:
                text = str(v)
            out[label] = text
        result.append(out)
    return pd.DataFrame(result, columns=list(columns.values()))


def render():
    with st.expander('추가 검증 · 용인 준공금액과 2024년 실적', expanded=False):
        try:
            data = load_field_settlements()
        except (OSError, ValueError, KeyError) as exc:
            st.warning('준공 근거 확인 실패: '+str(exc)); return
        c = next(r for r in data['records']['contracts'] if r['id']=='yongin_measure2022')
        st.write('측정용역 계약 21,260,632원 · 준공 18,774,723원')
        st.caption('2022-05-27~2023-03-31 계약·준공일 기준. 지급일자별 현금지급액·연간 운영비·버너별 증분비용은 미확보입니다. 낙찰 단가 1,822,160원과 합산하지 않습니다.')
        years = [r['year'] for r in data['records']['annual']]
        before = st.selectbox('추가 실적 이전 연도', years, index=4, key='fs_before')
        after = st.selectbox('추가 실적 이후 연도', years, index=6, key='fs_after')
        assumptions = None
        if st.checkbox('준공금액으로 연간비용 가정 비교', key='fs_scenario'):
            st.caption('측정 횟수·계절성·연간 반복 여부는 미확보입니다. 계약일·준공일을 수행기간으로 사용하는 것도 가정이며, 아래 환산은 실제 지출이 아닙니다.')
            start = st.date_input('가정 수행 시작일', date.fromisoformat(c['contract_start']), key='fs_start')
            end = st.date_input('가정 수행 종료일', date.fromisoformat(c['contract_end']), key='fs_end')
            reference = st.number_input('연간 환산 기준연도 (윤년 일수 반영)', min_value=1900, max_value=2100, value=2024, key='fs_reference')
            share = st.number_input('해당 기술에 귀속하는 비중 가정 (%)', min_value=0., max_value=100., value=100., step=5., key='fs_share')
            base = None
            if st.checkbox('같은 기술·서비스 범위의 기준안 연간비용 입력', key='fs_base_enabled'):
                base = st.number_input('기준안 연간비용 가정 원/년 (0도 가정)', min_value=0., value=0., step=1000000., key='fs_base')
            period = st.checkbox('준공금액이 위 수행기간 전체의 비용이라는 가정을 확인합니다', key='fs_period')
            uniform = st.checkbox('비용·서비스가 매일 균등하고 기준연도에도 지속된다고 가정합니다', key='fs_uniform')
            allocation = st.checkbox('귀속비중과 기준안 비용을 같은 기술·서비스 범위로 가정합니다', key='fs_allocation')
            assumptions = dict(service_start=start.isoformat(), service_end=end.isoformat(), reference_year=int(reference),
                attributed_share=float(Decimal(str(share))/100), counterfactual_annual_krw=base,
                period_confirmed=period, uniform_confirmed=uniform, allocation_confirmed=allocation)
        if st.checkbox('준공금액·지급액·연간비용과 먼지 입경의 차이를 확인했습니다', key='fs_confirm'):
            try:
                doc = assess(data, before_year=before, after_year=after, confirmed=True, cost_assumptions=assumptions)
            except ValueError as exc:
                st.info(str(exc))
            else:
                st.warning('연간 보고 차이는 정책 인과효과가 아닙니다. 실제 원/kg·전체 증분 O&M·PM2.5·건강편익은 미산출입니다.')
                st.dataframe(_frame(doc['comparison']['series'],{'year':'연도','nox_t':'NOx t','dust_t':'원문 먼지 t','dust_label':'원문 입경','total_air_reported_t':'원문 합계 t','pm25_t':'PM2.5 t','energy_display_tj':'총에너지 TJ'}),hide_index=True)
                st.caption('2023년부터 TSP·직접TJ 표시로 구조가 바뀌었습니다. 합계 공란을 0으로 채우거나 예전 내림식을 적용하지 않았습니다.')
                st.dataframe(_frame(doc['comparison']['differences'],{'pollutant':'물질','before_basis':'이전 경계','after_basis':'이후 경계','reported_difference_t':'보고 차이 t','status':'해석','causal_reduction_kg':'인과감축 kg'}),hide_index=True)
                st.write('공개 준공금액과 조건부 비용')
                st.dataframe(_frame([doc['cost']],{'reported_completion_krw':'준공금액 원','assumed_service_days':'가정 수행일수','assumed_gross_annual_cost_krw':'가정 연간비용 원','assumed_attributed_annual_cost_krw':'가정 귀속 연간비용 원','assumed_counterfactual_annual_cost_krw':'가정 기준안 원/년','assumed_incremental_annual_cost_krw':'가정 연간증분 원','actual_incremental_annual_om_krw':'실제 연간증분 원'}),hide_index=True)
                if assumptions is not None:
                    st.caption('양 끝 날짜 포함 · 기준연도 '+str(doc['cost']['reference_year_days'])+'일. 기준안 미입력은 미산출이며 음의 증분은 순절감 시나리오입니다.')
                    st.dataframe(_frame(doc['cost']['assumed_calendar_allocation'],{'year':'연도','days':'일수','assumed_period_cost_krw':'가정 기간배분 원','assumed_attributed_period_cost_krw':'가정 귀속배분 원'}),hide_index=True)
                st.caption('입력·결과 지문: '+fingerprint(doc))
                st.download_button('용인 준공·추가실적 보고서 HTML', html_report(doc), 'field-settlements-review.html','text/html',key='fs_html')
                st.download_button('용인 준공·추가실적 근거 CSV', csv_report(doc), 'field-settlements-review.csv','text/csv',key='fs_csv')
                st.download_button('용인 준공·추가실적 입력·결과 JSON', dumps(doc), 'field-settlements-review.json','application/json',key='fs_json')
        with st.expander('준공계약 6건·맥락 매칭·미확보'):
            st.dataframe(_frame(data['records']['contracts'],{'title':'계약','site_scope':'범위','completion_amount_krw':'준공금액 원','burner_count':'공고 버너 대수','yongin_allocated_installation_krw':'용인 배분 설치비 원','exclusion':'제외·미확보'}),hide_index=True)
            st.caption('측정용역은 같은 제목·지사·업체·종료일로 대조했습니다. 준공표에 공고번호가 없어 공통 계약ID 일치로 표시하지 않았습니다. 본사 추가분 버너24대와 품목1식은 다른 단위이며 용인2기 비용으로 균등 배분하지 않았습니다.')
            for note in data['records']['limitations']:
                st.caption(note)
            for s in data['sources'].values():
                st.markdown('['+s['title']+']('+s['source_page']+') · '+s['locator'])
