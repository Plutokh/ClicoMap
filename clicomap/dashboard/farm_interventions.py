"""Source-context review before any explicit constant-rate transfer assumption."""
import streamlit as st

from clicomap.data_access.farm_interventions import load_farm_interventions
from clicomap.planning.farm_interventions import assess, SEASONS
from clicomap.planning.documents import dumps, fingerprint
from clicomap.reporting.farm_interventions import summary, result_rows, context_rows, html_report, csv_report


def render(question):
    st.subheader('실제 액비순환 조건별 검토')
    try:
        data = load_farm_interventions()
    except (OSError,ValueError,KeyError) as exc:
        st.error('실증 조건을 확인하지 못했습니다: '+str(exc)); return
    if st.session_state.get('fi_question') != question:
        for k in list(st.session_state):
            if k.startswith('fi_'):
                del st.session_state[k]
        st.session_state['fi_question'] = question
    st.info('같은 부여 시설에서 가을에는 NH3 감소,여름에는 증가가 관측됐습니다. 사료·처리액 질소/pH·환기·온도 조건이 함께 달라 계절 하나의 인과효과로 설명하지 않습니다.')
    st.dataframe(context_rows(data['records']['cases']),hide_index=True,width='stretch')
    st.caption('공표 감소율과 표시 평균의 비율을 따로 보존합니다. ±와n은 기술통계이며 다른 농장의 정책효과 신뢰구간이 아닙니다.')
    options = {x['id']:x for x in data['records']['cases']}
    chosen = st.selectbox('검토할 실제 운영조건',list(options),index=None,format_func=lambda k:options[k]['label'],key='fi_case')
    if chosen:
        c = options[chosen]
        a,b = st.columns(2)
        a.metric('비교 돈방 원문 평균',f"{c['control_mean']:g} {c['original_unit']}")
        b.metric('처리 돈방 원문 평균',f"{c['treatment_mean']:g} {c['original_unit']}")
        st.write('관측 기간: '+' ~ '.join(c['context']['dates'])+' · 비교/처리 돈방 각1개·각240두(약80kg)')
        st.dataframe([dict(항목=label,원문값=str(value),단위=unit) for label,value,unit in [
            ('외기 평균',c['context']['ambient_temperature_c'],'°C'),
            ('비교/처리 실내 평균',c['context']['room_temperature_c'],'°C'),
            ('비교/처리 환기 평균',c['context']['ventilation_m3_h_head'],'m³/h/두'),
            ('사료 조단백',c['context']['feed_cp_pct_dry'],'건식 %'),
            ('유효n 비교/처리',[c['control_n'],c['treatment_n']],c['sample_unit'])]],hide_index=True,width='stretch')
        st.caption('원문 위치: 보충·배포 PDF'+str(c['locator']['pdf_page'])+'쪽 / 인쇄'+str(c['locator']['printed_page'])+'쪽 Table'+c['locator']['table'])
        if c['published_reduction_pct']<0:
            st.warning('선택한 여름 관측에서는 처리 돈방의 NH3 배출이 더 높습니다. 개선 정책이라는 이름만으로 감축을 양수로 바꾸지 않습니다.')
        with st.expander('처리액·피트 조건과 원문 표시 차이'):
            st.json(c,expanded=False)
            for note in c['context']['notes']:
                st.caption(note)
    transfer = st.checkbox('선택한 관측 평균을 대상 두수·시간에 대용으로 전용 (선택·가정)',key='fi_transfer')
    heads=hours=season=flow=None
    if transfer:
        a,b = st.columns(2)
        heads = a.number_input('전용 대상 두수',min_value=1,value=None,step=1,key='fi_heads')
        hours = b.number_input('관측 평균을 유지할 가정 시간 h',min_value=0.,value=None,key='fi_hours')
        season = st.selectbox('전용 대상 계절',list(SEASONS),index=None,format_func=SEASONS.get,key='fi_season')
        if chosen and options[chosen]['kind']=='ventilation_bin':
            flow = st.number_input('대상 두당 환기량 m³/h/두',min_value=0.,value=None,key='fi_flow')
            st.caption('선택한 구간 안에서만 조회합니다.20~25,50~55,70~78 사이 공백과 범위 밖을 보간하지 않습니다.')
        st.warning('활동량 확장은 평균배출속도×두수×시간의 비례 가정입니다. 계절·사료·처리액·운전조건이 맞는지 별도 검토해야 하며,조건 범위 충족이 대상 현장의 효과 검증을 뜻하지 않습니다.')
    note = st.text_area('대상 조건·사료·처리액·운전·공정 경계의 전용 근거',max_chars=4000,key='fi_note')
    confirmed = st.checkbox('실증의 표본·계절·전용 가정·전체 공정과 비용 미확보의 경계를 확인했습니다',key='fi_confirmed')
    request = dict(question=question,record_id=chosen,transfer=transfer,target_season=season,
                   heads=heads,hours=hours,flow_m3_h_head=flow,context_note=note,confirmed=confirmed)
    if st.button('실제 운영조건 검토하기',key='fi_calculate'):
        try:
            st.session_state['fi_record'] = assess(data,request)
        except (ValueError,TypeError,KeyError) as exc:
            st.session_state['fi_record']=None; st.error(str(exc))
    doc = st.session_state.get('fi_record')
    if not doc:
        return
    if fingerprint(doc['request'])!=fingerprint(request) or doc['data_versions']!=data['versions']:
        st.warning('실증 선택·전용 입력 또는 자료가 바뀌었습니다. 다시 검토해야 실증 보고서를 받을 수 있습니다.'); return
    st.subheader('실증 조건 요약과 보고서')
    st.write(summary(doc)); st.dataframe(result_rows(doc),hide_index=True,width='stretch')
    for issue in doc['issues']:
        st.warning(issue)
    st.caption(doc['method'])
    with st.expander('미확보·일반화 한계와 원문'):
        for text in doc['limitations']:
            st.write(text)
        for s in doc['source_snapshot']['sources']:
            st.markdown('['+s['title']+']('+s['canonical_url']+')')
    a,b,c = st.columns(3)
    a.download_button('실증 조건 보고서 HTML',html_report(doc),'farm-intervention-report.html','text/html',key='fi_html')
    b.download_button('실증 조건 계산 CSV',csv_report(doc),'farm-intervention-results.csv','text/csv',key='fi_csv')
    c.download_button('실증 조건 계산 JSON',dumps(doc),'farm-intervention-result.json','application/json',key='fi_json')
