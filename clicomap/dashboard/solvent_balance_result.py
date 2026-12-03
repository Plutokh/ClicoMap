"""Keep solvent quantities and incomplete comparisons easy to distinguish."""

import streamlit as st

from clicomap.reporting.solvent_balance import SOURCES, shown, validate_result


def _table(rows):
    columns = [key for key in rows[0] if any(row[key] is not None for row in rows)]
    st.dataframe([{key: value if isinstance(value, str) else shown(value) for key in columns for value in (row[key],)}
                  for row in rows], width='stretch', hide_index=True)


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    first = result['summary'].splitlines()
    st.markdown(' · '.join(f'**{line}**' for line in first[:2]))
    if any(row['source'] == 'activity' for row in result['document']['rows'].values()):
        st.caption('작업량 시나리오 · 입력한 재고와 폐용제 반출량을 적용했습니다.')
    comparison, flow, evidence = st.tabs(('연간 비교', '투입부터 배출까지', '범위·출처'))
    with comparison:
        _table(result['tables']['대안별 연간 비교'])
        if result['adapter_request']['pending']:
            with st.expander('아직 필요한 장부값'):
                st.markdown(result['adapter_request']['pending'])
    with flow:
        _table(result['tables']['연간 VOC 흐름'])
        st.caption('내부 재사용은 공정 안에 남는 흐름입니다. 외부 반출량과 별개로 비교합니다.')
    with evidence:
        for line in result['limitations']:
            st.caption(line)
        for label, url in SOURCES:
            st.markdown(f'[{label}]({url})')
