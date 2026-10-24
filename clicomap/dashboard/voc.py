"""Explicit program/year selection or material-unit and air-release conditions."""
import streamlit as st

from clicomap.data_access.voc import load_voc
from clicomap.planning.voc import assess,EVIDENCE,BASIS
from clicomap.planning.documents import dumps,fingerprint
from clicomap.reporting.voc import summary,result_rows,detail_rows,cost_rows,html_report,csv_report,display


def _material_example():
    st.session_state.update(vl_count=1,vl_record=None,vl_confirmed=False,vl_0_label='설명용 같은 도장 작업',vl_0_evidence='가정',
        vl_0_note='같은 기간·품질·도장 작업범위를 가정. 각100L,함유량300→100g/L,공기배출50→80%도 설명용 가정. 실제 사용량·함유량·배출 자료 없음.',
        vl_context_material_scenario='같은 도장 작업의 용제 전환 설명용 가정. 신규투입 사용량100L씩,함유량300→100g/L,공기배출분율50→80%. 재고·잔류·회수·폐기물을 실제 측정한 값 아님.')
    for prefix,content,air in [('base',300.,50.),('policy',100.,80.)]:
        st.session_state[f'vl_0_{prefix}_basis']='volume'
        st.session_state[f'vl_0_{prefix}_quantity_volume']=100.
        st.session_state[f'vl_0_{prefix}_content_volume']=content
        st.session_state[f'vl_0_{prefix}_airborne_pct']=air


def _side_inputs(i,prefix,label):
    st.write(label+' 사용·함유·공기배출 조건')
    basis=st.selectbox(f'{i+1}구간 {label} 단위체계',list(BASIS),format_func=BASIS.get,key=f'vl_{i}_{prefix}_basis')
    a,b,c=st.columns(3)
    q_unit='L' if basis=='volume' else 'kg';c_unit='g/L' if basis=='volume' else '질량%'
    quantity=a.number_input(f'{i+1}구간 {label} 평가범위 용제 사용량 {q_unit}',min_value=0.,value=None,key=f'vl_{i}_{prefix}_quantity_{basis}')
    content=b.number_input(f'{i+1}구간 {label} 제품 VOC 함유량 {c_unit}',min_value=0.,max_value=None if basis=='volume' else 100.,value=None,key=f'vl_{i}_{prefix}_content_{basis}')
    air=c.number_input(f'{i+1}구간 {label} 함유VOC의 공기배출분율 %',min_value=0.,max_value=100.,value=None,key=f'vl_{i}_{prefix}_airborne_pct')
    return {prefix+'_'+k:v for k,v in dict(basis=basis,quantity=quantity,content=content,airborne_pct=air).items()}


