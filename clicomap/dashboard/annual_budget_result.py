"""Put both fiscal constraints and the delayed effect above the monthly details."""

import altair as alt
import streamlit as st

from clicomap.planning.annual_budget import OPERATING, SCOPES
from clicomap.reporting.annual_budget import DIAGNOSIS, EVIDENCE, LEDGER, SUMMARY, TIMELINE, n


def _table(rows, *, height='auto'):
    if rows:
        data = [{key:n(value) if value is None or type(value) in (int,float) else value for key,value in row.items()} for row in rows]
        st.dataframe(data,hide_index=True,width='stretch',height=height)


def _monthly(rows, species, target):
    points = [row for row in rows if row['물질']==species]
    chart = alt.Chart(alt.Data(values=points)).mark_line(strokeWidth=2,point=True).encode(
        x=alt.X('월:O',title=None,axis=alt.Axis(labelAngle=0,labelExpr='slice(datum.label, 2)')),
        y=alt.Y('누적 감축(kg):Q',title=species+' 누적 kg'),
        color=alt.Color('일정:N',title=None,legend=alt.Legend(orient='bottom',direction='horizontal'),
                        scale=alt.Scale(range=['#286151','#9B6C28','#527492'])),
        tooltip=['일정:N','월:N',alt.Tooltip('월 감축(kg):Q',format=',.2f'),alt.Tooltip('누적 감축(kg):Q',format=',.2f')],
    )
    if target is not None:
        rule=alt.Chart(alt.Data(values=[{'첫해 목표(kg)':target}])).mark_rule(color='#626C68',strokeDash=[5,4]).encode(
            y=alt.Y('첫해 목표(kg):Q',title=species+' 누적 kg'),tooltip=[alt.Tooltip('첫해 목표(kg):Q',format=',.2f')],
        )
        chart=chart+rule
    st.altair_chart(chart.properties(height=175),width='stretch')


def render(result):
    work=result['document']['work']
    fields=result['adapter_request']['fields']
    tables=result['tables']
    st.subheader(result['title'])
    st.markdown(result['summary'])
    st.caption(f"{fields['region_name']} · {work['clock'][0]}~{work['clock'][-1]} · {SCOPES[fields['scope']]} · 입력 시나리오")
    st.caption(f"초기비 {n(fields['capex_limit'])}원 이하 · {OPERATING[fields['basis']]} {n(fields['opex_limit'])}원 이하")
    if work['targets']:
        st.caption('첫해 감축 목표 · '+' · '.join(f'{s} {n(goal)}kg' for s,goal in work['targets'].items()))
    preferred={'delay':TIMELINE,'evidence':EVIDENCE,'diagnosis':DIAGNOSIS}.get(fields.get('intent'),SUMMARY)
    options=[SUMMARY,TIMELINE,DIAGNOSIS,EVIDENCE]
    options.remove(preferred)
    options.insert(0,preferred)
    for tab,title in zip(st.tabs(options),options,strict=True):
        with tab:
            if title==SUMMARY:
                _table(tables[SUMMARY])
                with st.expander(LEDGER):
                    _table(tables[LEDGER],height=180)
            elif title==TIMELINE:
                _monthly(tables[TIMELINE],work['primary'],work['targets'].get(work['primary']))
            elif title==DIAGNOSIS:
                if tables[DIAGNOSIS]:
                    st.caption('나머지 조건은 유지합니다. 표시된 금액은 목표 충족 조합에서 사용한 한도입니다.')
                    _table(tables[DIAGNOSIS])
                else:
                    current=work['plans'][work['case']]
                    if current['reached']:
                        st.caption('현재 비용 한도와 일정에서 모든 입력 목표를 충족합니다.')
                    elif work['targets']:
                        st.caption('대화에서 어느 조건이 목표를 막는지 물으면 한도를 하나씩 완화해 비교합니다.')
                    else:
                        st.caption('물질별 첫해 최소 감축 목표를 입력하면 한도별 미달 원인을 비교할 수 있습니다.')
            else:
                st.caption('공개 참고값은 계산에 자동 적용되지 않습니다.')
                for item in result['document']['source_snapshot']['sources']:
                    st.markdown(f"[{item['title']}]({item['url']}) · {item['description']}")
                with st.expander('계산에 적용한 후보별 금액·현장 가정'):
                    _table(tables[EVIDENCE],height=170)
                    excluded=work['plans'][work['case']]['excluded']
                    for item in excluded:
                        st.caption(item['id'].replace(':',' ')+' · 목표 물질 계수 미확보 · '+', '.join(item['species']))
                    for line in result['limitations']:
                        st.caption(line)
