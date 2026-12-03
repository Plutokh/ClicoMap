"""Show the worked traffic comparison and evidence together."""

import streamlit as st

from clicomap.reporting.lez_window import number


def render(result):
    st.subheader(result['title'])
    st.caption(result['summary'])
    metrics = result['metrics']
    if metrics:
        for col,row in zip(st.columns(len(metrics)),metrics,strict=True):
            col.metric(row['label'],f'{number(row["value"])} {row["unit"]}',help=row['basis'])
    tables = result['tables']
    titles = [name for name in ('차종별 통행과 도로 합계','대입식','시간별 관측','차종·용도별 등록 원장') if name in tables]
    tabs = st.tabs([*titles,'자료·해석 범위']) if titles else [st.container()]
    for title,tab in zip(titles,tabs):
        with tab:
            st.dataframe(tables[title],hide_index=True,width='stretch',height=220,row_height=30)
    with tabs[-1]:
        for note in result['limitations']:
            st.caption(note)
        for source in result['document']['source_snapshot']['sources']:
            st.link_button(source['title'],source['url'])
