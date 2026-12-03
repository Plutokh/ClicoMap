"""Render budget bearers, service locations and depot differences as separate views."""

import streamlit as st

from clicomap.planning.shared_asset import OPTIONS
from clicomap.reporting.shared_asset import COMPARE, COST, SERVICE, SOURCE, n


def _table(rows):
    if rows:
        display=[{key:n(value) if value is None or type(value) in (int,float) else value for key,value in row.items()} for row in rows]
        st.dataframe(display,hide_index=True,width='stretch',height='auto')


def render(result):
    fields=result['adapter_request']['fields']
    work=result['document']['work']
    source=result['document']['source_snapshot']
    tables=result['tables']
    st.subheader(result['title'])
    st.markdown(result['summary'])
    cities=' · '.join(fields[key]['name'] for key in ('area_a','area_b'))
    if fields.get('intent')!='source':
        stamp=' · '+n(fields['days'])+'일' if 'days' in fields else ''
        st.caption(cities+stamp+' · 사용자 입력 시나리오')
    else:
        st.caption('공개 자료의 적용 범위 · '+cities)
    choices=[COMPARE,COST,SERVICE,SOURCE]
    preferred={'cost':COST,'source':SOURCE}.get(fields.get('intent','cost'),COMPARE)
    choices.remove(preferred)
    choices.insert(0,preferred)
    for tab,title in zip(st.tabs(choices),choices,strict=True):
        with tab:
            if title==SOURCE:
                _table(tables[title])
                for row in source['sources']:
                    st.markdown(f"[{row['title']}]({row['url']})")
            elif title==SERVICE:
                focus=OPTIONS[work['focus']]
                st.caption(focus+' · 회피·작업 및 이동 배출은 각각의 위치에 표시합니다.')
                _table([row for row in tables[title] if row['대안']==focus])
                with st.expander('두 차고지의 지역별 원장'):
                    _table(tables[title])
            else:
                _table(tables[title])
                if title==COST:
                    st.caption('공동비는 참여 도시에 나눠 표시하고 사업 전체에 한 번만 포함합니다. 이전 시설비는 입력 범위 밖입니다.')
                else:
                    st.caption('두 차고지에서 같은 장비와 청소거리를 적용합니다. 관할 밖 공차 배출은 전체 순감축에 포함됩니다.')
