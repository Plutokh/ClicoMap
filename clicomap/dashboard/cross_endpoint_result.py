"""Keep each outcome unit visible in the comparison's first analysis panel."""

import streamlit as st

from clicomap.reporting.cross_endpoint import shown,unit_for,validate_result


def _table(rows,*,height='auto'):
    formatted=[{key:shown(value,0 if key.endswith('(원)') else 4) if value is None or type(value) in (int,float) else value
                for key,value in row.items()} for row in rows]
    st.dataframe(formatted,hide_index=True,width='stretch',height=height)


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    st.markdown(result['summary'])
    fields=result['adapter_request']['fields']
    doc=result['document']['comparison']
    focus=doc['focus']
    if fields.get('geo')=='assumed_city':
        st.caption(f"{fields['region_name']} · 시 전체를 범위로 둔 입력 시나리오")
    overview,details,evidence=st.tabs(('한눈에 비교','성과와 할인 원장','범위·출처'))
    with overview:
        if focus=='cost':
            _table(result['tables']['공통 기준의 비용'])
        else:
            rows=[{'정책':row['title'],'비용 현재가치(원)':row['cost']['value'] if row['cost'] else None,
                   '성과':row['metrics'][focus],'성과 단위':unit_for(row,focus),'단가(원 / 성과 단위)':row['ratios'][focus]}
                  for row in doc['rows'].values()]
            _table(rows)
            if focus=='exposure':
                st.caption('노출 지표는 농도 차 × 인구 × 기간이며, 화폐 편익은 별도 자료가 필요합니다.')
        _table(result['tables']['화폐 편익의 확인 상태'])
    with details:
        _table(result['tables']['지표별 성과와 단가'])
        if result['tables'].get('연도별 할인 원장'):
            _table(result['tables']['연도별 할인 원장'],height=150)
    with evidence:
        for item in result['limitations']:
            st.caption(item)
        for source in result['document']['source_snapshot']['sources']:
            st.markdown(f"[{source['title']}]({source['url']})")
    if result['adapter_request']['pending']:
        with st.expander('이어서 확인할 조건'):
            st.markdown(result['adapter_request']['pending'])
