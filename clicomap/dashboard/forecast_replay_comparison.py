"""Compact model comparison within a replay's common operating plan."""
from html import escape

import streamlit as st

from clicomap.reporting.forecast_replay_comparison import CRITERIA, HEADINGS, INTERVAL_SCOPE, TIMING_SCOPE, comparison_rows


MOBILE_HEADERS = {
    'decision': ('예보 방법','대응일 / 기준 밖','가정 집행액 (백만원)','구간점수 / 추론(ms)'),
    'accuracy': ('예보 방법','전체 오차 / 포함','기준일 오차 / 포함','기준일 폭 / 구간점수'),
    'runtime': ('예보 방법','1건 중앙값(ms)','1건 상위 5% 경계(ms)','24건 중앙값(ms)'),
}


def _mobile_table(rows,view):
    heading=''.join(f'<th scope="col">{escape(label)}</th>' for label in MOBILE_HEADERS[view])
    body=[]
    for row in rows:
        method=row['예보 방법'].split('·',1)[0]
        if view=='decision':
            million=f"{row['가정 집행액(원)']/1_000_000:,.6f}".rstrip('0').rstrip('.')
            cells=((row['기준일 대응'],row['기준 밖 대응일']), (million,),
                   (row['기준일 구간점수'],row['1건 추론(ms)']))
        elif view=='accuracy':
            cells=((row['전체 평균절대오차'],row['전체 범위 포함']), (row['기준일 평균절대오차'],row['기준일 포함']),
                   (row['기준일 평균 폭'],row['기준일 구간점수']))
        else:
            cells=((row['1건 중앙값(ms)'],), (row['1건 상위 5% 경계(ms)'],), (row['24건 묶음 중앙값(ms)'],))
        values=''.join('<td>'+'<br>'.join(escape(str(value)) for value in cell)+'</td>' for cell in cells)
        body.append(f'<tr><th scope="row">{escape(method)}</th>{values}</tr>')
    return (f'<div class="cw-tradeoff-mobile cw-replay-model-mobile"><table aria-label="예보별 {HEADINGS[view]} 비교">'
            f'<thead><tr>{heading}</tr></thead><tbody>{"".join(body)}</tbody></table></div>')


def render_comparison(comparison, seal, *, budget_krw):
    groups=comparison['groups']
    group=groups[0]
    with st.container(key='cw_replay_model_controls'):
        scope,metric_view=st.columns([3,2],vertical_alignment='bottom')
        if len(groups)>1:
            index=scope.selectbox('시행안과 경보',range(len(groups)),format_func=lambda i:groups[i]['scope'],key='replay_model_group_'+seal)
            group=groups[index]
        else:
            scope.caption(group['scope'])
        view=metric_view.segmented_control('비교 지표',list(HEADINGS),format_func=HEADINGS.get,default=comparison['view'],
                                           key='replay_model_metrics_'+seal) or 'decision'
    st.caption(f"같은 {group['observed_days']}일 · 관측 기준 해당일 {group['event_days']}일 · 총예산 {budget_krw:,}원")
    rows=comparison_rows(comparison,group,view)
    with st.container(key='cw_replay_model_grid'):
        st.dataframe(rows,height=170,row_height=23,hide_index=True,width='stretch')
    st.html(_mobile_table(rows,view))
    st.caption({'decision':CRITERIA,'accuracy':INTERVAL_SCOPE,'runtime':TIMING_SCOPE}[view])
