"""One-screen response comparison between two archive input clocks."""
import streamlit as st

from clicomap.planning.forecast_decision import RESPONSE_RULES
from clicomap.reporting.forecast_replay_clock import NOTICE
from .forecast_replay_changes import _disposition


def _number(value):
    return '해당 없음' if value is None else f'{value:.2f}'


def _status(entry):
    if entry['actions'] or not entry['response']:
        return _disposition(entry['actions'],entry['reason'])
    return '대응'


def render(review,seal):
    groups=review['groups']
    a,b=st.columns([3,2])
    index=0
    if len(groups)>1:
        index=a.selectbox('같은 시행안·예보',range(len(groups)),format_func=lambda i:
            f'{groups[i]["plan_label"]} · {groups[i]["label"]} · {RESPONSE_RULES[groups[i]["rule"]]}',
            label_visibility='collapsed',key='clock_replay_group_'+seal)
    view=b.segmented_control('자료 시점 비교 결과',('대응','오차·시간','달라진 날짜'),default='대응',
        label_visibility='collapsed',key='clock_replay_view_'+seal) or '대응'
    group=groups[index]
    st.caption(f'같은 {group["days"]}일 · 관측 기준 해당일 {group["observed"]}일 · 하루 지연으로 추가 {group["gained"]}일 / 빠짐 {group["lost"]}일')
    if view=='달라진 날짜':
        rows=[{'날짜':day['date'],'관측 농도':day['observed'],
               '전날 관측까지':_status(day['before']),'이틀 전까지':_status(day['delayed'])}
              for day in group['changes'] if day['event']]
    elif view=='오차·시간':
        scores=review['quality'][group['model']]
        rows=[{'마지막 관측':label,'전체 오차':_number(scores[h]['overall']['mae']),
               '기준일 구간점수':_number(scores[h]['events']['interval_score']),
               '별도 CPU(ms)':_number(scores[h]['cpu_ms'])} for h,label in (('1','전날'),('2','이틀 전'))]
    else:
        rows=[{'마지막 관측':label,'기준일 대응':group[key]['events_served'],
               '기준 밖 대응':group[key]['non_events_served'],
               '가정 집행액(원)':group[key]['spent_krw']} for key,label in (('before','전날'),('delayed','이틀 전'))]
    if rows:
        st.dataframe(rows,height=142,row_height=23,hide_index=True,width='stretch')
    else:
        st.info('관측 기준에 해당한 날짜 중 대응이 달라진 날은 없습니다.')
    note=NOTICE
    if review['omitted']:
        note+=' 전날 기록만 보유한 예보를 제외했습니다.'
    st.caption(note)
