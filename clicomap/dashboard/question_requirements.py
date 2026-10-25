"""Explicit output selection, never changes a policy or enables health calculations."""
import streamlit as st
from clicomap.planning.documents import fingerprint
from clicomap.planning.question_requirements import TARGETS,STATUS,infer_targets,validate_targets


def select_targets(question,mode):
    chosen=st.multiselect('답변에서 확인할 항목',list(TARGETS),default=infer_targets(question),format_func=TARGETS.get,
        key='answer_targets_'+fingerprint([question,mode]))
    st.caption('문장의 키워드로 고른 후보입니다. 원하는 항목을 수정하세요. 선택해도 정책 조건·건강 참고평가가 자동 설정되지는 않습니다.')
    if not chosen:st.info('답변 항목을 하나 이상 선택해 주세요.')
    return validate_targets(chosen) if chosen else []


def render(scope):
    st.write('**요청한 결과와 현재 답변 범위**')
    for row in scope['items']:
        st.write('**'+row['label']+' · '+STATUS[row['status']]+'**')
        st.write(row['finding']);st.caption(row['boundary'])
    with st.expander('실제 정책 판단을 위해 더 필요한 자료'):
        for row in scope['items']:
            st.write('**'+row['label']+'**')
            for note in row['required_evidence']:st.caption(note)
            for ref in row['evidence_refs']:st.caption('현재 기록의 근거: '+ref)
        st.caption(scope['note'])
