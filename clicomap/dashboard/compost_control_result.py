"""Show the monthly compost outcomes and the evidence behind each boundary."""

import streamlit as st

from clicomap.reporting.compost_control import shown, validate_result


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    st.markdown(result['summary'])
    if pending := result['adapter_request']['pending']:
        st.caption(pending)
    if rows := result['tables']['계산·입력 기록']:
        with st.expander('항목별 계산값'):
            st.dataframe([{**row,'값':shown(row['값'])} for row in rows],width='stretch',hide_index=True)
    with st.expander('공개 자료와 적용 범위'):
        for item in result['limitations']:
            st.caption(item)
        for source in result['document']['source_snapshot']['sources']:
            st.markdown(f"[{source['title']}]({source['url']})")
