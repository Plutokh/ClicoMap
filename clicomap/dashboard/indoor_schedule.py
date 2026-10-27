"""Indoor question → explicit schedules → continuous-state result and reports."""
import pandas as pd
import streamlit as st

from clicomap.data_access.indoor_schedule import load_indoor_schedule
from clicomap.planning.indoor_schedule import assess,example_request,EVIDENCE
from clicomap.planning.documents import dumps,fingerprint
from clicomap.reporting.indoor_schedule import summary,result_rows,html_report,csv_report,reference_tables,SOURCE_TITLES

SEGMENT_LABELS=dict(label='구간 이름',hours='시간 h',outside_ug_m3='외기 µg/m³',source_ug_h='실내 발생 µg/h',
    deposition_h='침착1/h',base_air_h='기준 외기교환1/h',base_penetration='기준 통과율',base_cadr_m3h='기준 유효CADR m³/h',
    policy_air_h='대안 외기교환1/h',policy_penetration='대안 통과율',policy_cadr_m3h='대안 유효CADR m³/h',
    occupied='체류 구간',base_power_w='기준 전체전력 W',policy_power_w='대안 전체전력 W',evidence='구간 근거 구분',note='구간 근거·가정')


def _references(data):
    with st.expander('국내 현장·챔버·과거 비용 근거와 매칭 한계'):
        st.write('대전·세종 주택3곳의 실험공간 체적, 익명 청정기의 챔버CADR4단계와 KCA2023의8기종 과거 시험값을 보존했습니다.')
        refs=reference_tables(data['records'])
        st.dataframe(refs['houses'],hide_index=True,width='stretch')
        st.dataframe(refs['cadr'],hide_index=True,width='stretch')
        st.dataframe(refs['costs'],hide_index=True,width='stretch')
        for note in data['records']['limitations']:st.caption(note)
        for source in data['manifest']['sources']:st.markdown('['+SOURCE_TITLES.get(source['id'],source['id'])+']('+source['url']+')')


