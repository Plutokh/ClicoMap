"""Show budget and forecast evidence in the same analysis view."""
import streamlit as st


def render(result):
    st.subheader(result['title'])
    st.caption(result['summary'])
    mode = result['adapter_request']['fields']['mode']
    metrics = result['metrics']
    if metrics:
        for col,row in zip(st.columns(len(metrics)),metrics,strict=True):
            value = f'{row["value"]:,}' if isinstance(row['value'],int) else f'{row["value"]:,.2f}'
            col.metric(row['label'],f'{value} {row["unit"]}',help=row['basis'])
    if mode=='replay' and metrics:
        paired,single = result['tables']['운영안 비교']
        st.caption(f'오탐일 집행액은 동시안 {paired["오탐일 집행액(원)"]:,}원, '
                   f'하루 한 조치안 {single["오탐일 집행액(원)"]:,}원입니다.')
        tabs = st.tabs(['운영안 비교','동시안 날짜별','한 조치안 날짜별','자료·해석 범위'])
        for tab,title in zip(tabs,('운영안 비교','같은 날 두 조치 · 날짜별 모의','하루 최대 한 조치 · 날짜별 모의')):
            with tab:
                st.dataframe(result['tables'][title],hide_index=True,width='stretch',height='auto' if title=='운영안 비교' else 238)
        evidence = tabs[-1]
    elif mode=='history' and metrics:
        notice,evidence = st.tabs(['공고와 당일 관측','자료·해석 범위'])
        with notice:
            st.dataframe(result['tables']['실제 발령 공고와 당일 관측'],hide_index=True,width='stretch')
    else:
        evidence = st.container()
    with evidence:
        for note in result['limitations']:
            st.caption(note)
        for source in result['document']['source_snapshot']['sources']:
            st.link_button(source['title'],source['url'])
