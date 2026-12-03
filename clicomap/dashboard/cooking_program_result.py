"""Focused first screen for budget, process mass and exposure evidence."""

import streamlit as st

from clicomap.reporting.cooking_program import DUCT_TAB, DUCT_TABLE, shown, validate_result


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    st.markdown(result['summary'])
    doc=result['document']
    if doc['focus']=='지원 예산' and result['adapter_request']['fields'].get('split_requested'):
        cost=doc['trace']['cost']
        amounts=('점포당 공공지원금','점주 연간 필터비','지원점포 연간 필터비')
        values=(cost['grant'],cost['filter_y'],cost['filter_total'])
        details=[f'{name} **{shown(value)}원**' for name,value in zip(amounts,values,strict=True)
                 if value is not None and name not in result['summary']]
        if details:
            st.markdown(' · '.join(details))
    duct_mode = 'duct_reference' in doc['trace']
    effect_tab = DUCT_TAB if duct_mode and doc['focus']!='조리시간과 감축' else '조리시간과 감축'
    names=('지원 예산',effect_tab,'농도 근거','출처')
    tabs=st.tabs(names,default=doc['focus'])
    titles=(('설치 지원과 점주 부담',),(DUCT_TABLE,) if effect_tab==DUCT_TAB else ('조리시간별 질량 흐름',),
            ('입력한 농도 비교','공개 덕트 입·출구 관측'))
    alternatives=('먼저 대상 점포, 예산 범위와 점포당 보조금을 확인해 주세요.',
                  '조리시간, 발생량, 포집률과 질량 제거율이 확인되면 표시합니다.',
                  '덕트와 보행자 높이의 관측은 각각 확인합니다.')
    for tab, tables, no_data in zip(tabs[:3],titles,alternatives,strict=True):
        with tab:
            present=[title for title in tables if result['tables'].get(title)]
            for title in present:
                rows=result['tables'][title]
                keys=[key for key in rows[0] if not all(row[key] is None for row in rows)] if title==DUCT_TABLE else rows[0]
                st.dataframe([{key:shown(row[key]) if type(row[key]) in (int,float) else row[key] for key in keys} for row in rows],
                             hide_index=True,width='stretch',height=min(250,38+35*len(rows)))
            if not present:
                st.caption('원육 종류·조리 방식·연간 조리량을 확인하면 덕트 질량을 표시합니다.' if tables==(DUCT_TABLE,) else no_data)
    with tabs[2]:
        st.caption('장치 전후 수치와 보행자 높이 전후 차는 관측 지점과 단위가 다릅니다. 주민 노출에는 체류시간과 별도 비교 자료가 필요합니다.')
    with tabs[3]:
        for line in result['limitations']:
            st.caption(line)
        for row in doc['source_snapshot']['sources']:
            st.markdown(f"[{row['title']}]({row['url']})")
    if result['adapter_request']['pending']:
        with st.expander('이어서 확인할 조건'):
            st.markdown(result['adapter_request']['pending'])
