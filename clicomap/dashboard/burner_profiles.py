"""Measured boiler cohorts, household service and explicit auxiliary-power gap."""
from decimal import Decimal
import pandas as pd
import streamlit as st

from clicomap.data_access.burner_profiles import load_burner_profiles
from clicomap.data_access.combustion import load_combustion
from clicomap.data_access.power_actuals import load_power_actuals
from clicomap.data_access.power_boundary import load_power_boundary
from clicomap.data_access.site_energy import load_site_energy
from clicomap.planning.burner_profiles import assess_heating
from clicomap.planning.combustion import grid_catalog
from clicomap.planning.documents import dumps,fingerprint
from clicomap.reporting.burner_profiles import html_report,csv_report


def render():
    with st.expander('추가 개선 · 일반·콘덴싱 보일러의 국내 측정계수',expanded=False):
        try:
            data=load_burner_profiles();site=load_site_energy();combustion=load_combustion()
            power=load_power_boundary();actuals=load_power_actuals()
        except (OSError,ValueError,KeyError) as exc:
            st.warning('설비별 측정자료 확인 실패: '+str(exc));return
        st.write('감전동 가구 신축대안 · 일반형과 콘덴싱형을 같은 난방서비스로 비교')
        st.caption('가구부하 추정 기준입니다. 원문은 콘덴싱 효율92.3%를 적용했습니다. 유형을 바꿀 때 가스량도 효율비로 보정합니다. 효율1/η 보정과 측정군별 상수계수이며 검증된 부하·온도별 연소함수는 아닙니다.')
        st.info('국내 측정 연구의 보일러는70kW 이하 신제품3대씩을 실험실에서 연속 운전했습니다. 감전동의 실측 배출이 아닙니다. 원문의 용량100만kcal/h·277대 표기와 가정용 모델 설명이 충돌하므로 소형 대안 전용은 가정입니다.')
        profiles={p['id']:p for p in data['profiles']['profiles'] if p['family']=='household_boiler'}
        ids=st.multiselect('가정용 보일러 측정군',list(profiles),default=list(profiles),
                           format_func=lambda x:profiles[x]['label'],key='bh_profiles')
        efficiencies={}
        for pid in ids:
            value=st.number_input(('일반형 효율 (사용자 가정, %)' if pid=='kim21_gb' else
                '콘덴싱 효율 (원문 대안92.3%, 변경은 가정)'),min_value=1.,max_value=120.,
                value=85. if pid=='kim21_gb' else 92.3,step=.1,key='bh_eta_'+pid)
            efficiencies[pid]=float(Decimal(str(value))/100)
        hv=st.selectbox('보일러 비교 발열량 판본',['energy2017','energy2022'],
            format_func=lambda x:{'energy2017':'2017 기준 총43.1/순38.9 MJ/Nm³','energy2022':'2022-11-21 기준 총42.7/순38.5 MJ/Nm³'}[x],key='bh_hv')
        basis=st.radio('보일러 비교 가스·효율의 발열량 기준',['gross','net'],
            format_func=lambda x:{'gross':'총발열량','net':'순발열량'}[x],horizontal=True,key='bh_basis')
        aux=None
        if st.checkbox('미확보 가스보일러 보조전력에 사용자 가정을 입력합니다',key='bh_aux_enabled'):
            aux=st.number_input('가스보일러 펌프·제어 전력 kWh/년 (0도 가정)',min_value=0.,value=0.,step=1000.,key='bh_aux')
        st.caption('전력증감=가구 지열179,265−대안 냉방92,572−가스보일러 보조전력. 보조전력 미입력은 순감축 미산출입니다. 전체 설비 계량408,620kWh를 쓰지 않습니다.')
        grids=grid_catalog(power,actuals)
        gids=st.multiselect('보일러 비교 전력 시나리오',list(grids),
            default=['kei21_coal_0','kei21_lng_cc_6','komipo25_0'],format_func=lambda x:grids[x]['label'],key='bh_grid')
        ratio=st.number_input('보일러 비교 발전량→현장 공급비 (가정)',min_value=.01,max_value=1.,value=.94,step=.01,key='bh_ratio')
        thermal=st.checkbox('동일 가구 난방서비스와 가스 MJ·효율의 총/순 기준 일치를 가정합니다',key='bh_service')
        source=st.checkbox('신제품 연속운전 측정군과 원문 용량 충돌을 소형 가정용 대안에 전용한다고 가정합니다',key='bh_source')
        boundary=st.checkbox('가스 부피·발전원/연도·여과성 입자 범위를 대용 비교한다는 가정을 확인했습니다',key='bh_boundary')
        if st.checkbox('유형별 계수·효율·보조전력과 미산출 경계를 확인했습니다',key='bh_confirm'):
            try:
                doc=assess_heating(data,site,combustion,power,actuals,ids,gids,efficiencies=efficiencies,
                    heat_value_id=hv,energy_basis=basis,confirmed=True,source_transfer_confirmed=source,
                    thermal_service_confirmed=thermal,boundary_proxy_confirmed=boundary,
                    delivery_ratio=ratio,baseline_boiler_aux_kwh=aux)
            except ValueError as exc:st.info(str(exc))
            else:
                st.warning('조건부 측정군 전용 결과입니다. 양수는 순대체, 음수는 증가. PM2.5는 여과성 범위의 잠정 대용 비교이며 응축성·2차 생성·완전한 총PM2.5·건강편익은 미산출입니다.')
                st.caption('NOx의 LNB 적용 여부와 입자필터 적용 여부를 따로 기록했습니다. 측정 후단계수에는 방지효율을 다시 곱하지 않습니다.')
                cols={'boiler_profile':'보일러 측정군','grid':'발전원 대용','pollutant':'물질',
                    'onsite_outlet_replaced_kg':'후단대체 kg','upstream_change_kg':'상류 증감 kg',
                    'conditional_net_replaced_kg':'조건부 순대체 kg'}
                frame=pd.DataFrame(doc['rows'])[list(cols)]
                for key in list(cols)[3:]:frame[key]=frame[key].map(lambda x:'미산출' if pd.isna(x) else f'{x:,.5f}')
                st.dataframe(frame.rename(columns=cols),hide_index=True)
                for gap in dict.fromkeys(g for r in doc['rows'] for g in r['missing']):st.caption('미확정: '+gap)
                activity_frame=pd.DataFrame(doc['activities'])[['profile','thermal_efficiency','gas_mj','gas_nm3','historical_gas_charge_krw']]
                for key in ['gas_mj','gas_nm3']:
                    activity_frame[key]=activity_frame[key].map(lambda x:'미산출' if pd.isna(x) else f'{x:,.2f}')
                activity_frame['historical_gas_charge_krw']=activity_frame['historical_gas_charge_krw'].map(lambda x:'미산출' if pd.isna(x) else f'{x:,.0f}')
                activity_frame['thermal_efficiency']=activity_frame['thermal_efficiency'].map(lambda x:'미입력' if pd.isna(x) else f'{x:.1%}')
                st.dataframe(activity_frame.rename(columns={'profile':'유형','thermal_efficiency':'가정 효율','gas_mj':'동일난방 가스 MJ','gas_nm3':'동일난방 가스 Nm³','historical_gas_charge_krw':'과거 요금 가스비 성분 원/년'}),hide_index=True)
                st.caption('기존 CAPSS 주거용 일반계수 NOx3.7·PM2.5 0.03kg/천m³는 방지 전 인벤토리 값입니다. 측정 후단값과 동일한 물리량으로 간주하지 않습니다. 가스비 성분 외 실제 O&M·원/kg·실현NPV 미산출.')
                st.caption('입력·결과 지문: '+fingerprint(doc))
                sources={**data['sources'],**site['sources'],**combustion['sources'],**power['sources'],**actuals['sources']}
                st.download_button('보일러 유형 비교 보고서 HTML',html_report(doc,sources),'burner-review.html','text/html',key='bh_html')
                st.download_button('보일러 유형 비교 계산 CSV',csv_report(doc),'burner-review.csv','text/csv',key='bh_csv')
                st.download_button('보일러 유형 비교 입력·결과 JSON',dumps(doc),'burner-review.json','application/json',key='bh_json')
        with st.expander('측정군·후단 방지상태·응축성 자료 검토'):
            rows=[dict(profile=p['label'],pollutant=pol,coefficient=e['kg_per_1000m3'],apcd=e['apcd'],cohort=e['cohort'])
                  for p in data['profiles']['profiles'] for pol,e in p['endpoints'].items()]
            st.dataframe(pd.DataFrame(rows),hide_index=True)
            for note in data['context']['conflicts']+data['profiles']['limits']+data['particle_audit']['reasons']:st.caption(note)
            for s in data['sources'].values():st.markdown('['+s['title']+']('+s['url']+')')
            for note in data['manifest']['not_secured']:st.caption('미확보: '+note)
