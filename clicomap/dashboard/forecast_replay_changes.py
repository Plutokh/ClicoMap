"""A compact date-by-date view for replay pairs already in the calculation."""
import streamlit as st

from clicomap.assistant.forecast_replay_diagnostics import MISSED_REASONS
from clicomap.assistant.forecast_replay_date_question import scoped_pairs, unavailable_message
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES
from clicomap.planning.forecast_replay_changes import AXES, event_delta, paired_changes


def _disposition(actions,reason):
    return ' · '.join(RESPONSE_ACTIONS[action] for action in actions) if actions else MISSED_REASONS[reason]


def render(replay, scope, identity):
    requested = scope.get('axis')
    scopes = {'payment':'releases','calendar':'availability'}
    axes = [key for key,field in scopes.items() if field in replay['request'] or requested in (key,'choice')]
    if not axes:
        return
    axis = st.segmented_control('날짜별 차이를 볼 조건',axes,format_func=lambda key:AXES[key][0],
        default=requested if requested in axes else None if requested=='choice' else axes[0],
        key='replay_delta_axis_'+identity,label_visibility='collapsed',width='stretch') if len(axes)>1 else axes[0]
    if axis is None:
        st.info('지급 일정과 운영일 중 한 조건을 선택하면 같은 날짜끼리 비교합니다.')
        return
    matched = scoped_pairs(replay,axis,scope)
    if not matched:
        st.info(unavailable_message(scope,axis))
        return
    label,base_name,alt_name,_,_ = AXES[axis]
    filters = {'event':'기준 해당일 차이','gained':'기준일 추가 대응','lost':'기준일 대응 빠짐','all':'전체 날짜 차이'}
    case_col, filter_col = st.columns([3,2]) if len(matched)>1 else (None,st)
    index = case_col.selectbox('시행안·예보·경보',range(len(matched)),
        format_func=lambda i:f'{matched[i][0]["plan"]} · {matched[i][0]["label"]} · {RESPONSE_RULES[matched[i][0]["rule"]]}',
        key='replay_delta_pair_'+axis+identity,label_visibility='collapsed') if case_col else 0
    which = filter_col.selectbox('비교 날짜',list(filters),format_func=filters.get,
        key='replay_delta_days_'+axis+identity,label_visibility='collapsed')
    pair = matched[index]
    try:
        days = paired_changes(replay,pair)
    except ValueError as exc:
        st.info(str(exc))
        return
    gained,lost,changed = event_delta(days)
    a,b = pair
    delta = b['spent_krw']-a['spent_krw']
    st.caption(f'같은 조건에서 {label}만 비교 · 기준 해당일 대응 {a["events_served"]} → {b["events_served"]}일 · '
               f'추가 {gained}일 / 빠짐 {lost}일 / 조치 변경 {changed}일 · 가정 집행액 차이 {delta:+,}원')
    if len(matched)==1:
        st.caption(f'{a["plan"]} · {a["label"]} · {RESPONSE_RULES[a["rule"]]}')
    selected = [row for row in days if which=='all' or row['event'] and (which=='event' or which==row['change'])]
    if selected:
        st.dataframe([{'날짜':row['date'],'관측 농도':row['observed'],
            base_name:_disposition(row['responses'][0],row['reasons'][0]),
            alt_name:_disposition(row['responses'][1],row['reasons'][1])} for row in selected],
            height=142,row_height=23,hide_index=True,width='stretch')
    else:
        st.info('선택한 범위에서 대응 여부나 조치가 달라진 날이 없습니다.')
