"""Explicit cooking-fume observations and capture/duct/device scenario flow."""
import streamlit as st

from clicomap.data_access.cooking import load_cooking
from clicomap.planning.cooking import assess,EVIDENCE,POLLUTANTS
from clicomap.planning.documents import dumps,fingerprint
from clicomap.reporting.cooking import summary,result_rows,detail_rows,cost_rows,html_report,csv_report,display


def _balance_example():
    st.session_state.update(ck_count=1,ck_pollutant='PM25',ck_confirmed=False,ck_record=None,
        ck_transfer=False,ck_context_capture_balance='설명용 한 조리구간 PM2.5 발생량1kg과 후드포집50→80%,덕트전달100%,장치제거90% 가정. 실제 음식점 관측에서 가져온 값 아님.')
    st.session_state.update(ck_0_label='설명용 한 조리구간',ck_0_evidence='가정',
        ck_0_note='기준·대안 발생1kg,덕트 잔류0%와 장치제거90%도 명시한 가정. 시간범위는 설명용 구간1개. 실제 외부배출을 뜻하지 않음.')
    for prefix,capture in [('base',50.),('policy',80.)]:
        for key,value in dict(generated_kg=1.,capture_pct=capture,duct_delivery_pct=100.,device_efficiency_pct=90.).items():
            st.session_state[f'ck_0_{prefix}_{key}']=value
        st.session_state[f'ck_0_{prefix}_source_PM25']='manual'


def _side_inputs(i,prefix,label,pm,data):
    st.write(label+' 조리·후드·덕트·장치 조건')
    a,b,c=st.columns(3)
    values={}
    values['generated_kg']=a.number_input(f'{i+1}구간 {label} 조리 지점 발생량 kg',min_value=0.,value=None,key=f'ck_{i}_{prefix}_generated_kg')
    values['capture_pct']=b.number_input(f'{i+1}구간 {label} 후드 포집분율 %',min_value=0.,max_value=100.,value=None,key=f'ck_{i}_{prefix}_capture_pct')
    values['duct_delivery_pct']=c.number_input(f'{i+1}구간 {label} 포집물 중 장치 도달분율 %',min_value=0.,max_value=100.,value=None,key=f'ck_{i}_{prefix}_duct_delivery_pct')
    refs={p['id']:p for p in data['records']['pairs'] if p['pollutant']==pm}
    labels={'manual':'직접 제거분율 입력',**{k:f"{p['site_id']}현장 {p['campaign']}회차 {POLLUTANTS[pm]} 발표 {p['reported_device_concentration_reduction_pct']}% 전용 가정" for k,p in refs.items()}}
    source=st.selectbox(f'{i+1}구간 {label} 장치 제거분율 근거',list(labels),format_func=labels.get,key=f'ck_{i}_{prefix}_source_{pm}')
    if source=='manual':
        values['device_efficiency_pct']=st.number_input(f'{i+1}구간 {label} 장치 제거분율 %',min_value=0.,max_value=100.,value=None,key=f'ck_{i}_{prefix}_device_efficiency_pct')
        values['efficiency_record_id']=None
    else:
        values['device_efficiency_pct']=None;values['efficiency_record_id']=source
        st.caption('원문 발표 농도제거율을 질량제거분율로 전용하는 추가 가정입니다. 같은 현장 관측·성능보증으로 표시하지 않습니다.')
    return {prefix+'_'+key:value for key,value in values.items()}


