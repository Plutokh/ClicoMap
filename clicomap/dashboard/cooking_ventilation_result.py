"""Show rankings, maintenance scenarios and measurement evidence."""

import pandas as pd
import streamlit as st

from clicomap.reporting.cooking_ventilation import shown, validate_result


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    st.markdown(result['summary'])
    rows=result['tables']['계산·입력 기록']
    st.dataframe([{**row,'값':shown(row['값'])} for row in rows],width='stretch',hide_index=True,
                 height=min(244,38+35*len(rows)))
    if arms:=result['document']['trace'].get('arms'):
        with st.expander('월별 제거효율 경로'):
            series={'경과 월':list(range(1,13))}
            for title,row in zip(('기준','대안'),arms.values(),strict=True):
                series[f'{title} {shown(row["months"])}개월']=row['monthly_pct']
            st.line_chart(pd.DataFrame(series).set_index('경과 월'),y_label='월말 제거효율(%)',height=200)
            st.caption('관리 월은 복원 직전의 효율을 표시합니다.')
    if pending:=result['adapter_request']['pending']:
        st.caption(pending)
    with st.expander('자료와 적용 범위'):
        st.caption(result['limitations'][0])
        for source in result['document']['source_snapshot']['sources']:
            st.markdown(f"[{source['title']}]({source['url']})")
