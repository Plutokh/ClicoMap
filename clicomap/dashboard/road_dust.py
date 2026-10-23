"""A separate choice of domestic collection records or explicit dry-road scenario inputs."""
import streamlit as st

from clicomap.data_access.road_dust import load_road_dust
from clicomap.planning.road_dust import assess,EVIDENCE
from clicomap.planning.documents import dumps,fingerprint
from clicomap.reporting.road_dust import summary,result_rows,detail_rows,html_report,csv_report,display


def _dry_example():
    st.session_state.update(du_count=1,du_confirmed=False,du_record=None,
        du_context_dry_ef='설명용 건조 포장도로·같은 일반교통1만VKT의 노면sL .2→.1g/m² 가정. 평균통행중량2.5Mg·속도30km/h도 가정. 국내 관측·청소 수거자료에서 추정한 값 아님.')
    for key,value in dict(label='설명용 건조 구간',vkt=10000.,base_silt_g_m2=.2,policy_silt_g_m2=.1,
            mean_weight_mg=2.5,mean_speed_kph=30.,dry_paved=True,evidence='가정',
            note='모든 수치가 설명용 가정. 노면 현장 시료·통행 계량·중량 자료 없음.').items():
        st.session_state['du_0_'+key]=value


def render(question):
    st.subheader('2. 도로 청소 관측·재비산 조건 확인')
    try:data=load_road_dust()
    except (OSError,ValueError,KeyError) as exc:
        st.error('도로먼지 근거를 불러오지 못했습니다: '+str(exc));return
    if st.session_state.get('du_question')!=question:
        for key in list(st.session_state):
            if key.startswith('du_'):del st.session_state[key]
        st.session_state['du_question']=question;st.session_state['du_record']=None
    mode_label=st.radio('도로먼지 분석 방식',['국내 수거 관측 검토','건조 포장도로 재비산 시나리오'],key='du_mode',horizontal=True)
    mode='collection' if mode_label=='국내 수거 관측 검토' else 'dry_ef'
    route=None;density=False;segments=[]
    if mode=='collection':
        st.info('서울 관악2018 공개표15회·청소차667km·수거 미사139kg을 검토합니다. 일반교통 VKT나 대기배출 감축량이 아닙니다.')
        routes={'all':'두 도로 전체 공개15회',**{row['id']:row['label'] for row in data['records']['roads']}}
        route=st.selectbox('확인할 공개 수거 도로',list(routes),index=None,key='du_route',format_func=routes.get)
        st.caption(data['records']['collection_context']['counts_conflict'])
        density=st.checkbox('입자들의 밀도가 같다고 가정해 부피비를 기하학적 입도 질량 대용으로만 환산합니다',key='du_density')
        st.caption('레이저 입도는 부피분율입니다. 선택해도 실측 공기역학적 PM 질량·대기배출 감축·건강편익이 되지 않습니다.')
        context=st.text_area('공개 수거 검토 범위·전용 가정',
            value='서울 관악2018 공개 수거 관측 조회. 다른 지역/기간으로 전용하지 않으며 원문 표의 수거·부피분율·추정원단위를 구분.',
            max_chars=4000,key='du_context_collection')
    else:
        st.info('미국 EPA2011 건조 포장도로 경험식의 조건부 전용입니다. 국내 현장 효과가 검증된 모형은 아닙니다.')
        st.caption('E=k×sL^0.91×W^1.02. sL .03~400g/m², 원식 평균W2~42short ton, 속도1~88km/h를 검사합니다. Mg는 NIST 정확환산을 적용합니다. 속도는 범위 점검용이며 독립 속도반응식이 아닙니다.')
        st.button('설명용 건조 구간 가정 채우기',key='du_example',on_click=_dry_example)
        count=st.number_input('일반교통 구간 수',min_value=1,max_value=24,value=1,step=1,key='du_count')
        for i in range(count):
            with st.expander(f'{i+1}구간 일반교통·노면 조건',expanded=True):
                label=st.text_input(f'{i+1}구간 이름',value=f'구간{i+1}',max_chars=4000,key=f'du_{i}_label')
                a,b,c=st.columns(3)
                vkt=a.number_input(f'{i+1}구간 일반 통행 주행량 VKT',min_value=0.,value=None,key=f'du_{i}_vkt')
                base=b.number_input(f'{i+1}구간 기준 노면 미사 g/m²',min_value=0.,value=None,key=f'du_{i}_base_silt_g_m2')
                policy=c.number_input(f'{i+1}구간 대안 노면 미사 g/m²',min_value=0.,value=None,key=f'du_{i}_policy_silt_g_m2')
                weight=a.number_input(f'{i+1}구간 전체 통행 차량 평균중량 Mg',min_value=0.,value=None,key=f'du_{i}_mean_weight_mg')
                speed=b.number_input(f'{i+1}구간 평균 통행속도 km/h',min_value=0.,value=None,key=f'du_{i}_mean_speed_kph')
                dry=st.checkbox(f'{i+1}구간 건조 포장도로 조건을 확인했습니다',key=f'du_{i}_dry_paved')
                evidence=st.selectbox(f'{i+1}구간 입력 근거 구분',EVIDENCE,key=f'du_{i}_evidence')
                note=st.text_input(f'{i+1}구간 위치·기간·노면시료·통행·중량 근거',max_chars=4000,key=f'du_{i}_note')
                segments.append(dict(label=label,vkt=vkt,base_silt_g_m2=base,policy_silt_g_m2=policy,
                    mean_weight_mg=weight,mean_speed_kph=speed,dry_paved=dry,evidence=evidence,note=note))
        context=st.text_area('기간·노면·같은 통행 조건·외국식 전용 가정',max_chars=4000,key='du_context_dry_ef')
        st.caption('청소차 운행거리·수거 미사·이동측정 농도에서 이 입력을 자동 생성하지 않습니다. 살수·강우·재축적의 시간 변화도 자동 추정하지 않습니다.')
    with st.expander('추가비용 가정 (선택)'):
        cost=st.number_input('해당 범위의 추가비용 가정 원',min_value=0.,value=None,key='du_cost')
        cost_note=st.text_input('추가비용의 기간·항목·가격시점·근거',max_chars=4000,key='du_cost_note')
        st.caption('명시한 시나리오 비용으로만 저장합니다. 공개 사례의 실제 설치·증분운영 지급액은 미확보입니다.')
    confirmed=st.checkbox('수거·부피·질량·재비산과 전용 가정의 경계를 확인했습니다',key='du_confirmed')
    request=dict(question=question,mode=mode,route_id=route,uniform_density_confirmed=density,segments=segments,
        context_note=context,incremental_cost_krw=cost,cost_note=cost_note,confirmed=confirmed)
    if st.button('선택한 도로먼지 조건으로 계산하기',key='du_calculate'):
        try:st.session_state['du_record']=assess(data,request)
        except (ValueError,TypeError,KeyError) as exc:
            st.session_state['du_record']=None;st.error(str(exc))
    doc=st.session_state.get('du_record')
    if doc:
        if fingerprint(doc['request'])!=fingerprint(request) or doc['data_versions']!=data['versions']:
            st.warning('조건 또는 자료가 변경되었습니다. 다시 계산해야 도로먼지 보고서를 받을 수 있습니다.');return
        st.subheader('3. 도로먼지 요약과 보고서')
        st.write(summary(doc));st.dataframe(result_rows(doc),hide_index=True,width='stretch')
        if not doc['result']['complete']:
            st.warning('미확보·미지원 구간이 있어 전체 감축은 미산출입니다. 확인된 소계를 전체 효과로 쓰지 않습니다.')
        with st.expander('회차·구간별 수치와 적용범위'):
            st.dataframe([{k:display(v) for k,v in row.items()} for row in detail_rows(doc)],hide_index=True,width='stretch')
            st.write(doc['method'])
            for note in doc['limitations']:st.write('• '+note)
            if mode=='dry_ef':
                for row in doc['rows']:
                    for issue in row['issues']:st.write(row['input_snapshot']['label']+': '+issue)
            for record in doc['reference_snapshot']['exclusions']:st.write(record['status']+' · '+record['reason'])
        a,b,c=st.columns(3)
        a.download_button('도로먼지 보고서 HTML',html_report(doc),'road-dust-report.html','text/html',key='du_html')
        b.download_button('도로먼지 계산 CSV',csv_report(doc),'road-dust-results.csv','text/csv',key='du_csv')
        c.download_button('도로먼지 계산 JSON',dumps(doc),'road-dust-result.json','application/json',key='du_json')
