"""Match a plant's investment scope without confusing reported and causal effects."""
from decimal import Decimal
import pandas as pd
import streamlit as st

from clicomap.data_access.field_costs import load_field_costs
from clicomap.planning.field_costs import assess
from clicomap.planning.documents import dumps,fingerprint
from clicomap.reporting.field_costs import html_report,csv_report

def _frame(rows,cols):
    f=pd.DataFrame(rows)[list(cols)]
    for c in f.columns:
        if pd.api.types.is_numeric_dtype(f[c]):
            def label(x):
                if pd.isna(x):return '미산출'
                if c=='year':return str(int(x))
                if c=='efficiency_point_change':return f'{100*x:.2f}%p'
                if c in ['before','after','relative_baseline_outlet_reduction']:return f'{x:.2%}'
                if 'krw_per_kg' in c:return f'{x:,.2f}'
                if 'krw' in c:return f'{x:,.0f}'
                return f'{x:,.3f}'
            f[c]=f[c].map(label)
        else:f[c]=f[c].map(lambda x:'미산출' if x is None else x)
    return f.rename(columns=cols)

def render():
    with st.expander('추가 수집 · 용인지사 같은 현장 투자와 연간 배출',expanded=False):
        try:data=load_field_costs()
        except (OSError,ValueError,KeyError) as exc:st.warning('현장 투자 근거 확인 실패: '+str(exc));return
        st.write('저녹스버너 교체2사업 · 2018~2022 지사 공개 실적')
        st.caption('설치보고액·허가89일 예상감축·사업장 연간 보고는 서로 다른 근거입니다. 같은 사업의 의무5/12 중복 등록을 제거했습니다. 투자 합계22.76504억원은 지급원장으로 검증한 금액이 아닙니다.')
        projects={p['id']:p for p in data['projects']['projects']}
        ids=st.multiselect('용인지사 투자사업',list(projects),default=list(projects),format_func=lambda k:projects[k]['label'],key='fc_projects')
        years=[r['year'] for r in data['site']['annual']]
        before=st.selectbox('보고 차이 이전 연도',years,index=1,key='fc_before')
        after=st.selectbox('보고 차이 이후 연도',years,index=2,key='fc_after')
        n=st.number_input('설치비 연간화 가정 기간 (년)',min_value=1,max_value=50,value=10,key='fc_years')
        r=st.number_input('설치비 연간화 가정 할인율 (%)',min_value=0.,max_value=100.,value=4.5,step=.1,key='fc_rate')
        timing=st.checkbox('2019·2020 명목 설치보고액을 공통0시점에 놓고 기간·할인율을 가정합니다',key='fc_timing')
        forecast=st.checkbox('89일 허가조건의 예상감축이 분석기간 지속된다고 가정합니다',key='fc_forecast')
        om={p:None for p in ids}
        if st.checkbox('미확보 증분 O&M에 사용자 가정 입력 (0도 가정)',key='fc_om_enabled'):
            st.caption('연료·인건비·측정·정비 등 포함 범위를 사용자 가정으로 입력합니다. 음수는 순절감 가정. 공개 단가계약 낙찰액을 자동 대입하지 않습니다.')
            for p in ids:om[p]=st.number_input(projects[p]['label']+' 증분 O&M 원/년',value=0.,step=1000000.,key='fc_om_'+p)
        custom=None
        if st.checkbox('호기별 기준 질량을 사용자 가정으로 비교',key='fc_mass_enabled'):
            groups={g['id']:g for p in ids for g in projects[p]['control_groups']}
            if groups:
                group=st.selectbox('효율 비교 호기군',list(groups),format_func=lambda k:groups[k]['label'],key='fc_group')
                basis=st.radio('사용자 기준 질량의 경계',['baseline_outlet','uncontrolled_inlet'],
                    format_func=lambda k:{'baseline_outlet':'이미 방지된 기존 후단','uncontrolled_inlet':'방지 전 유입'}[k],key='fc_basis')
                mass=st.number_input('가정 기준 NOx 질량 kg/년',min_value=0.,value=1000.,step=100.,key='fc_mass')
                mass_confirmed=st.checkbox('같은 호기·물질·가동조건의 기준 질량을 가정합니다',key='fc_mass_confirm')
                custom=dict(group_id=group,mass_basis=basis,mass_kg=mass,confirmed=mass_confirmed)
        if st.checkbox('연간보고·예상감축·설치보고·운영비 미확보 경계를 확인했습니다',key='fc_confirm'):
            try:doc=assess(data,ids,before_year=before,after_year=after,years=int(n),
                discount_rate=float(Decimal(str(r))/100),confirmed=True,forecast_confirmed=forecast,
                cost_timing_confirmed=timing,annual_incremental_om=om,control_scenario=custom)
            except ValueError as exc:st.info(str(exc))
            else:
                st.warning('연간 보고 차이는 정책 인과감축이 아닙니다. 조건부 원/kg은 허가 예상량이 분모이며 실제 비용효과가 아닙니다. PM2.5·실현NPV·전체 실제O&M은 미산출입니다.')
                st.dataframe(_frame(doc['trend']['series'],{'year':'연도','nox_t':'NOx t','sox_t':'SOx t','pm_unresolved_t':'원문 먼지PM t','pm25_t':'PM2.5 t','energy_display_tj':'총에너지 TJ'}),hide_index=True)
                st.caption('2021 이전 에너지 저장값은TOE, 이후TJ. 공식 환산코드·소수3자리 내림을 재현했습니다. 총에너지를 보일러별 연료로 간주하지 않습니다.')
                st.dataframe(_frame(doc['trend']['rows'],{'pollutant':'보고 물질','before_t':'이전 t','after_t':'이후 t','reported_difference_t':'보고 차이 t','causal_reduction_kg':'인과감축 kg'}),hide_index=True)
                st.write('선택 사업 설치보고액 합계 '+f"{doc['totals']['reported_distinct_capex_krw']:,.0f}원")
                st.dataframe(_frame(doc['project_rows'],{'project':'사업','reported_capex_krw':'보고 설치비 원','reported_forecast_t_year':'허가 예상 t/년','assumed_annualized_capex_krw':'가정 설치비 원/년','assumed_incremental_om_krw_year':'가정 증분O&M 원/년','forecast_capex_only_krw_per_kg':'예상분모 설치비만 원/kg','forecast_scenario_cost_krw_per_kg':'예상분모 시나리오 원/kg'}),hide_index=True)
                for gap in dict.fromkeys(g for row in doc['project_rows'] for g in row['missing']):st.caption('미확정: '+gap)
                st.dataframe(_frame(doc['controls'],{'label':'호기군','before':'이전 효율','after':'이후 효율','efficiency_point_change':'방지 전 기준 차이','relative_baseline_outlet_reduction':'기존 후단 대비 비율','observed_reduction_kg':'실측감축 kg'}),hide_index=True)
                if doc['custom_control']:
                    st.write('사용자 가정 질량 비교');st.json(doc['custom_control'])
                for contract in data['contracts']['contracts']:
                    st.caption(contract['title']+' · 낙찰표시 '+contract['award_amount_raw']+' · '+contract['amount_basis']+' · 연간 운영비 미산출')
                st.caption('입력·결과 지문: '+fingerprint(doc))
                st.download_button('용인지사 같은 현장 보고서 HTML',html_report(doc,data['sources']),'field-costs-review.html','text/html',key='fc_html')
                st.download_button('용인지사 같은 현장 근거 CSV',csv_report(doc),'field-costs-review.csv','text/csv',key='fc_csv')
                st.download_button('용인지사 같은 현장 입력·결과 JSON',dumps(doc),'field-costs-review.json','application/json',key='fc_json')
        with st.expander('같은 현장 자료·단가계약·미확보 확인'):
            for note in data['site']['limitations']+data['site']['confounders']+data['contracts']['limitations']:st.caption(note)
            for note in data['manifest']['unavailable']:st.caption('미확보: '+note)
            for s in data['sources'].values():st.markdown('['+s['title']+']('+s['source_page']+') · '+s['locator'])
