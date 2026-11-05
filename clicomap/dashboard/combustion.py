"""Confirm boundaries before exposing stationary-emissions report downloads."""
from decimal import Decimal
import pandas as pd
import streamlit as st

from clicomap.data_access.combustion import load_combustion
from clicomap.data_access.power_actuals import load_power_actuals
from clicomap.data_access.power_boundary import load_power_boundary
from clicomap.data_access.site_energy import load_site_energy
from clicomap.planning.combustion import assess,grid_catalog
from clicomap.planning.documents import dumps,fingerprint
from clicomap.reporting.combustion import html_report,csv_report


def render():
    try:
        data=load_combustion();site=load_site_energy();power=load_power_boundary();actuals=load_power_actuals()
    except (OSError,ValueError,KeyError) as exc:
        st.warning('연소·전기화 자료 확인 실패: '+str(exc));return
    labels={'cp_heat_recovery':'광주 씨피코리아 열회수','sejin_ir_drying':'부산 세진이앤드티 건조 전기화',
            'gamjeon_geothermal_2021':'부산 감전동 지열 · 가구 대안 추정'}
    cid=st.selectbox('연소·전기화 비교 사례',list(labels),format_func=labels.get,key='cb_case')
    st.caption('최신 공개 CAPSS 편람VII를 재사용했습니다. 발행2025는 계수의 측정연도가 아닙니다. 고정 계수×활동량의 선형 질량 계산이며 부하별 연소·2차 생성 모델은 미확보입니다.')
    if cid=='cp_heat_recovery':
        st.write('LNG 보고3,534,740Nm³/년 × 절감 가정2% = 70,694.8Nm³/년. 전후 실측 감축량이 아닙니다.')
    elif cid=='sejin_ir_drying':
        st.write('LNG 대체 보고74,378Nm³/년 · 전력60,000→192,000kWh/년 (132,000 증가). 직접가열 건조의 공정로 분류는 가정입니다.')
    else:
        st.write('가구 대안 추정 LNG1,320,772MJ/년 · 전력179,265−92,572=86,693kWh 증가. 전체 실측408,620kWh와 다른 경계입니다.')
    classification=st.checkbox('실제 설비 미확인 부분을 해당 CAPSS 보일러·공정로 분류로 전용한다고 가정합니다',key='cb_class')
    volume=st.checkbox('CAPSS 천m³와 사례 Nm³의 온도·압력 기준을 맞춘다고 가정합니다',key='cb_volume')
    service=False;hv=None;basis=None;aux=None
    if cid=='gamjeon_geothermal_2021':
        hv=st.selectbox('도시가스 발열량 판본 (현장 공급 분석값 아님)',
            [None,'energy2017','energy2022'],format_func=lambda x:{None:'선택 전: MJ→Nm³ 미환산',
                'energy2017':'2017 기준: 총43.1 / 순38.9 MJ/Nm³',
                'energy2022':'2022-11-21 기준: 총42.7 / 순38.5 MJ/Nm³'}[x],key='cb_hv')
        if hv:
            basis=st.radio('원문 MJ를 다음 발열량 기준으로 가정', ['gross','net'],
                           format_func=lambda x:{'gross':'총발열량','net':'순발열량'}[x],horizontal=True,key='cb_basis')
        st.caption('원문은 MJ 총/순 기준을 명확히 주지 않습니다. 선택은 연구자 대안을 환산하기 위한 가정이며 실제 가스 소비 관측이 아닙니다.')
        service=st.checkbox('가구 냉난방의 전통 신축대안과 지열이 같은 서비스를 제공한다고 가정합니다',key='cb_service')
    elif cid=='cp_heat_recovery':
        if st.checkbox('미확보 열회수 부대 전력 증감에 사용자 가정을 입력합니다',key='cb_aux_enabled'):
            aux=st.number_input('열회수 전력 증감 kWh/년 (후−전, 0도 가정)',value=0.,key='cb_aux')
    controls={}
    for pollutant,key in [('NOx','nox'),('PM2.5','pm')]:
        value=None
        if st.checkbox(pollutant+' 방지효율을 사용자 가정으로 입력합니다',key='cb_'+key+'_enabled'):
            percent=st.number_input(pollutant+' 방지효율 (%)',min_value=0.,max_value=100.,value=0.,step=1.,key='cb_'+key)
            value=float(Decimal(str(percent))/100)
        controls[pollutant]=value
    st.caption('미입력 효율을0으로 채우지 않습니다. 효율0%도 명시적 가정입니다. 저녹스 버너·연식·용량·기동별 현장 계수는 아직 없습니다.')
    from clicomap.dashboard.joint_stationary import controls as joint_controls
    extra_controls,particle_boundary=joint_controls()
    catalog=grid_catalog(power,actuals)
    pids=st.multiselect('전력 상류 배출 시나리오',list(catalog),
        default=['kei21_coal_0','kei21_lng_cc_6'],format_func=lambda x:catalog[x]['label'],key='cb_grid')
    st.caption('기본은8종 계수가 같은 표에 있는2018 연구 시나리오입니다. 최신2025 발전사 실적도 선택할 수 있으며, 공개되지 않은 물질은 과거 계수로 채우지 않습니다.')
    transfer=st.checkbox('발전원·연도의 전용은 대용 시나리오이며 전국 평균·한계계수가 아님을 확인합니다',key='cb_transfer')
    ratio=st.number_input('연소 비교 발전량→현장 공급비 (사용자 가정)',min_value=.01,max_value=1.,value=.94,step=.01,key='cb_ratio')
    if st.checkbox('공개 보고·대용계수·사용자 가정과 미산출 경계를 확인했습니다',key='cb_confirm'):
        try:
            doc=assess(cid,data,site,power,actuals,pids,confirmed=True,
                classification_confirmed=classification,volume_basis_confirmed=volume,service_equivalent=service,
                grid_transfer_confirmed=transfer,control_efficiencies=controls,heat_value_id=hv,
                gas_energy_basis=basis,delivery_ratio=ratio,cp_auxiliary_delta_kwh=aux)
        except ValueError as exc:st.info(str(exc))
        else:
            st.warning('조건부 질량 비교입니다. 양수는 순감축, 음수는 증가. 방지 전 잠재대체를 배출구 감축량으로 해석하지 않습니다.')
            from clicomap.dashboard.joint_stationary import render as render_joint
            joint_bounds=render_joint(data,site,power,actuals,doc,extra_controls,particle_boundary)
            st.subheader('기존 NOx·PM2.5 상세 계산')
            cols={'profile':'발전원 대용','pollutant':'물질','uncontrolled_potential_replaced_kg':'방지 전 잠재 kg',
                'conditional_outlet_replaced_kg':'조건부 배출구 kg','upstream_change_kg':'상류 증감 kg',
                'conditional_net_replaced_kg':'조건부 순감축 kg'}
            frame=pd.DataFrame(doc['rows'])[list(cols)]
            for key in list(cols)[2:]:
                frame[key]=frame[key].map(lambda v:'미산출' if pd.isna(v) else f'{v:,.4f}')
            st.dataframe(frame.rename(columns=cols),hide_index=True)
            for gap in dict.fromkeys(g for r in doc['rows'] for g in r['missing']):st.caption('미확정: '+gap)
            cost=doc['activity']['investment_review']
            if cost:
                st.write(f"같은 사례 투자 보고 {cost['investment_krw']:,.0f}원 · 에너지차액 식 재계산 {cost['formula_energy_saving_krw_year']:,.0f}원/년")
                st.caption('전후 원계량·지급원장·전체 O&M 미확보. 세진 원부자재 편익은 에너지 차액과 분리합니다. 씨피코리아 부대전력 가정은 배출 비교에만 적용되며 원문 에너지비를 다시 확정하지 않습니다.')
            st.caption('실제 전체 O&M·실현 NPV·원/kg·농도·건강편익 미산출. 최신2025 발전사 PM2.5는 공란으로 남기고2018 연구값과 합성하지 않습니다.')
            st.caption('입력·결과 지문: '+fingerprint(doc))
            sources={**data['sources'],**site['sources'],**power['sources'],**actuals['sources']}
            st.download_button('연소·전기화 보고서 HTML',html_report(doc,sources),'combustion-review.html','text/html',key='cb_html')
            st.download_button('연소·전기화 계산 CSV',csv_report(doc),'combustion-review.csv','text/csv',key='cb_csv')
            st.download_button('연소·전기화 입력·결과 JSON',dumps(doc),'combustion-review.json','application/json',key='cb_json')
            with st.expander('통합평가 공동 원장 · 다른 물질과 공통 비용'):
                from clicomap.planning.integrated_physical import assess_combustion_joint,matrix_rows
                joint=joint_bounds['native_joint'] if joint_bounds is not None else assess_combustion_joint(data,site,power,actuals,doc['inputs'])
                st.caption('단위 t/사례기간. 현장 대체량에서 전력 상류 증감을 차감합니다. 빈칸은 미평가 또는 필수 자료 부족입니다.')
                st.dataframe(matrix_rows(joint),hide_index=True,width='stretch')
                st.caption(joint['costs']['basis'])
                stages=dict(emissions='배출',concentration='농도',exposure='노출',health='건강',welfare='후생·비용')
                st.dataframe([dict(단계=stages[s['stage']],상태='부분 계산' if s['status']=='partial' else '미연결',필요_근거=s['reason']) for s in joint['stages']],hide_index=True,width='stretch')
                st.download_button('원래 물리모형과 공동 원장 저장',dumps(joint),'integrated-physical-case.json','application/json',key='cb_joint_json')
    with st.expander('연소 계수·다른 정책 단위감축량·미확보 근거'):
        st.dataframe(pd.DataFrame(data['catalog']['factors'])[['label','nox','pm25','coefficient_unit','controlled','locator']],hide_index=True)
        p=data['catalog']['boiler_program_reference']
        st.caption('가정용 친환경 보일러 지원: 공식 정책 단위 NOx감축량3.6kg/대·년 (2017 연구 기준). 실제 지원대수·대상·연료가 필요하며 지열 전환277세대에 곱하거나 연료기준 결과에 더하지 않습니다.')
        st.caption(p['locator']+' · '+p['limit'])
        for s in data['sources'].values():st.markdown('['+s['title']+']('+s['url']+')')
        for x in data['manifest']['exclusions']:st.caption('사용 보류: '+x['source_id']+' · '+x['reason'])
        for x in data['manifest']['unavailable']:st.caption('미확보: '+x)
    from clicomap.dashboard.burner_profiles import render as render_burner_profiles
    render_burner_profiles()
