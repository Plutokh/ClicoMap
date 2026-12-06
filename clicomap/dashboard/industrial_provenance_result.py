"""Show the requested operating change and the evidence distinction up front."""

import streamlit as st

from clicomap.reporting.industrial_provenance import EVIDENCE, LINKED, RESULTS


def render(result, *, clarification=None):
    document=result['document']
    load=document.get('mode')=='industrial_load'
    st.subheader(result['title'])
    st.write(result['summary'])
    if load and clarification:
        st.caption(clarification)
    slots=[name for name in (RESULTS,EVIDENCE,LINKED) if result['tables'][name]]
    names = {name:'가동률·제거 성능' if load and name==RESULTS else name for name in slots}
    for tab,name in zip(st.tabs(list(names.values()),default=names[document['primary']],key='industry_evidence_'+result['seal'][:12]),slots,strict=True):
        with tab:
            rows=result['tables'][name]
            if name!=RESULTS:
                if name==EVIDENCE:
                    rows=sorted(rows,key=lambda row:0 if row['원자료'] else 1 if row['구분']=='현장 근거 필요' else 2)
                st.dataframe(rows,hide_index=True,width='stretch',height=184,row_height=26,
                             column_order=('항목','원자료','값','구분','출처·용도'),
                             column_config={'원자료':st.column_config.LinkColumn('원자료',display_text='열기',width='small')})
            else:
                st.dataframe(rows,hide_index=True,width='stretch',height='auto',row_height=29)
                st.caption('제거율은 시설의 성능이며, 굴뚝 배출량은 무처리 배출량과 잔여율을 함께 반영합니다.' if load else
                           '각 가동시간에서 기준 설비 대비 감축을 비교합니다. 총먼지 참고값은 PM10·PM2.5와 구분합니다.')
