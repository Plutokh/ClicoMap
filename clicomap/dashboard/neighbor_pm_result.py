"""Display the paired-day observations, the comparison and source coverage."""

import altair as alt
import pandas as pd
import streamlit as st

from clicomap.planning.neighbor_pm import CITIES, GROUPS
from clicomap.reporting.neighbor_pm import OVERVIEW, SOURCES, TIMELINE, UNIT, number


def _table(rows, height='auto'):
    if rows:
        display=[{key:number(value) if type(value) is float else value for key,value in row.items()} for row in rows]
        st.dataframe(display,hide_index=True,width='stretch',height=height)


def _chart(rows):
    points=[]
    for row in rows:
        for name in ('서산','당진'):
            points.append({'날짜':row['날짜'],'측정소':name+' '+row[name+' 측정소'],UNIT:row[name+' PM2.5'],
                           '포함 상태':row['포함 상태']})
    if not any(row[UNIT] is not None for row in points):
        return
    chart=alt.Chart(pd.DataFrame(points)).mark_line(point={'size':22}).encode(
        x=alt.X('날짜:T',title=None,axis=alt.Axis(format='%m/%d',labelOverlap='greedy')),
        y=alt.Y(f'{UNIT}:Q',title=f'PM2.5 ({UNIT})',scale=alt.Scale(zero=True)),
        color=alt.Color('측정소:N',legend=alt.Legend(orient='top',title=None)),
        tooltip=[alt.Tooltip('날짜:T',format='%Y-%m-%d'),'측정소:N',alt.Tooltip(f'{UNIT}:Q',format='.2f'),'포함 상태:N'],
    ).properties(height=205)
    st.altair_chart(chart,width='stretch')


def render(result):
    fields=result['adapter_request']['fields']
    doc=result['document']
    work=doc['work']
    tables=result['tables']
    st.subheader(result['title'])
    st.markdown(result['summary'])
    if work['period']:
        label=' ~ '.join(work['period'])+f" · 한국 날짜 · PM 원자료 {work['pm_days']}/{work['days']}일"
        if work['excluded_direction']:
            label+=f" · {CITIES[work['wind_city']]} ERA5 바람 24시간 확보 {work['wind_days']}/{work['days']}일"
        st.caption(label)
    tabs=[OVERVIEW,TIMELINE,SOURCES]
    preferred={'sources':SOURCES,'timeline':TIMELINE}.get(fields.get('intent'),OVERVIEW)
    tabs.remove(preferred);tabs.insert(0,preferred)
    for tab,title in zip(st.tabs(tabs),tabs,strict=True):
        with tab:
            if title==SOURCES:
                _table(tables[title])
                for row in doc['source_snapshot']['references']:
                    st.markdown(f"[{row['label']}]({row['url']})")
            elif title==OVERVIEW:
                _table(tables[title])
                st.caption(f'농도 단위 {UNIT} · 측정소마다 유효 18시간 이상이며 두 곳 모두 있는 날짜를 비교합니다.')
            else:
                choices=[GROUPS[key][0] for key in work['groups']]
                if tables[title]:
                    selected=st.selectbox('날짜별 관측의 측정소',choices,key='cw_neighbor_pm_timeline_'+result['seal'][:12],label_visibility='collapsed')
                    rows=[row for row in tables[title] if row['그룹']==selected]
                    _chart(rows)
                    with st.expander('날짜별 표와 바람 제외 내역'):
                        _table(rows,height=260)
                else:
                    st.caption('비교할 기간을 확인하면 날짜별 관측을 표시합니다.')
