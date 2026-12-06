"""Let the user verify PDF input candidates before starting a calculation."""

from hashlib import sha256
from pathlib import PureWindowsPath

import streamlit as st

from clicomap.assistant.report_attachment import MAX_ROWS, ReportInputError, calculation_question, page_range, read_report


def render(submit, *, ai_available=False):
    if st.session_state.pop('cw_report_close',False):
        st.session_state['cw_report_menu']=False
    with st.popover('PDF 첨부',icon=':material/add:',help='사업보고서 PDF 첨부',
                    type='tertiary',width=44,key='cw_report_menu',on_change='rerun'):
        st.subheader('사업보고서 PDF',anchor=False)
        report=st.file_uploader('사업보고서 PDF',type=['pdf'],max_upload_size=15,key='cw_report_pdf',
                                label_visibility='collapsed')
        if not report:
            st.session_state.pop('cw_report_candidates',None)
            return
        data=report.getvalue()
        identity=sha256(data).hexdigest()
        scope=st.text_input('읽을 PDF 쪽 범위 (선택)',placeholder='예: 57 또는 55-58',key='cw_report_page_range',
                            max_chars=16,help='PDF 뷰어에 표시되는 쪽 번호를 사용합니다.')
        selection_key=(identity,scope.strip())
        candidates=st.session_state.get('cw_report_candidates')
        if st.button('보고서에서 조건 찾기',key='cw_report_read'):
            try:
                candidates=(selection_key,read_report(data,pages=page_range(scope)))
                st.session_state['cw_report_candidates']=candidates
            except ReportInputError as error:
                st.session_state.pop('cw_report_candidates',None)
                st.warning(str(error))
                return
        if not candidates or candidates[0]!=selection_key:
            return
        rows=candidates[1]
        st.caption('페이지의 수치와 단위를 확인하고 같은 사업의 조건만 선택해 주세요.')
        if len(rows)==MAX_ROWS:
            st.caption(f'먼저 찾은 조건 {MAX_ROWS}개를 표시합니다. 필요한 항목이 빠졌다면 읽을 쪽 범위를 좁혀 주세요.')
        picked=st.multiselect('계산에 적용할 보고서 조건',range(len(rows)),
                              format_func=lambda index:f'{rows[index].page}쪽 · {rows[index].text}',
                              key=f'cw_report_picked_{identity[:12]}_{scope.strip()}')
        question=st.text_area('평가할 내용','사업보고서에 있는 정책의 비용과 기대 감축효과를 비교해줘.',
                              key='cw_report_question_'+identity[:12],max_chars=1200)
        use_ai = False
        if ai_available and picked and question.strip():
            consent_key = sha256(repr((selection_key, sorted(picked), question)).encode()).hexdigest()
            use_ai = st.checkbox(
                'AI로 선택한 조건 확인',
                key='cw_report_ai_'+consent_key,
                help='지금 선택한 행과 평가 질문을 설정된 AI 서비스로 보냅니다. PDF 파일은 이 컴퓨터에서 읽습니다.',
            )
        if st.button('선택한 조건으로 평가',type='primary',key='cw_report_apply',disabled=not picked):
            try:
                wording=calculation_question(question,[rows[index] for index in picked])
            except ReportInputError as error:
                st.warning(str(error))
                return
            st.session_state['cw_report_close']=True
            submit(wording,PureWindowsPath(report.name).name[:255].strip(),use_ai)
