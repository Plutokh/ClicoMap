"""Conditions first: no automatic site load, weather matching, prices or backup capacity."""
import streamlit as st

from clicomap.data_access.heating_dispatch import load_heating_dispatch
from clicomap.planning.heating_dispatch import assess, example_request, EVIDENCE, BACKUPS
from clicomap.planning.documents import dumps, fingerprint
from clicomap.reporting.heating_dispatch import summary, result_rows, segment_rows, html_report, csv_report, display


def _example():
    r = example_request()
    st.session_state.update(hd_count=2,hd_base_capacity=r['base_capacity_kw'],hd_scope=r['scope_note'],
        hd_confirmed=False,hd_record=None)
    for i,s in enumerate(r['segments']):
        for key,value in s.items():
            st.session_state[f'hd_{i}_{key}'] = value


def render(question):
    try:
        data = load_heating_dispatch()
    except (OSError,ValueError,KeyError) as exc:
        st.error('난방 용량 검토 근거를 불러오지 못했습니다: '+str(exc))
        return
    if st.session_state.get('hd_question')!=question:
        for key in list(st.session_state):
            if key.startswith('hd_'):
                del st.session_state[key]
        st.session_state['hd_question'] = question
        st.session_state['hd_record'] = None
    st.info('국내 인증11기종·44조건의 능력/전력쌍을 재사용합니다. 부하·현장 용량·시간은 직접 입력하며, 실제 기상·계절 성능을 자동 추정하지 않습니다.')
    st.caption('구간마다 일정한 부하와 시험점 전용·동일 기종 동등 듀티를 가정합니다. 미공급열이 있으면 같은 서비스의 비용 차이를 산출하지 않습니다.')
    hp_rows = {h['id']:h for h in data['records']['heatpumps']}
    boiler_rows = {b['id']:b for b in data['records']['boilers'] if b['comparison_eligible']}
    values = {v['id']:v for v in data['heat_values']}
    conditions = {c['id']:c for c in data['records']['conditions']}
    a,b = st.columns(2)
    hp = a.selectbox('용량 검토 히트펌프',list(hp_rows),index=None,key='hd_hp',format_func=lambda k:hp_rows[k]['model'])
    units = b.number_input('같은 히트펌프 대수 (가정)',min_value=1,max_value=10000,value=1,step=1,key='hd_units')
    boiler = a.selectbox('기준·LNG 보조 효율의 온수보일러',list(boiler_rows),index=None,key='hd_boiler',format_func=lambda k:boiler_rows[k]['model'])
    heat_value = b.selectbox('용량 검토 HHV 판본',list(values),index=None,key='hd_heat_value',
        format_func=lambda k:f"{k[-4:]}년 HHV {values[k]['gross']}MJ/Nm³")
    if hp:
        st.dataframe([dict(시험조건=conditions[k]['label'],보고능력_kW=p['reported_capacity_w']/1000,
            보고전력_kW=p['reported_effective_power_w']/1000,표시_COP=p['reported_cop'],
            능력역할=p['capacity_role'],용량구분미확정=p['capacity_role_ambiguous'],
            COP반올림대조일치=p['usual_2dp_rounding_overlap']) for k,p in hp_rows[hp]['condition_performance'].items()],
            hide_index=True,width='stretch')
    st.button('설명용 두 구간 부하 가정 채우기',key='hd_example',on_click=_example)
    st.caption('예시 버튼은1시간40kW·1시간100kW와 기준120kW 가정을 채웁니다. 기종·효율·발열량 선택과 확인은 별도입니다.')
    base_capacity = st.number_input('기준 보일러 현장 유효출력 용량 가정 kW',min_value=0.,value=None,key='hd_base_capacity')
    backup = st.selectbox('부족열 보조열원',list(BACKUPS),key='hd_backup',format_func=BACKUPS.get)
    backup_capacity = efficiency = None
    if backup!='none':
        backup_capacity = st.number_input('보조열원 유효출력 용량 가정 kW',min_value=0.,value=None,key='hd_backup_capacity')
        if backup=='electric_resistance':
            efficiency = st.number_input('전기저항 유효열/전력 효율 가정',min_value=0.,max_value=1.,value=None,key='hd_backup_efficiency')
        else:
            st.caption('보조 LNG에도 위에서 선택한 온수보일러의 HHV효율을 일정하게 전용하는 가정입니다. 실제 보조기기 효율은 별도 확인이 필요합니다.')
    count = st.number_input('부하 구간 수',min_value=1,max_value=24,value=2,step=1,key='hd_count')
    segments = []
    for i in range(count):
        with st.expander(f'{i+1}구간 부하·시간·시험조건',expanded=True):
            label = st.text_input(f'{i+1}구간 이름',value=f'구간{i+1}',max_chars=4000,key=f'hd_{i}_label')
            a,b,c = st.columns(3)
            hours = a.number_input(f'{i+1}구간 시간 h',min_value=0.,value=None,key=f'hd_{i}_hours')
            load = b.number_input(f'{i+1}구간 일정 유효열부하 kW',min_value=0.,value=None,key=f'hd_{i}_load_kw')
            condition = c.selectbox(f'{i+1}구간 시험조건',list(conditions),index=None,key=f'hd_{i}_condition_id',format_func=lambda k:conditions[k]['label'])
            if condition:
                selected = conditions[condition]
                st.caption(' · '.join(name+(' 미지정' if selected[k] is None else f" {selected[k]}°C") for name,k in
                    [('외기 건구','air_dry_c'),('외기 습구','air_wet_c'),('입수','inlet_water_c'),('출수','outlet_water_c')]))
            evidence = st.selectbox(f'{i+1}구간 부하 근거 구분',EVIDENCE,key=f'hd_{i}_evidence')
            note = st.text_input(f'{i+1}구간 부하·시간·시험점 전용 근거',max_chars=4000,key=f'hd_{i}_note')
            segments.append(dict(label=label,hours=hours,load_kw=load,condition_id=condition,evidence=evidence,note=note))
    scope = st.text_area('기간·열등급·분배손실·용량·동등 듀티 전용 가정',max_chars=4000,key='hd_scope')
    with st.expander('부대·대기전력과 단가 (선택 입력)'):
        st.caption('양쪽 전체 부대·대기·펌프·보조열원 전력의 포함 범위를 명시하세요. 미확보는 비워 두며, 0 입력도 명시한 가정입니다. 단가는 기본요금·누진·수요요금까지 포함한 실제 청구 계산이 아닙니다.')
        a,b = st.columns(2)
        base_aux = a.number_input('기준 전체 부대·대기전력 kWh',min_value=0.,value=None,key='hd_base_aux')
        policy_aux = b.number_input('대안 전체 부대·대기전력 kWh',min_value=0.,value=None,key='hd_policy_aux')
        aux_note = st.text_input('부대·대기전력 범위·근거 (0도 가정)',max_chars=4000,key='hd_aux_note')
        gas_price = a.number_input('용량 검토 LNG 단가 가정 원/Nm³',min_value=0.,value=None,key='hd_gas_price')
        electric_price = b.number_input('용량 검토 전기단가 가정 원/kWh',min_value=0.,value=None,key='hd_electric_price')
        cost_note = st.text_input('용량 검토 단가의 시점·세금·적용범위',max_chars=4000,key='hd_cost_note')
    confirmed = st.checkbox('구간별 일정 부하·시험점 전용·동등 듀티·현장 용량 가정을 확인했습니다',key='hd_confirmed')
    request = dict(question=question,heatpump_id=hp,units=units,boiler_id=boiler,heat_value_id=heat_value,
        base_capacity_kw=base_capacity,backup_kind=backup,backup_capacity_kw=backup_capacity,
        electric_backup_efficiency=efficiency,segments=segments,base_aux_kwh=base_aux,policy_aux_kwh=policy_aux,
        gas_price_krw_nm3=gas_price,electric_price_krw_kwh=electric_price,scope_note=scope,
        aux_note=aux_note,cost_note=cost_note,confirmed=confirmed)
    if st.button('구간별 용량·보조열원으로 계산하기',key='hd_calculate'):
        try:
            st.session_state['hd_record'] = assess(data,request)
        except (ValueError,TypeError,KeyError) as exc:
            st.session_state['hd_record'] = None
            st.error(str(exc))
    doc = st.session_state.get('hd_record')
    if doc:
        if fingerprint(doc['request'])!=fingerprint(request) or doc['data_versions']!=data['versions']:
            st.warning('조건 또는 자료가 변경되었습니다. 다시 계산해야 용량 검토 보고서를 받을 수 있습니다.')
            return
        st.subheader('3. 난방 용량 검토 요약과 보고서')
        st.write(summary(doc))
        if doc['result']['same_full_demand_met_assuming_inputs'] is not True:
            st.warning('수요 미충족 또는 미확정 구간이 있습니다. 미공급열을 절감으로 해석하지 않으며 동일서비스 비용 차이는 미산출입니다.')
        st.dataframe(result_rows(doc),hide_index=True,width='stretch')
        core = ['구간','시험조건','HP공급_kWh','보조공급_kWh','미공급_kWh','기준미공급_kWh','본체전력_kWh']
        st.dataframe([{k:display(row[k]) for k in core} for row in segment_rows(doc)],hide_index=True,width='stretch')
        for row in doc['rows']:
            for issue in row['issues']:
                st.warning(row['label']+': '+issue)
        with st.expander('세부 시험값·운전 가정·자료 부족·새 연구 검토'):
            st.dataframe(segment_rows(doc),hide_index=True,width='stretch')
            st.write(doc['method'])
            for note in doc['limitations']:
                st.write('• '+note)
            for review in doc['source_review_snapshot']['new_source_review']:
                st.write(review['locator']+' · '+review['status']+' · '+review['reason'])
        a,b,c = st.columns(3)
        a.download_button('난방 용량 검토 보고서 HTML',html_report(doc),'heating-dispatch-report.html','text/html',key='hd_html')
        b.download_button('난방 용량 검토 계산 CSV',csv_report(doc),'heating-dispatch-results.csv','text/csv',key='hd_csv')
        c.download_button('난방 용량 검토 계산 JSON',dumps(doc),'heating-dispatch-result.json','application/json',key='hd_json')
        from clicomap.dashboard.joint_heating import render as render_joint
        render_joint(data,request)
