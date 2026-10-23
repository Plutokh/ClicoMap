"""Latest annual plant records and honest endpoint-specific comparisons."""
import pandas as pd
import streamlit as st

from clicomap.data_access.matched_cases import load_cases
from clicomap.data_access.power_actuals import load_power_actuals
from clicomap.planning.documents import dumps,fingerprint
from clicomap.planning.power_actuals import assess
from clicomap.reporting.power_actuals import html_report,csv_report


def render():
    try:data=load_power_actuals();cases=load_cases()
    except (OSError,ValueError,KeyError) as exc:
        st.warning('최신 발전소 실적 근거 확인 실패: '+str(exc));return
    st.write('2025년 발전소별 공개 실적과 조건부 전용 비교')
    st.caption('2026-06-12 공개된 발전소10곳의 연간 기록입니다. NOx 원단위는9곳에 있으며 발전소 PM2.5 계수는 미확보입니다. 전국 계통·한계계수는 아닙니다.')
    selected=st.selectbox('2025 실적을 전용할 현장 사례',['','gangneung_2017','nara_2019_2023'],key='pa_case',
                          format_func=lambda x:{'':'사례를 선택하세요','gangneung_2017':'강릉 난방43일 (2017)','nara_2019_2023':'나라호 육상전력 (2019~2023)'}[x])
    if selected:
        case=next(c for c in cases['cases'] if c['id']==selected)
        plants={r['id']:r for r in data['plants']['records'] if not r['boundary_review_required']}
        ids=st.multiselect('2025 공개 발전소 대용',list(plants),default=['komipo25_0','komipo25_6'],
                           format_func=lambda x:plants[x]['name'],key='pa_plants')
        ratio=st.number_input('2025 원단위의 발전량 → 현장 공급비 (가정)',min_value=.01,max_value=1.,value=.94,step=.01,key='pa_ratio')
        st.caption('톤/GWh = kg/MWh. 소비단 kg/kWh는 원문값÷1000÷공급비입니다. 소내·송배전·현장 손실 경계를 맞춘다는 가정이며 실측 손실률은 아닙니다. 전사 합계·전력/열 배분 검토 대상은 제외합니다.')
        year=2023;eta=.9;service=False
        if selected=='gangneung_2017':
            st.caption('경유 NOx5.46kg/kL는 농기계·기타 고정설비 분류의 대용값입니다. 보일러 현장계수는 미확보입니다.')
            service=st.checkbox('2017 강릉 두 구역군의 동일 유효 난방서비스를 가정합니다',key='pa_service')
        else:
            st.caption('선박 NOx8.14g/kWh축 기술파일을 실제 MGO 정박 부하에 전용합니다. 부하별 현장계수는 미확보입니다.')
            year=st.selectbox('최신 원단위를 전용할 나라호 활동연도',[2019,2020,2021,2022,2023],index=4,key='pa_year')
            eta=st.number_input('최신 비교의 축→전기효율 (가정)',min_value=.01,max_value=1.,value=.9,step=.01,key='pa_eta')
        transfer=st.checkbox('2025년 발전사 원단위를 다른 연도의 현장 활동량에 전용합니다',key='pa_transfer_'+selected)
        confirmed=st.checkbox('지역·발전원 전용·공급비·현장 대용계수의 한계를 확인했습니다',key='pa_confirm_'+selected)
        if confirmed:
            try:doc=assess(case,data,ids,case_versions=cases['versions'],delivery_ratio=ratio,confirmed=True,
                           year_transfer_confirmed=transfer,service_equivalent=service,year=year,generator_efficiency=eta)
            except ValueError as exc:st.info(str(exc))
            else:
                st.warning('NOx는 조건부로 계산합니다. PM2.5는 별도 미산출이며, 공개 총먼지(TSP)를 PM2.5로 대체하지 않습니다.')
                frame=pd.DataFrame(doc['rows'])[['plant','pollutant','activity_year','factor_year','onsite_replaced_kg','upstream_kg','net_replaced_kg','source_rounding_net_bounds_kg']].astype(object)
                for column in ('onsite_replaced_kg','upstream_kg','net_replaced_kg'):
                    frame[column]=frame[column].map(lambda v:'미산출' if pd.isna(v) else f'{v:,.3f}')
                frame['source_rounding_net_bounds_kg']=frame['source_rounding_net_bounds_kg'].map(lambda v:'미산출' if v is None else f'{v[0]:.6g} ~ {v[1]:.6g}')
                st.dataframe(frame.where(pd.notna(frame),'미산출').rename(columns={'plant':'발전소 대용','pollutant':'물질','activity_year':'활동연도','factor_year':'계수연도',
                    'onsite_replaced_kg':'현장대체 kg','upstream_kg':'상류 kg','net_replaced_kg':'순대체 kg','source_rounding_net_bounds_kg':'반올림만의 순대체 경계 kg'}),hide_index=True)
                st.caption(doc['rounding_interpretation'])
                st.caption('입력·결과 지문: '+fingerprint(doc))
                sources={**cases['sources'],**data['sources']}
                st.download_button('2025 전력 비교 보고서 HTML',html_report(doc,sources),'power-actuals-2025.html','text/html',key='pa_html')
                st.download_button('2025 전력 비교 근거 CSV',csv_report(doc),'power-actuals-2025.csv','text/csv',key='pa_csv')
                st.download_button('2025 전력 비교 입력·결과 JSON',dumps(doc),'power-actuals-2025.json','application/json',key='pa_json')
    with st.expander('2025 원문 실적·공란·계획 비용 검토'):
        rows=[]
        for r in data['plants']['records']:
            rows.append({'발전소·범위':r['name'],'구분':r['scope'],'NOx 톤':r['NOx']['mass_tonnes']['value'],
                         'NOx 톤/GWh':r['NOx']['intensity_tonnes_gwh']['value'],'NOx 원문':r['NOx']['intensity_tonnes_gwh']['raw'],
                         'TSP 톤':r['TSP']['mass_tonnes']['value'],'PM2.5 계수':r['pm25_kg_mwh'],'배분·경계':r['boundary_note']})
        frame=pd.DataFrame(rows).astype(object)
        # A column containing floats and a missing-value label triggers Arrow
        # recovery on every rerun. Format the displayed numeric columns first.
        for column in ('NOx 톤','NOx 톤/GWh','TSP 톤','PM2.5 계수'):
            frame[column]=frame[column].map(lambda value:'미확보' if pd.isna(value) else f'{value:,.6g}')
        st.dataframe(frame.where(pd.notna(frame),'미확보'),hide_index=True)
        for note in data['plants']['limitations']:st.caption(note)
        st.write('계획 비용은 실제 정산과 구분합니다')
        for r in data['costs']['records']:
            st.write(r['name']+' · '+r['evidence_type'])
            st.write(f"계획 총사업비 {r['planned_total_krw']:,.0f}원 · 실제 설치 정산·연간 운영비·감축 실적은 미확보")
            for note in r['limitations']:st.caption(note)
        for r in data['sources'].values():st.markdown('['+r['title']+']('+r['source_page']+')')
