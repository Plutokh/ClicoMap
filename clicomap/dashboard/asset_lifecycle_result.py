"""Show the comparison and optional annual ledger in a single analysis pane."""

import streamlit as st

from clicomap.reporting.asset_lifecycle import shown, validate_result


def _table(rows,*,height='auto',all_money=False):
    if not rows:
        return
    prepared=[{key:shown(value,0 if all_money or key.endswith('(원)') else 3) if type(value) in (int,float) else value
               for key,value in row.items()} for row in rows]
    st.dataframe(prepared,hide_index=True,width='stretch',height=height)


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    st.markdown(result['summary'])
    tables=result['tables']
    compare,ledger,evidence=st.tabs(('비용 비교','연도별 지출과 회수','범위·근거'))
    with compare:
        _table(tables['대안별 비용과 가동'])
        hint='비용 구성별 현재가치 · 원 단위 반올림'
        if '주민편익' in result['adapter_request']['question'].replace(' ',''):
            hint+=' · 주민편익은 농도·노출 근거 확인이 필요합니다.'
        st.caption(hint)
        _table(tables['비용 구성별 현재가치(원)'],all_money=True)
    with ledger:
        names=list(result['document']['options'])
        choice=st.segmented_control('대안',names,default=names[0],key='lifecycle_ledger_'+result['seal'][:14]) if len(names)>1 else names[0]
        _table([row for row in tables['연도별 비용과 회수액'] if row['대안']==choice],height=270)
        st.caption('0년은 최초 설치, 이후 시점은 해당 연도 말입니다.')
    with evidence:
        for item in result['limitations']:
            st.caption(item)
        for source in result['document']['source_snapshot']['sources']:
            st.markdown(f"[{source['title']}]({source['url']})")
    if result['adapter_request']['pending']:
        with st.expander('이어서 확인할 조건'):
            st.markdown(result['adapter_request']['pending'])
