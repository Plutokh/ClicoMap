"""Additive power boundary and part-load evidence workflow."""
import pandas as pd
import streamlit as st

from clicomap.data_access.matched_cases import load_cases
from clicomap.data_access.power_boundary import load_power_boundary
from clicomap.planning.documents import dumps,fingerprint
from clicomap.planning.energy_profiles import compare_power,integrate_fuel,nara_curve_coverage
from clicomap.reporting.energy_profiles import html_report,csv_report


def _downloads(doc,sources,prefix):
    st.caption('입력·결과 지문: '+fingerprint(doc))
    st.download_button('전력·부하 보고서 HTML',html_report(doc,sources),'energy-profile.html','text/html',key=prefix+'_html')
    st.download_button('전력·부하 계산 CSV',csv_report(doc),'energy-profile.csv','text/csv',key=prefix+'_csv')
    st.download_button('전력·부하 입력·결과 JSON',dumps(doc),'energy-profile.json','application/json',key=prefix+'_json')


def render():
    with st.expander('추가 개선 · 전력 배출계수와 부분부하 운전',expanded=False):
        try:data=load_power_boundary();cases=load_cases()
        except (OSError,ValueError,KeyError) as exc:
            st.warning('전력·부하 자료 확인 실패: '+str(exc));return
        st.caption('2018 자료 기반 연구계수21개, 2025 발전소 실적, 제조사 연비곡선을 구분합니다. 전국 전력의 가중평균·한계계수는 미확보입니다.')
        power_tab,fuel_tab,actuals_tab,site_tab,combustion_tab,evidence_tab=st.tabs(['전력 포함 배출 비교','부분부하 연료 계산','발전사2025 실적','국내 현장 비용·운전','연소·전기화','원문·자료 부족'])
        with power_tab:
            st.write('계량 전력과 현장 대체량에 발전원별 상류 배출을 연결합니다.')
            selected=st.selectbox('전력 비교 사례',['','gangneung_2017','nara_2019_2023'],
                                  format_func=lambda x:{'':'사례를 선택하세요','gangneung_2017':'강릉 난방 43일','nara_2019_2023':'나라호 육상전력'}[x],key='ep_case')
            if selected:
                case=next(c for c in cases['cases'] if c['id']==selected)
                profiles={p['id']:p for p in data['power']['factors'] if not p['chp_allocation_unresolved']}
                ids=st.multiselect('발전원 대용 시나리오',list(profiles),
                                   default=['kei21_coal_0','kei21_lng_cc_6'],format_func=lambda x:profiles[x]['label'],key='ep_profiles')
                ratio=st.number_input('원문 발전량 → 현장 공급비 (사용자 가정)',min_value=.01,max_value=1.,value=.94,step=.01,key='ep_ratio')
                st.caption('원문 kg/MWh ÷1000 ÷공급비 = 소비단 kg/kWh. 소내·송배전·현장손실 경계를 이 비율로 맞춘다는 가정이며 실측 손실률은 아닙니다. CHP는 열 배분 미확정으로 제외합니다.')
                service=False;year=2023;eta=.9
                if selected=='gangneung_2017':
                    st.caption('온사이트 계수 NOx5.46·PM2.5 0.072kg/kL는 농기계·기타 고정설비 분류를 온실 경유 난방에 전용한 대용값입니다. 보일러 현장 배출계수는 미확보입니다.')
                    service=st.checkbox('강릉 두 구역군의 유효 난방서비스가 같다고 가정합니다',key='ep_service')
                else:
                    st.caption('NOx8.14g/kWh축은 Bunker A 기술파일 시험을 MGO 정박 부하에 전용한 대용값입니다. 연간 실제 부하별 NOx와 선박 PM2.5 계수는 미확보입니다.')
                    year=st.selectbox('나라호 비교 연도',[2019,2020,2021,2022,2023],index=4,key='ep_year')
                    eta=st.number_input('나라호 축→전기효율 (사용자 가정)',min_value=.01,max_value=1.,value=.9,step=.01,key='ep_eta')
                confirmed=st.checkbox('발전원 전용·공급비·현장 대용계수와 평가 경계를 확인했습니다',key='ep_confirm_'+selected)
                if confirmed:
                    try:
                        doc=compare_power(case,data,ids,delivery_ratio=ratio,confirmed=True,service_equivalent=service,year=year,generator_efficiency=eta)
                    except ValueError as exc:st.info(str(exc))
                    else:
                        doc['case_source_versions']=cases['versions']
                        st.warning('조건부 배출 질량 비교입니다. 음수는 배출 증가이며, 시나리오 간 차이는 통계적 신뢰구간이 아닙니다.')
                        st.dataframe(pd.DataFrame(doc['rows'])[['profile','pollutant','period','onsite_replaced_kg','upstream_kg','net_replaced_kg','consumption_kg_kwh','break_even_consumption_kg_kwh']].rename(columns={
                            'profile':'발전원 대용','pollutant':'물질','period':'기간','onsite_replaced_kg':'현장대체 kg','upstream_kg':'상류 kg','net_replaced_kg':'순대체 kg',
                            'consumption_kg_kwh':'대용 kg/kWh소비','break_even_consumption_kg_kwh':'손익분기 kg/kWh소비'}),hide_index=True)
                        st.caption('손익분기 소비단 계수보다 전력 배출계수가 작아야 조건부 순감축입니다. NOx와 1차 PM2.5는 각각 계산합니다. 농도·2차 생성·건강편익은 미산출입니다.')
                        _downloads(doc,{**cases['sources'],**data['sources']},'ep_power')
        with fuel_tab:
            st.write('부하가 변할 때 연비도 달라지는 계산입니다. 제조사 연비를 구간별 보간한 뒤 부하·가동시간과 곱해 합산합니다.')
            coverage=nara_curve_coverage(data['engine'])
            st.info(f"나라호130kW를 주발전기805kW·효율0.94에 대응시키면 부하 {coverage['load_fraction']:.1%}입니다. 제조사25~100% 범위 밖이므로 이 곡선으로 나라호 연간 연료량은 미산출입니다. 정박용 별도 발전기 매칭도 필요합니다.")
            enabled=st.checkbox('사용자 부하별 운전 시나리오 검토',key='ep_fuel_enabled')
            if enabled:
                st.caption('아래 기본값은 계산 예시용 사용자 가정입니다. 나라호 실제 시간별 운전표가 아닙니다. 정지·공회전·기동 구간과 보조기 연료는 별도 자료가 필요합니다.')
                frame=pd.DataFrame([dict(load_fraction=.5,hours=1.),dict(load_fraction=.75,hours=1.)])
                edited=st.data_editor(frame,num_rows='dynamic',hide_index=True,key='ep_segments',column_config={
                    'load_fraction':st.column_config.NumberColumn('축부하율 (0.25~1)',min_value=.25,max_value=1.,step=.05),
                    'hours':st.column_config.NumberColumn('가동시간 h',min_value=.01)})
                rated=st.number_input('시나리오 정격축출력 kW',min_value=1.,value=805.,key='ep_rated')
                efficiency=st.number_input('시나리오 축→전기효율',min_value=.01,max_value=1.,value=.94,key='ep_fuel_eta')
                density=st.number_input('시나리오 연료밀도 kg/L',min_value=.01,value=.8504,format='%.4f',key='ep_density')
                price=st.number_input('시나리오 연료단가 KRW/L',min_value=0.,value=1558.,key='ep_price')
                if st.checkbox('운전표·단가·기종 전용은 사용자 가정임을 확인했습니다',key='ep_fuel_confirm'):
                    try:doc=integrate_fuel(data['engine'],edited.to_dict('records'),rated_shaft_kw=rated,efficiency=efficiency,fuel_density_kg_l=density,fuel_price_krw_l=price,confirmed=True)
                    except (ValueError,KeyError) as exc:st.info(str(exc))
                    else:
                        doc['source_versions']=data['versions']
                        st.dataframe(pd.DataFrame(doc['rows']).rename(columns={'hours':'시간 h','load_fraction':'부하율','sfoc_g_shaft_kwh':'연비 g/kWh축','shaft_kwh':'kWh축','electric_kwh':'kWh전기','fuel_kg':'연료 kg','fuel_l':'연료 L','fuel_cost_krw':'연료비 KRW'}),hide_index=True)
                        st.write(f"시나리오 연료 {doc['totals']['fuel_kg']:,.2f}kg · 정격연비 상수 계산보다 {doc['additional_fuel_vs_constant_kg']:,.2f}kg 증가")
                        st.caption('NOx·PM2.5 부하곡선 미확보. 연료량 곡선을 배출곡선으로 대신 쓰지 않습니다. +5% 연비 보증은 원문100% 부하에만 해당합니다.')
                        _downloads(doc,data['sources'],'ep_fuel')
        with actuals_tab:
            from clicomap.dashboard.power_actuals import render as render_actuals
            render_actuals()
        with site_tab:
            from clicomap.dashboard.site_energy import render as render_site_energy
            render_site_energy()
        with combustion_tab:
            from clicomap.dashboard.combustion import render as render_combustion
            render_combustion()
        with evidence_tab:
            st.write('계수와 기준성능 확보, 현장 운전·정산자료는 추가 필요')
            for note in data['power']['limitations']:st.caption(note)
            inventory=data['inventory']
            st.write(f"CAPSS2023 {inventory['records']:,}행·중복키 {inventory['duplicate_keys']}건. 정유·지역난방 포함 여부를 확인했으며 발전량 분모 연결은 미완료입니다.")
            for note in inventory['limitations']:st.caption(note)
            st.dataframe(pd.DataFrame(data['power']['factors'])[['label','nox_kg_mwh','pm25_kg_mwh','status','locator']].rename(columns={'label':'발전원·준공시기','nox_kg_mwh':'NOx kg/MWh발전','pm25_kg_mwh':'PM2.5 kg/MWh발전','status':'자료 구분','locator':'위치'}),hide_index=True)
            st.dataframe(pd.DataFrame(data['engine']['points']),hide_index=True)
            for r in data['sources'].values():st.markdown('['+r['id']+']('+r['url']+') · '+r['hosting'])
            for r in data['manifest']['unavailable']:st.caption('미확보: '+r['reason'])
