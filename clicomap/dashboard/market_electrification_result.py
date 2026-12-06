"""Present costs, fuel use and emissions without mixing their accounting boundaries."""

import streamlit as st

from clicomap.reporting.market_electrification import SECTIONS, n, validate_result


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    st.markdown(result['summary'])
    tables = result['tables']
    names = tuple(tables)
    default = SECTIONS[result['document']['focus']]
    for name,tab in zip(names,st.tabs(names,default=default if default in names else names[0]),strict=True):
        with tab:
            rows = tables[name]
            st.dataframe([{**row,'값':n(row['값'])} for row in rows],hide_index=True,width='stretch',
                         height=min(278,38+35*len(rows)))
    if result['adapter_request']['pending']:
        st.caption(result['adapter_request']['pending'])
    with st.expander('자료와 적용 범위'):
        for note in result['limitations']:
            st.caption(note)
        for source in result['document']['source_snapshot']['sources']:
            st.markdown(f"[{source['title']}]({source['url']})")