def render(question):
    st.subheader('2. 조리매연 관측·포집·장치 조건 확인')
    try:data=load_cooking()
    except (OSError,ValueError,KeyError) as exc:
        st.error('조리매연 근거를 불러오지 못했습니다: '+str(exc));return
    if st.session_state.get('ck_question')!=question:
        for key in list(st.session_state):
            if key.startswith('ck_'):del st.session_state[key]
        st.session_state['ck_question']=question;st.session_state['ck_record']=None
    label=st.radio('조리매연 분석 방식',['국내 장치 농도 관측 검토','후드·덕트·장치 물질수지 시나리오'],key='ck_mode',horizontal=True)
    mode='observations' if label=='국내 장치 농도 관측 검토' else 'capture_balance'
    pm=st.selectbox('검토할 하나의 입도',list(POLLUTANTS),index=None,format_func=POLLUTANTS.get,key='ck_pollutant')
    st.caption('PM2.5는 PM10에 포함됩니다. 두 입도나 원문 TMP를 합산하지 않습니다.')
    site=None;segments=[];transfer=False
    if mode=='observations':
        st.info('국내 경기5음식점·2회차·3입도30농도쌍을 확보했습니다. 장치 입·출구 농도이며 후드 포집률·실측kg 감축이 아닙니다.')
        sites={'all':'국내5현장 전체',**{r['id']:r['id']+' · '+r['location']+' · '+r['device'] for r in data['records']['sites']}}
        site=st.selectbox('확인할 공개 현장',list(sites),index=None,format_func=sites.get,key='ck_site')
        context=st.text_area('공개 관측 검토 범위·전용 여부',value='국내5음식점의 장치 농도쌍 검토. 전체 발생량·후드 포집·실외배출·다른지역 정책효과로 자동 전용하지 않음.',max_chars=4000,key='ck_context_observations')
    else:
        st.info('조리 발생량→후드 포집→덕트 전달→장치 제거를 분리한 조건부 물질수지입니다. 실외방출·실내농도 예측은 아닙니다.')
        st.caption('미포집=G(1−c),덕트잔류=Gc(1−t),장치포집=Gctη,장치출구=Gct(1−η). 미처리경로=미포집+장치출구. 모든 분율은0~100%이며 미확보는 빈칸으로 남깁니다.')
        st.button('설명용 후드 개선 가정 채우기',key='ck_example',on_click=_balance_example)
        count=st.number_input('비중복 조리 구간 수',min_value=1,max_value=24,value=1,step=1,key='ck_count')
        for i in range(count):
            with st.expander(f'{i+1}구간 발생·포집·처리 조건',expanded=True):
                segment=dict(label=st.text_input(f'{i+1}구간 이름',value=f'구간{i+1}',max_chars=4000,key=f'ck_{i}_label'))
                for prefix,title in [('base','기준'),('policy','대안')]:segment.update(_side_inputs(i,prefix,title,pm,data))
                segment['evidence']=st.selectbox(f'{i+1}구간 입력 근거 구분',EVIDENCE,key=f'ck_{i}_evidence')
                segment['note']=st.text_area(f'{i+1}구간 기간·발생량·포집/덕트/장치 분율 근거',max_chars=4000,key=f'ck_{i}_note')
                segments.append(segment)
        transfer=st.checkbox('선택한 발표 농도제거율을 질량제거분율로 전용하는 추가 가정을 확인했습니다',key='ck_transfer')
        context=st.text_area('구간·기간·입도·적용 가정',max_chars=4000,key='ck_context_capture_balance')
        st.caption('연결 식탁 비율을 후드 포집률로 쓰거나,장치입구의 음식무게당 계수를 전체 발생량으로 자동 전용하지 않습니다. 덕트에 남은 입자의 재비산·폐기물 처리는 별도입니다.')
    with st.expander('확보 자료·원문 불일치·별도 비용 참고'):
        st.dataframe(data['records']['sites'],hide_index=True,width='stretch')
        st.caption('정격 처리용량·연결 식탁 수는 현장 문맥입니다. 실제 유량·후드 포집률로 자동 환산하지 않습니다.')
        for note in data['records']['conflicts']:st.write('• '+note)
        st.write(data['records']['aggregation_note'])
        st.dataframe(cost_rows({'reference_snapshot':data['records']}),hide_index=True,width='stretch')
        st.caption('2024 공개 문헌의 기술별 참고비입니다. 같은 현장·용량·구성·세금·가격시점·지급 근거가 확인되지 않아 실증효율과 자동 결합하지 않습니다. 자동세척형의 별도 유지비는 미확인입니다.')
    with st.expander('추가비용 가정 (선택)'):
        cost=st.number_input('해당 조리 범위의 추가비용 가정 원',min_value=0.,value=None,key='ck_cost')
        cost_note=st.text_input('추가비용의 기간·항목·가격시점·근거',max_chars=4000,key='ck_cost_note')
    confirmed=st.checkbox('관측·후드포집·덕트·장치제거·가정의 경계를 확인했습니다',key='ck_confirmed')
    request=dict(question=question,mode=mode,site_id=site,pollutant=pm,segments=segments,
        efficiency_transfer_confirmed=transfer,context_note=context,incremental_cost_krw=cost,cost_note=cost_note,confirmed=confirmed)
    if st.button('선택한 조리매연 조건으로 계산하기',key='ck_calculate'):
        try:st.session_state['ck_record']=assess(data,request)
        except (ValueError,TypeError,KeyError) as exc:
            st.session_state['ck_record']=None;st.error(str(exc))
    doc=st.session_state.get('ck_record')
    if doc:
        if fingerprint(doc['request'])!=fingerprint(request) or doc['data_versions']!=data['versions']:
            st.warning('조건 또는 자료가 변경되었습니다. 다시 계산해야 조리매연 보고서를 받을 수 있습니다.');return
        st.subheader('3. 조리매연 요약과 보고서')
        st.write(summary(doc));st.dataframe(result_rows(doc),hide_index=True,width='stretch')
        if not doc['result']['complete']:st.warning('미확보 입력이 있어 전체 미처리경로 변화는 미산출입니다. 확인된 소계를 전체 효과로 쓰지 않습니다.')
        with st.expander('측정 또는 구간별 경로·계산 방법'):
            st.dataframe([{k:display(v) for k,v in row.items()} for row in detail_rows(doc)],hide_index=True,width='stretch')
            st.write(doc['method'])
            for note in doc['limitations']:st.write('• '+note)
        a,b,c=st.columns(3)
        a.download_button('조리매연 HTML 보고서',html_report(doc),'cooking-report.html','text/html',key='ck_html')
        b.download_button('조리매연 CSV 결과',csv_report(doc),'cooking-results.csv','text/csv',key='ck_csv')
        c.download_button('조리매연 JSON 기록',dumps(doc)+'\n','cooking-result.json','application/json',key='ck_json')