def render(question):
    st.subheader('2. 실내 정화 운전 조건 확인')
    try:data=load_indoor_schedule()
    except (OSError,ValueError,KeyError) as exc:
        st.error('실내 근거를 확인하지 못했습니다: '+str(exc));return
    if st.session_state.get('iq_question')!=question:
        for k in list(st.session_state):
            if k.startswith('iq_'):del st.session_state[k]
        st.session_state['iq_question']=question;st.session_state['iq_record']=None
    _references(data)
    st.info('한 실의 구간별 지수응답과 시간적분을 계산합니다. 실제 현장 효과·건강편익을 검증한 모델은 아닙니다.')
    st.caption('농도에 대해서는 선형인1차 수지방정식의 지수해입니다. 운전시간·CADR의 효과가 단순 비례하는 것은 아니며, 현장자료로 교정한 학습모델은 아닙니다.')
    st.caption('시간순으로 연속된 구간을 입력합니다. 외기·환기·발생원·청정기 상태가 바뀌면 구간을 나눠 주세요. 체류가 없는 구간도 다음 농도에 영향을 줍니다.')
    if st.button('가상 운전 예시 채우기',key='iq_example'):
        ex=example_request(question)
        for k in ('space_note','volume_evidence','initial_evidence','volume_m3','initial_ug_m3'):
            st.session_state['iq_'+k]=ex[k]
        st.session_state['iq_segments']=ex['segments']
        st.session_state['iq_editor_revision']=st.session_state.get('iq_editor_revision',0)+1
        st.session_state['iq_house']=None;st.session_state['iq_volume_mode']='직접 입력'
        st.session_state['iq_confirmed']=False;st.session_state['iq_record']=None
    mode=st.radio('실 체적의 입력 방식',['직접 입력','공개 실험공간을 대용'],key='iq_volume_mode',horizontal=True)
    house=None
    if mode=='공개 실험공간을 대용':
        houses={x['id']:x for x in data['records']['houses']}
        house=st.selectbox('대용으로 검토할 공개 실험공간',list(houses),index=None,key='iq_house',
            format_func=lambda k:f"{houses[k]['city']} {k} · {houses[k]['experimental_volume_m3']}m³")
        volume=None if house is None else houses[house]['experimental_volume_m3']
        ve='대용값'
        st.caption('선택한 실험공간 체적만 대용으로 연결합니다. 해당 주택의ACH50·침기·CADR는 자동 입력하지 않습니다.')
    else:
        volume=st.number_input('대상 실 체적 m³',min_value=0.,value=None,key='iq_volume_m3')
        ve=st.selectbox('체적 근거 구분',list(EVIDENCE),key='iq_volume_evidence')
    initial=st.number_input('시작 실내 PM2.5 µg/m³',min_value=0.,value=None,key='iq_initial_ug_m3')
    ie=st.selectbox('초기농도 근거 구분',list(EVIDENCE),key='iq_initial_evidence')
    space=st.text_area('공간·기간·초기농도 근거와 전용 가정',max_chars=4000,key='iq_space_note')
    if 'iq_segments' not in st.session_state:
        s=example_request(question)['segments'][0]
        st.session_state['iq_segments']=[{k:('구간1' if k=='label' else '가정' if k=='evidence' else '' if k=='note' else True if k=='occupied' else None) for k in s}]
    configuration={k:st.column_config.NumberColumn(label,min_value=0.) for k,label in SEGMENT_LABELS.items()
        if k not in ('label','occupied','evidence','note')}
    configuration.update(label=st.column_config.TextColumn('구간 이름'),occupied=st.column_config.CheckboxColumn('체류 구간'),
        evidence=st.column_config.SelectboxColumn('구간 근거 구분',options=list(EVIDENCE)),note=st.column_config.TextColumn('구간 근거·가정'))
    edited=st.data_editor(pd.DataFrame(st.session_state['iq_segments']),num_rows='dynamic',hide_index=True,
        key='iq_editor_'+str(st.session_state.get('iq_editor_revision',0)),column_config=configuration,width='stretch',
        column_order=['label','hours','occupied','base_cadr_m3h','policy_cadr_m3h','base_power_w','policy_power_w',
            'outside_ug_m3','base_air_h','policy_air_h','base_penetration','policy_penetration','deposition_h',
            'source_ug_h','evidence','note'])
    st.caption('표를 가로로 이동하면 외기·환기·통과율·침착·발생량과 구간별 근거를 편집할 수 있습니다. 전체화면 버튼으로 표를 넓힐 수 있습니다.')
    st.caption('구간의 근거 구분은 해당 행 전체에 적용합니다. 실측·대용·가정이 섞이면 제한적인 구분을 선택하고 각 항목의 출처를 설명하세요. 자연 외기교환율은ACH50와 다릅니다. 챔버/입자수 CADR를 PM2.5 질량에 전용하려면 그 대용 가정을 적어 주세요.')
    with st.expander('전기요금 시나리오 (선택)'):
        tariff=st.number_input('동일기간 전력단가 원/kWh',min_value=0.,value=None,key='iq_price')
        price_note=st.text_input('요금 시점·세금·요금제·전력 범위',max_chars=4000,key='iq_price_note')
        st.caption('모든 구간의 양쪽 전체전력W와 단가를 입력해야 에너지비 차이를 계산합니다. 정지 중 대기전력을0으로 가정하려면 명시해야 합니다. 과거KCA비용에서W를 역산하지 않습니다.')
    confirmed=st.checkbox('완전혼합·구간별 일정 조건·관측 주장과 대용·가정의 경계를 확인했습니다',key='iq_confirmed')
    segments=edited.astype(object).where(pd.notna(edited),None).to_dict('records')
    st.session_state['iq_snapshot_segments']=segments
    request=dict(question=question,space_note=space,volume_evidence=ve,initial_evidence=ie,reference_house_id=house,
        volume_m3=volume,initial_ug_m3=initial,segments=segments,price_krw_kwh=tariff,price_note=price_note,confirmed=confirmed)
    if st.button('실내 운전 일정으로 계산하기',key='iq_calculate'):
        try:st.session_state['iq_record']=assess(data,request)
        except (ValueError,TypeError,KeyError) as exc:
            st.session_state['iq_record']=None;st.error(str(exc))
    doc=st.session_state.get('iq_record')
    if doc:
        if fingerprint(doc['request'])!=fingerprint(request) or doc['data_versions']!=data['versions']:
            st.warning('조건 또는 자료가 변경되었습니다. 다시 계산해야 실내 보고서를 받을 수 있습니다.');return
        st.subheader('3. 실내 정화 요약과 보고서')
        st.write(summary(doc));st.dataframe(result_rows(doc),hide_index=True,width='stretch')
        frame=pd.DataFrame(doc['curve']).rename(columns={'base_ug_m3':'기준 µg/m³','policy_ug_m3':'대안 µg/m³'})
        st.line_chart(frame,x='time_h',y=['기준 µg/m³','대안 µg/m³'],x_label='경과시간 h',y_label='시나리오 PM2.5 µg/m³')
        st.caption(doc['curve_note'])
        st.warning('조건부 실내 농도·체류 노출 비교입니다. 건강편익·실제 전체비용·지역 배출 감축량은 미산출입니다. 음의 감소량은 악화입니다.')
        with st.expander('계산 구간·한계·근거'):
            st.dataframe(doc['rows'],hide_index=True,width='stretch');st.write(doc['method'])
            for note in doc['limitations']:st.caption(note)
        a,b,c=st.columns(3)
        a.download_button('실내 운전 보고서 HTML',html_report(doc),'indoor-schedule-report.html','text/html',key='iq_html')
        b.download_button('실내 운전 계산 CSV',csv_report(doc),'indoor-schedule-results.csv','text/csv',key='iq_csv')
        c.download_button('실내 운전 계산 JSON',dumps(doc),'indoor-schedule-result.json','application/json',key='iq_json')
