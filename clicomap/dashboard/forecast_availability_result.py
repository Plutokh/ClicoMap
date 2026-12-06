"""Put the archive status or the user's clock comparison first."""

import streamlit as st

from clicomap.reporting.forecast_availability import ARCHIVE_TABLE,CLOCK_TABLE,EVIDENCE_TABLE


def render(result):
    tables=result['tables'];doc=result['document']
    st.subheader(result['title'])
    st.write(result['summary'])
    order=[CLOCK_TABLE,ARCHIVE_TABLE,EVIDENCE_TABLE] if tables[CLOCK_TABLE] else [ARCHIVE_TABLE,CLOCK_TABLE,EVIDENCE_TABLE]
    for tab,title in zip(st.tabs(order),order,strict=True):
        with tab:
            rows=tables[title]
            if rows:
                st.dataframe(rows,hide_index=True,width='stretch',height='auto',row_height=27)
            elif title==ARCHIVE_TABLE:
                if doc['archive']['state']=='archive_unavailable':
                    st.caption('보관 전망 원장을 읽을 수 없습니다. 직접 제공한 시각은 별도로 대조할 수 있습니다.')
                else:
                    st.caption('같은 지역·날짜의 보관 전망을 연결하려면 예보 지역과 대상일을 알려주세요.')
            else:
                st.caption('당시의 발표 및 입수 시각은 보관 전망 원장에 없습니다.')
            if title==CLOCK_TABLE and rows:
                st.caption('같은 시각도 발표까지 입수로 표시합니다. 실제 모형 입력으로 쓰였는지는 실행 기록과 별도로 대조해야 합니다.')
            if title==EVIDENCE_TABLE:
                for item in doc['source_snapshot']['sources']:
                    st.markdown(f"[{item['title']}]({item['url']})")
