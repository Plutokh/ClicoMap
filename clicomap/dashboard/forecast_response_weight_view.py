"""Show a burden comparison separately from policy spending."""
import csv
from fractions import Fraction
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_response_weight_question import ASK, BACK, caption, label, plan_label, weight_label
from clicomap.planning.documents import fingerprint
from clicomap.planning.forecast_response_weight import MAX_WEIGHT, review

from .forecast_policy_budget_view import _table, _won


def export(result, group, context):
    buffer = StringIO(newline='')
    rows = csv.writer(buffer)
    rows.writerow(['비교 조건', '시행안', '총예산(원)', '관측일', '관측 기준일', '구분', '가중치',
                   '예보와 경보', '기준일 미대응일', '기준 밖 대응일', '부담 점수', '가정 집행액(원)'])
    base = [context, plan_label(group), result['budget'], group['days'], group['high']]
    for row in group['rows']:
        rows.writerow([*base, '입력 배수', caption(result['weight']), label(row), row['missed'],
                       row['ordinary'], caption(row['score']), row['spent_krw']])
    for point in group['crossings']:
        weight = point['weight']
        for row in point['leaders']:
            rows.writerow([*base, '전환점', caption(weight), label(row), row['missed'], row['ordinary'],
                           caption(weight * row['missed'] + row['ordinary']), row['spent_krw']])
    return buffer.getvalue().encode('utf-8-sig')


def _side(leaders, pick):
    missed = pick(row['missed'] for row in leaders)
    rows = [row for row in leaders if row['missed'] == missed]
    return label(rows[0]) + (f' 외 {len(rows) - 1}개' if len(rows) > 1 else '')


def render(doc, scope, seal, context):
    from .conversation_workspace import _queue

    identity = seal[:12] + fingerprint(scope)[:8]
    title, back = st.columns([3, 2], vertical_alignment='center')
    notice = scope.get('notice_weight')
    title.subheader('공지일 후보의 부담' if notice else '대응 부담 비교')
    back.button('공지일 비교로' if notice else '기존 일정 보기', on_click=_queue, args=(BACK,),
                key='response_weight_back_' + identity)
    if notice:
        from .forecast_action_rule_view import _resolve_view
        from .forecast_notice_response_weight_view import render as render_notice
        from clicomap.planning.forecast_decision import label as event_label

        notice_context = f'{doc["region_name"]} · {doc["start"]}–{doc["end"]} · {event_label(doc["decision"])}'
        render_notice(doc, scope, notice_context, identity, _resolve_view, _queue)
        return
    replay = doc['policy_replay']
    st.caption(context)
    if scope['ratio'] is None:
        st.info(scope['issue'] or ASK)
        return
    try:
        result = review(replay, Fraction(scope['ratio']), rules=scope.get('rules'))
    except ValueError as exc:
        st.info(str(exc))
        return
    groups = result['groups']
    if len(groups) > 1:
        selected = st.selectbox('같은 시행 조건', range(len(groups)), format_func=lambda i: plan_label(groups[i]),
                                label_visibility='collapsed', key='response_weight_plan_' + identity)
    else:
        selected = 0
        st.caption(plan_label(groups[0]))
    group = groups[selected]
    ratio = caption(result['weight'])
    st.caption(f'같은 예산 {_won(result["budget"])} · 관측 {group["days"]}일 중 기준일 {group["high"]}일')
    panels = ('현재 배수', '전환점')
    default = '전환점' if scope.get('switches') else panels[0]
    panel = st.segmented_control('대응 부담 보기', panels, default=default, label_visibility='collapsed',
                                 key='response_weight_panel_' + identity) or default
    if panel == '전환점':
        points = group['crossings']
        if points:
            _table([{'동률 배수': weight_label(row['weight']), '낮을 때 최저': _side(row['leaders'], max),
                     '높을 때 최저': _side(row['leaders'], min)}
                    for row in points[:3]], label='최저 부담 예보·경보가 바뀌는 배수')
            if len(points) > 3:
                st.caption(f'전환점 {len(points)}개 중 앞의 3개입니다. CSV에서 모두 확인할 수 있습니다.')
        else:
            st.info(f'0배와 {MAX_WEIGHT:,}배 사이에서 최저 점수인 조합이 바뀌는 지점은 없습니다.')
    else:
        st.caption(f'{ratio}배 적용 · 최저 {caption(group["rows"][0]["score"])}점 · 공동 최저 {len(group["leaders"])}개')
        _table([{'예보 · 경보': label(row), '미대응 / 기준 밖': f'{row["missed"]}일 / {row["ordinary"]}일',
                 '부담 점수': caption(row['score']), '가정 집행액': _won(row['spent_krw'])}
                for row in group['rows'][:3]], label='같은 시행안의 예보와 경보별 부담 점수')
    st.caption(f'점수 = 기준일 미대응일 × {ratio} + 기준 밖 대응일. 배수는 질문의 가정이며 집행액은 별도입니다.')
    st.download_button('비교 CSV 저장', export(result, group, context), 'response-burden-comparison.csv', 'text/csv',
                       on_click='ignore', key='response_weight_csv_' + identity)
