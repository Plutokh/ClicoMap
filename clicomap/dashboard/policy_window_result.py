"""Display the regional observations and facility records on one date axis."""

from html import escape

import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from clicomap.reporting.policy_window import SERIES, validate_result

from .theme import palette, style_fig


def figure(result):
    doc = result['document']
    rows, anchor = doc['daily'], doc['request']['anchor']
    available = [key for key in SERIES if any(row[key] is not None for row in rows)]
    if not available:
        return None
    colors = palette()
    fig = make_subplots(rows=len(available),cols=1,shared_xaxes=True,vertical_spacing=.12)
    for index,key in enumerate(available,1):
        label,unit = SERIES[key]
        fig.add_trace(go.Scatter(x=[row['date'] for row in rows],y=[row[key] for row in rows],
                                 name=label,mode='lines+markers',connectgaps=False,marker=dict(size=4),
                                 line=dict(color=colors['accent'],width=1.7),
                                 hovertemplate=f'%{{x|%Y-%m-%d}} · %{{y:.2f}} {unit}<extra>{label}</extra>'),
                      row=index,col=1)
        fig.add_vline(x=anchor,line_dash='dot',line_width=1.5,line_color=colors['text_muted'],row=index,col=1)
        axis = {'pm25':'PM2.5','wind':'풍속','activity':'처리량'}[key]
        fig.update_yaxes(title_text=f'{axis} ({unit})',title_font=dict(size=11),row=index,col=1,nticks=4)
    fig.update_xaxes(type='date',tickformat='%m-%d',nticks=8)
    fig.update_layout(height=195 if len(available)<3 else 222,showlegend=False,
                      margin=dict(l=6,r=12,b=16,t=8))
    return style_fig(fig)


def _summary(result):
    rows = result['tables']['전후 유효일 평균']
    headings = ('지표', '이전 평균', '이후 평균', '이후−이전', '이전 유효일', '이후 유효일')
    colors = palette()
    head = ''.join(f'<th scope="col">{key}</th>' for key in headings)
    body = ''
    for row in rows:
        name = escape(f"{row['지표']} · {row['단위']}")
        values = ('—' if row[key] is None else f'{row[key]:,.2f}' if key in headings[1:4] else str(row[key])
                  for key in headings[1:])
        body += f'<tr><th scope="row">{name}</th>'+''.join(f'<td>{value}</td>' for value in values)+'</tr>'
    st.html('<style>.cw-window-summary{width:100%;border-collapse:collapse;font-size:.78rem;line-height:1.3}'
            f'.cw-window-summary th,.cw-window-summary td{{padding:.25rem .36rem;border-bottom:1px solid {colors["border"]};'
            'text-align:right;font-variant-numeric:tabular-nums}.cw-window-summary th:first-child{text-align:left}'
            f'.cw-window-summary thead th{{background:{colors["surface_alt"]};color:{colors["text_muted"]}}}</style>'
            '<table class="cw-window-summary" aria-label="기준일 전후 유효일 평균"><thead><tr>'+head+
            '</tr></thead><tbody>'+body+'</tbody></table>')


def render(result):
    validate_result(result)
    doc = result['document']
    request = doc['request']
    st.subheader(request['region_name']+' · 기준일 전후 관측')
    st.caption(f"{request['first']} ~ {request['last']} · 점선 {request['anchor']} · 기준일은 이후에 포함")
    if chart := figure(result):
        st.plotly_chart(chart,theme=None,width='stretch',config={'displayModeBar':False},key='cw_policy_window')
    else:
        st.caption('이 기간에 연결된 유효 기록이 없습니다.')
    _summary(result)
    st.caption('날짜별 관측 변화입니다. 정책 효과 판정에는 별도 비교가 필요합니다.')
    with st.expander('일별 유효 상태와 출처'):
        st.caption('풍속은 시군구 재분석 평균입니다. 처리량은 선택한 호기의 공개 기록입니다.')
        st.dataframe(result['tables']['같은 날짜의 일별 기록'],hide_index=True,width='stretch',height=240)
        for source in doc['source_snapshot']['sources']:
            st.link_button(source['title'],source['url'])
