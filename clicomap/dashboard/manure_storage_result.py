"""Present stage-resolved ammonia results and their local evidence requirements."""

import streamlit as st

from clicomap.reporting.manure_storage import FUNCTION, shown, validate_result


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    st.markdown(result['summary'])
    tables = result['tables']
    if candidates := tables.get('농가별 후보'):
        st.dataframe(candidates,width='stretch',hide_index=True,height=min(220,38+35*len(candidates)))
    if evidence := tables.get('필요한 자료'):
        st.dataframe(evidence,width='stretch',hide_index=True,height=212)
    if pending := result['adapter_request']['pending']:
        st.caption(pending)
    if rows := tables.get('계산·입력 기록'):
        with st.expander('계산 항목별 값'):
            st.dataframe([{**row,'값':shown(row['값'])} for row in rows],width='stretch',hide_index=True)
    with st.expander('산식과 자료 적용 범위'):
        st.caption(FUNCTION)
        for item in result['limitations']:
            st.caption(item)
        for source in result['document']['source_snapshot']['sources']:
            st.markdown(f"[{source['title']}]({source['url']})")
