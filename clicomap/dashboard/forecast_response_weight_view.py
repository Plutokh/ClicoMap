"""Show a burden comparison separately from policy spending."""
import csv
from fractions import Fraction
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_missed_day_question import BACK as DAY_BACK
from clicomap.assistant.forecast_response_weight_question import ASK, BACK, caption, label, peak_label, peak_pair, plan_label, weight_label
from clicomap.planning.documents import fingerprint
from clicomap.planning.forecast_response_weight import MAX_WEIGHT, review

from .forecast_policy_budget_view import _table, _won


def export(result, group, context):
    buffer = StringIO(newline='')
    rows = csv.writer(buffer)
    rows.writerow(['비교 조건', '시행안', '총예산(원)', '관측일', '관측 기준일', '구분', '가중치',
                   '예보와 경보', '기준일 미대응일', '기준 밖 대응일', '부담 점수', '가정 집행액(원)',
                   '미대응 최고 농도(µg/m³)', '미대응 최고 농도 날짜', '같은 최고 농도 일수'])
    base = [context, plan_label(group), result['budget'], group['days'], group['high']]
    def peak_fields(row):
        peak = row.get('peak') or {}
        return [peak.get('observed'), peak.get('date'), peak.get('days')]

    weight = result['weight']
    for row in group['rows']:
        rows.writerow([*base, '입력 배수' if weight is not None else '미대응 농도', caption(weight) if weight is not None else '',
                       label(row), row['missed'], row['ordinary'], caption(row['score']) if weight is not None else '',
                       row['spent_krw'], *peak_fields(row)])
    for point in group['crossings']:
        weight = point['weight']
        for row in point['leaders']:
            rows.writerow([*base, '전환점', caption(weight), label(row), row['missed'], row['ordinary'],
                           caption(weight * row['missed'] + row['ordinary']), row['spent_krw'], *peak_fields(row)])
    return buffer.getvalue().encode('utf-8-sig')


def _side(leaders, pick):
    missed = pick(row['missed'] for row in leaders)
    rows = [row for row in leaders if row['missed'] == missed]
    return label(rows[0]) + (f' 외 {len(rows) - 1}개' if len(rows) > 1 else '')


def render(doc, scope, seal, context):
    from .conversation_workspace import _queue

    identity = seal[:12] + fingerprint(scope)[:8]
    if pending:=scope.get('input_pending'):
        st.info(pending['prompt'])
        for index,choice in enumerate(pending['choices']):
            st.button(choice,key=f'weight_input_recheck_{identity}_{index}',on_click=_queue,args=(choice,))
        return
    title, back = st.columns([3, 2], vertical_alignment='center')
    notice = scope.get('notice_weight')
    notice_day = scope.get('notice_day')
    focus = scope.get('missed_day') or notice_day
    if focus:
        title.subheader('공지일 후보의 날짜별 판단' if notice_day else '미대응일 판단 근거')
    elif scope.get('missed_peak'):
        title.subheader('공지일 후보의 미대응일 농도' if notice else '미대응일 농도 비교')
    else:
        title.subheader('공지일 후보의 부담' if notice else '대응 부담 비교')
    back_label = '예보 비교로' if scope.get('notice_return') else '후보 비교로' if notice_day else '농도 비교로' if focus else '공지일 비교로' if notice else '기존 일정 보기'
    command = DAY_BACK if focus else BACK
    if notice_day:
        from clicomap.assistant.forecast_notice_day_question import BACK as NOTICE_DAY_BACK

        command = NOTICE_DAY_BACK
    back.button(back_label, on_click=_queue, args=(command,),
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
    if scope['ratio'] is None and not scope.get('missed_peak'):
        st.info(scope['issue'] or ASK)
        return
    try:
        weight = Fraction(scope['ratio']) if scope['ratio'] is not None else None
        result = review(replay, weight, rules=scope.get('rules'))
    except ValueError as exc:
        st.info(str(exc))
        return
    groups = result['groups']
    if focus:
        from .forecast_missed_day_view import render as render_day

        render_day(doc, groups[0], focus, identity, _queue)
        return
    if len(groups) > 1:
        from .forecast_record_selection import from_widget, prepare, remember

        key = 'response_weight_plan_' + identity
        preferred = prepare(identity, 'group', key, range(len(groups)))
        selected = st.selectbox('같은 시행 조건', range(len(groups)), format_func=lambda i: plan_label(groups[i]),
            index=preferred if preferred is not None else 0, label_visibility='collapsed', key=key,
            on_change=from_widget, args=(identity, 'group', key))
        remember(identity, group=selected)
    else:
        selected = 0
        st.caption(plan_label(groups[0]))
    group = groups[selected]
    st.caption(f'같은 예산 {_won(result["budget"])} · 관측 {group["days"]}일 중 기준일 {group["high"]}일')
    panel = '놓친 농도'
    ratio = caption(weight) if weight is not None else None
    if weight is not None:
        panels = ('현재 배수', '전환점', '놓친 농도')
        default = '놓친 농도' if scope.get('missed_peak') else '전환점' if scope.get('switches') else panels[0]
        from .forecast_record_selection import panel as select_panel

        panel = select_panel(identity, '대응 부담 보기', panels, default, 'response_weight_panel_' + identity)
    if panel == '놓친 농도':
        rows = group['rows']
        first, second = peak_pair(rows)
        with st.popover('비교할 예보·경보'):
            a = st.selectbox('첫 조합', range(len(rows)), index=rows.index(first), format_func=lambda i: label(rows[i]),
                             key='response_peak_first_' + identity)
            others = [index for index in range(len(rows)) if index != a]
            initial = rows.index(second)
            b = st.selectbox('둘째 조합', others, index=others.index(initial) if initial in others else 0,
                             format_func=lambda i: label(rows[i]), key='response_peak_second_' + identity)
        _table([{'예보 · 경보': label(row), '미대응 / 기준 밖': f'{row["missed"]}일 / {row["ordinary"]}일',
                 '놓친 최고 농도': peak_label(row), '모의 집행액': _won(row['spent_krw'])}
                for row in (rows[a], rows[b])], label='기준일 미대응 중 최고 관측 농도와 날짜')
    elif panel == '전환점':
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
    if panel == '놓친 농도':
        st.caption('같은 날짜의 관측과 모의 시행 기록을 사용했습니다. 날짜와 함께 왜 놓쳤는지 물을 수 있습니다.')
    else:
        st.caption(f'점수 = 기준일 미대응일 × {ratio} + 기준 밖 대응일. 배수는 질문의 가정이며 집행액은 별도입니다.')
    st.download_button('비교 CSV 저장', export(result, group, context), 'response-burden-comparison.csv', 'text/csv',
                       on_click='ignore', key='response_weight_csv_' + identity)
