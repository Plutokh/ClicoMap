"""Condition-first heating transition; no hidden COP, auxiliary power or tariffs."""
import streamlit as st

from clicomap.data_access.heating_certificates import load_heating_certificates
from clicomap.planning.heating_certificates import assess
from clicomap.planning.documents import dumps,fingerprint
from clicomap.reporting.heating_certificates import html_report,csv_report,summary,result_rows


def render(question):
    st.subheader('2. 난방 전환 조건 확인')
    try:data=load_heating_certificates()
    except (OSError,ValueError,KeyError) as exc:
        st.error('난방 인증 근거를 불러오지 못했습니다: '+str(exc)); return
    if st.session_state.get('hc_question')!=question:
        for k in list(st.session_state):
            if k.startswith('hc_'):del st.session_state[k]
        st.session_state['hc_question']=question; st.session_state['hc_record']=None
    mode=st.selectbox('난방 전환 분석 방식',['같은 총열량 비교','구간별 용량·보조열원 검토'],key='hc_analysis_mode')
    if mode=='구간별 용량·보조열원 검토':
        from clicomap.dashboard.heating_dispatch import render as render_dispatch
        render_dispatch(question)
        return
    st.info('히트펌프11개 모델의 인증목록 COP와 온수보일러 HHV효율을 연결합니다. 실제 현장의 연간 운전성능은 미확보입니다.')
    st.caption('시험조건 간 공급수 온도·제상 조건도 다릅니다. 외기온도 보간·연간COP·저온 최대부하 충족을 자동 추정하지 않습니다.')
    hps={r['id']:r for r in data['records']['heatpumps']}
    boilers={r['id']:r for r in data['records']['boilers'] if r['comparison_eligible']}
    cond={r['id']:r for r in data['records']['conditions']}
    a,b=st.columns(2)
    hp=a.selectbox('전환 히트펌프 인증 모델',list(hps),index=None,key='hc_hp',format_func=lambda k:hps[k]['model'])
    boiler=b.selectbox('기준 온수보일러 인증 모델',list(boilers),index=None,key='hc_boiler',format_func=lambda k:boilers[k]['model'])
    condition=st.selectbox('적용할 난방 시험조건',list(cond),index=None,key='hc_condition',format_func=lambda k:cond[k]['label'])
    if condition:
        c=cond[condition]
        temperature=lambda v:'규정 미지정' if v is None else f'{v}°C'
        st.write(' · '.join(label+' '+temperature(c[k]) for label,k in [('외기 건구','air_dry_c'),
            ('외기 습구','air_wet_c'),('입수','inlet_water_c'),('출수','outlet_water_c')]))
        st.caption(c['water_flow']+' · 미지정 조건을0°C로 채우지 않습니다.')
    if hp:
        st.dataframe([{'난방조건':cond[k]['label'],'표시 COP':str(v),
            '능력 보고 kW':str(hps[hp]['condition_performance'][k]['reported_capacity_w']/1000),
            '유효소비전력 보고 kW':str(hps[hp]['condition_performance'][k]['reported_effective_power_w']/1000),
            '능력값 구분':hps[hp]['condition_performance'][k]['capacity_role']}
            for k,v in hps[hp]['heating_cop'].items()],hide_index=True,width='stretch')
        if condition:
            p=hps[hp]['condition_performance'][condition]
            if p['capacity_role_ambiguous']:
                st.warning('이 기종 난방1은 정격/실측 열에 단일값만 있어 능력값의 구분이 미확정입니다. 원문 값을 보존합니다.')
            if not p['usual_2dp_rounding_overlap']:
                st.warning('이 조건의 표시COP와 능력/전력비가 통상 두자리 반올림 기준에서 일치하지 않습니다. 원문 재확인이 필요하며, 계산에는 표시COP를 사용합니다.')
    if boiler:
        st.caption('기준 모델 보고 HHV효율: '+str(boilers[boiler]['hhv_efficiency']*100)+'%. 실제 노후·부분부하 효율은 미확보입니다.')
    heat=st.number_input('같은 서비스의 유효 공급열량 kWh',min_value=0.,value=None,key='hc_heat')
    values={h['id']:h for h in data['heat_values']}
    value=st.selectbox('도시가스 발열량 판본 (HHV 사용)',list(values),index=None,key='hc_heat_value',
        format_func=lambda k:f"{k[-4:]}년 기준 · HHV {values[k]['gross']}MJ/Nm³ · {values[k]['normal_conditions']}")
    scope=st.text_area('평가기간·공급수온·열부하 근거와 인증값 전용 가정',max_chars=4000,key='hc_scope')
    with st.expander('부대전력·가격 가정 (입력해야 순 에너지비 산출)'):
        st.caption('본체 COP에 포함되지 않은 펌프·배관·보조열원 등의 전력입니다. 양쪽 미확보를0으로 채우지 않습니다. 0 입력도 사용자 가정입니다.')
        a,b=st.columns(2)
        ba=a.number_input('기준 보일러 부대전력 kWh',min_value=0.,value=None,key='hc_boiler_aux')
        ha=b.number_input('대안 COP 외 추가전력 kWh',min_value=0.,value=None,key='hc_hp_aux')
        gp=a.number_input('동일기간 LNG 단가 가정 원/Nm³',min_value=0.,value=None,key='hc_gas_price')
        ep=b.number_input('동일기간 전기단가 가정 원/kWh',min_value=0.,value=None,key='hc_electric_price')
        cost=st.text_input('가격시점·세금·요금제·전력범위 가정',max_chars=4000,key='hc_cost_note')
    with st.expander('NOx 비교의 전력 대용·기준보일러 계수 (선택)'):
        grid={r['id']:r for r in data['grid']}
        g=st.selectbox('발전소 연간 NOx 원단위 대용',list(grid),index=None,key='hc_grid',format_func=lambda k:grid[k]['label'])
        ack=st.checkbox('전국·지역·추가수요 한계계수가 아닌 발전소 연간 실적을 대용으로 적용합니다',key='hc_grid_ack')
        ef=st.number_input('기준보일러 NOx 계수 가정 kg/1000Nm³',min_value=0.,value=None,key='hc_gas_ef')
        enote=st.text_input('보일러 연료·제어장치·계수 근거 또는 대용 가정',max_chars=4000,key='hc_emissions_note')
    confirmed=st.checkbox('동일 열서비스·온수 범위·인증값 전용과 명시한 가정을 확인했습니다',key='hc_confirmed')
    request=dict(question=question,heatpump_id=hp,boiler_id=boiler,condition_id=condition,useful_heat_kwh=heat,
        heat_value_id=value,boiler_aux_kwh=ba,heatpump_aux_kwh=ha,gas_price_krw_nm3=gp,electric_price_krw_kwh=ep,
        grid_id=g,gas_nox_factor_kg_knm3=ef,scope_note=scope,cost_note=cost,emissions_note=enote,
        confirmed=confirmed,grid_proxy_confirmed=ack)
    if st.button('난방 전환 조건으로 계산하기',key='hc_calculate'):
        try:st.session_state['hc_record']=assess(data,request)
        except (ValueError,TypeError,KeyError) as exc:
            st.session_state['hc_record']=None;st.error(str(exc))
    doc=st.session_state.get('hc_record')
    if doc:
        if fingerprint(doc['request'])!=fingerprint(request) or data['versions']!=doc['data_versions']:
            st.warning('조건 또는 자료가 변경되었습니다. 다시 계산해야 난방 보고서를 받을 수 있습니다.');return
        st.subheader('3. 난방 전환 요약과 보고서')
        st.write(summary(doc));st.dataframe(result_rows(doc),hide_index=True,width='stretch')
        st.warning('조건별 시나리오입니다. 실제 설치비·증분운영비·저온 용량 충족·전체 순편익·PM2.5·건강편익은 미산출입니다.')
        with st.expander('모델·자료 부족·목록 범위'):
            st.write(doc['method'])
            for note in doc['limitations']:st.write('• '+note)
            st.caption(doc['coverage']['boiler_count_conflict'])
        a,b,c=st.columns(3)
        a.download_button('난방 전환 보고서 HTML',html_report(doc),'heating-transition-report.html','text/html',key='hc_html')
        b.download_button('난방 전환 계산 CSV',csv_report(doc),'heating-transition-results.csv','text/csv',key='hc_csv')
        c.download_button('난방 전환 계산 JSON',dumps(doc),'heating-transition-result.json','application/json',key='hc_json')
