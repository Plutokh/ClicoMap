"""Show first-year plans and independent measurement outcomes."""

import streamlit as st

from clicomap.reporting.alley_policy import shown, validate_result


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    st.markdown(result['summary'])
    if options:=result['tables'].get('첫해 실행안'):
        st.dataframe(options,width='stretch',hide_index=True,height=177)
        with st.expander('금액·감축량 세부 산정'):
            st.dataframe(result['tables']['계산·입력 기록'],width='stretch',hide_index=True)
    else:
        rows=result['tables']['계산·입력 기록']
        st.dataframe([{**row,'값':shown(row['값'])} for row in rows],width='stretch',hide_index=True,
                     height=min(245,38+35*len(rows)))
    if pending:=result['adapter_request']['pending']:
        st.caption(pending)
    with st.expander('자료와 적용 범위'):
        st.caption(result['limitations'][0])
        for source in result['document']['source_snapshot']['sources']:
            st.markdown(f"[{source['title']}]({source['url']})")
