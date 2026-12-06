"""Display dry-cleaning estimates and published reference figures."""

import streamlit as st

from clicomap.reporting.laundry_voc import shown, validate_result


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    st.markdown(result['summary'])
    rows = result['tables']['계산 결과']
    st.dataframe([{**row, '값': shown(row['값'])} for row in rows], width='stretch', hide_index=True,
                 height=min(248, 38+35*len(rows)))
    if pending := result['adapter_request']['pending']:
        st.caption(pending)
    with st.expander('자료와 적용 범위'):
        for source in result['document']['source_snapshot']['sources']:
            st.markdown(f"[{source['title']}]({source['url']})")
        for note in result['limitations']:
            st.caption(note)