def render(question):
    st.subheader('2. VOC 사업 산정·용제 조건 확인')
    try:data=load_voc()
    except (OSError,ValueError,KeyError) as exc:
        st.error('VOC 근거를 불러오지 못했습니다: '+str(exc));return
    if st.session_state.get('vl_question')!=question:
        for key in list(st.session_state):
            if key.startswith('vl_'):del st.session_state[key]
        st.session_state['vl_question']=question;st.session_state['vl_record']=None
    label=st.radio('VOC 분석 방식',['국내 사업 산정자료 검토','용제 함유·공기방출 시나리오'],key='vl_mode',horizontal=True)
    mode='record_review' if label=='국내 사업 산정자료 검토' else 'material_scenario'
    record_id=None;segments=[]
    if mode=='record_review':
        st.info('서울2022~2024 도장·인쇄·세탁의12개 산정행을 연도별로 확인합니다. 원문은 전형 활동량·함유기준·설문·재고계수를 사용한 산정이며 현장 실측 배출감축이 아닙니다.')
        labels={r['id']:f"{r['year']}년 {r['program']}"+(f" · 종사자{r['parameters']['employees']}명 현장" if r['formula_kind']=='employee_factor' else '') for r in data['records']['records']}
        record_id=st.selectbox('검토할 연도·현장/코호트 산정행',list(labels),index=None,format_func=labels.get,key='vl_record_id')
        context=st.text_area('공개 산정 검토 범위·전용 여부',value='선택한 서울 사업 연도·현장/코호트의 공개 산정 검토. 실제 배출 측정·새 지역 전용·정책 인과효과로 해석하지 않음.',max_chars=4000,key='vl_context_record_review')
        st.caption('원문 발표값·표시 전후 값의 차이·표시 입력 재계산을 분리합니다. 여러 연도의 합을 한 해 효과로 표시하지 않습니다.')
    else:
        st.info('용제의 함유VOC량과 명시한 공기배출분율에 따른 방출량을 구분합니다. PM2.5/오존을 예측하는 대기화학 모델은 아닙니다.')
        st.caption('함유VOC kg=L×g/L÷1000 또는kg×함유질량%÷100. 공기방출VOC=함유VOC×공기배출분율. 구매량·회수 순환량을 실제 신규 사용량과 중복 집계하지 마세요.')
        st.button('설명용 용제 전환 가정 채우기',key='vl_example',on_click=_material_example)
        count=st.number_input('비중복 용제 구간 수',min_value=1,max_value=24,value=1,step=1,key='vl_count')
        for i in range(count):
            with st.expander(f'{i+1}구간 용제와 배출 조건',expanded=True):
                segment=dict(label=st.text_input(f'{i+1}구간 이름',value=f'구간{i+1}',max_chars=4000,key=f'vl_{i}_label'))
                for prefix,title in [('base','기준'),('policy','대안')]:segment.update(_side_inputs(i,prefix,title))
                segment['evidence']=st.selectbox(f'{i+1}구간 입력 근거 구분',EVIDENCE,key=f'vl_{i}_evidence')
                segment['note']=st.text_area(f'{i+1}구간 기간·작업품질·실제 사용·함유·분율 근거',max_chars=4000,key=f'vl_{i}_note')
                segments.append(segment)
        context=st.text_area('같은 작업범위·기간·잔류/회수·대용/가정',max_chars=4000,key='vl_context_material_scenario')
        st.caption('기준과 대안의 단위체계를 바꾸면 다른 단위의 사용량·함유량을 새로 입력합니다. 과거 법정 상한이나 MSDS 범위의 합을 실제 제품의 함유량으로 자동 채우지 않습니다.')
    with st.expander('자료의 근거·계수 버전·지원 실적'):
        for c in data['records']['current_inventory_context']:st.write(f"• {c['id']}: {c['factor']} {c['unit']} · {c['note']}")
        for note in data['records']['conflicts']:st.write('• '+note)
        st.dataframe(cost_rows({'reference_snapshot':data['records']}),hide_index=True,width='stretch')
        st.caption('지원 실적 보고액은 지급 확인액·전체 설치비·증분운영비가 아닙니다. 같은 코호트에 대응하는 보고액만 원문 산정 검토에 연결합니다.')
    with st.expander('추가비용 가정 (선택)'):
        cost=st.number_input('해당 용제 범위의 추가비용 가정 원',min_value=0.,value=None,key='vl_cost')
        cost_note=st.text_input('추가비용의 기간·항목·가격시점·근거',max_chars=4000,key='vl_cost_note')
    confirmed=st.checkbox('공개 산정·함유량·공기배출분율·지원금·가정의 경계를 확인했습니다',key='vl_confirmed')
    request=dict(question=question,mode=mode,record_id=record_id,segments=segments,context_note=context,
        incremental_cost_krw=cost,cost_note=cost_note,confirmed=confirmed)
    if st.button('선택한 VOC 조건으로 계산하기',key='vl_calculate'):
        try:st.session_state['vl_record']=assess(data,request)
        except (ValueError,TypeError,KeyError) as exc:
            st.session_state['vl_record']=None;st.error(str(exc))
    doc=st.session_state.get('vl_record')
    if doc:
        if fingerprint(doc['request'])!=fingerprint(request) or doc['data_versions']!=data['versions']:
            st.warning('조건 또는 자료가 변경되었습니다. 다시 계산해야 VOC 보고서를 받을 수 있습니다.');return
        st.subheader('3. VOC 요약과 보고서')
        st.write(summary(doc));st.dataframe(result_rows(doc),hide_index=True,width='stretch')
        if not doc['result']['complete']:st.warning('미확보 입력이 있어 전체 공기방출 VOC 변화는 미산출입니다. 확인된 소계를 전체 효과로 쓰지 않습니다.')
        with st.expander('산정행 또는 구간별 입력·방법'):
            st.dataframe([{k:display(v) for k,v in r.items()} for r in detail_rows(doc)],hide_index=True,width='stretch')
            st.write(doc['method'])
            for note in doc['limitations']:st.write('• '+note)
        a,b,c=st.columns(3)
        a.download_button('VOC HTML 보고서',html_report(doc),'voc-report.html','text/html',key='vl_html')
        b.download_button('VOC CSV 결과',csv_report(doc),'voc-results.csv','text/csv',key='vl_csv')
        c.download_button('VOC JSON 기록',dumps(doc)+'\n','voc-result.json','application/json',key='vl_json')
