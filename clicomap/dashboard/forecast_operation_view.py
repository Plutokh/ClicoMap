"""Compact comparison of archived prediction skill and simulated dispatch."""
import streamlit as st

from clicomap.assistant.forecast_operation_question import BACK, EPISODES, OPEN, review
from clicomap.assistant.forecast_policy_replay import COMPARE_REPLAY
from clicomap.planning.documents import fingerprint
from clicomap.reporting.forecast_action_rule_replay import short_model
from clicomap.reporting.forecast_operation_comparison import STATUS, export, rows_for_dates
from clicomap.reporting.forecast_paired_uncertainty import NOTE, table

from .forecast_policy_budget_view import _table, _won
from .forecast_episode_response_view import render as render_episodes


PANELS = {'overview': '대응·비용', 'episodes': '고농도 흐름', 'dates': '달라진 날', 'skill': '오차·추론'}


def _pick_models(value, identity, queue, view='overview'):
    options, proposed = value['options'], value['proposed']
    first_col, second_col = st.columns(2)
    first = first_col.selectbox('첫 예보', options, index=options.index(proposed[0]) if proposed and proposed[0] in options else 0,
                                format_func=short_model, key='operation_first_'+identity)
    others = [model for model in options if model != first]
    second = second_col.selectbox('둘째 예보', others, format_func=short_model, key='operation_second_'+identity)
    command = EPISODES if view == 'episodes' else OPEN
    st.button('두 예보 비교', on_click=queue, args=(f'{command} {short_model(first)}와 {short_model(second)}',),
              key='operation_pair_'+identity)


def _pick_group(groups, index, identity, queue):
    with st.popover('시행안 선택'):
        selected = st.selectbox('시행안과 경보', range(len(groups)), index=index,
                                format_func=lambda i: f'{i+1}번 · {groups[i]["title"]}',
                                key='operation_group_'+identity)
        st.button('이 시행안 보기', on_click=queue, args=(f'시행안 {selected+1}번',), key='operation_confirm_'+identity)


def _dates(report, identity, queue):
    from .forecast_record_selection import prepare, from_widget, remember

    rows = report['changed']
    if not rows:
        st.info('같은 시행안에서 대응 여부나 조치가 달라진 날짜가 없습니다.')
        return
    st.caption(f'고농도일 중 첫 예보만 대응 {report["first_only"]}일 · 둘째만 대응 {report["second_only"]}일')
    key = 'operation_dates_'+identity
    options = [None, *range(len(rows))]
    preferred = prepare(identity, 'method', key, options)
    selected = st.selectbox('살펴볼 날짜', options, index=options.index(preferred),
                            format_func=lambda i: '달라진 날짜 목록' if i is None else
                            f'{rows[i]["day"]} · {rows[i]["observed"]:.1f}µg/m³',
                            label_visibility='collapsed', key=key, on_change=from_widget, args=(identity, 'method', key))
    remember(identity, method=selected)
    if selected is None:
        _table(rows_for_dates(report), label='시행 여부와 조치가 달라진 날짜')
        return
    row = rows[selected]
    st.caption(f'관측 {row["observed"]:.1f}µg/m³ · 마지막 사용 관측 {row["latest"]}')
    _table([{'예보': case['name'], '예보값(µg/m³)': f'{entry["forecast"]:.1f}', '판정': STATUS[entry['reason']],
             '집행 전 가용액': _won(entry.get('available_krw', entry['remaining_krw']) + entry['spent_krw'])}
            for case, entry in zip(report['cases'], row['alternatives'], strict=True)], label='해당일의 예보와 모의 시행')
    st.button('이날까지 예산 사용', on_click=queue, args=(f'{row["day"]} 이전 예산 사용 내역',), key='operation_cash_open_'+identity)


def render(doc, scope, seal, context):
    from .conversation_workspace import _queue

    identity = seal[:12]+'_'+fingerprint(scope)[:8]
    title, back = st.columns([3, 2], vertical_alignment='center')
    title.subheader('예보 정확도와 대응 차이')
    back.button('이전 결과로', on_click=_queue, args=(BACK,), key='operation_back_'+identity)
    st.caption(context)
    settings = scope['forecast_operation_pair']
    try:
        value = review(doc, settings)
    except ValueError as exc:
        st.info(str(exc))
        return
    if 'cash' in value:
        from .forecast_operation_cash_view import render as render_cash

        render_cash(value['cash'], identity, _queue, context)
        return
    if 'prompt' in value:
        st.info(value['prompt'])
        if value.get('options'):
            _pick_models(value, identity, _queue, settings['view'])
        elif value.get('groups'):
            _pick_group(value['groups'], 0, identity, _queue)
        elif value.get('expand'):
            st.button('예보 방법 비교', on_click=_queue, args=(COMPARE_REPLAY,), key='operation_expand_'+identity)
        return
    report = value['report']
    st.caption(f'{report["group"]} · 총예산 {_won(report["budget"])} · 관측 기준 {report["high"]}일')
    with st.container(key='cw_operation_controls'):
        controls, selector = (st, None) if len(value['groups']) == 1 else st.columns([4, 2], vertical_alignment='center')
        from .forecast_record_selection import panel as choose_panel

        with controls:
            panel = choose_panel(identity, '비교 보기', tuple(PANELS), settings['view'], 'operation_panel_'+identity, format_func=PANELS.get)
        if selector is not None:
            with selector:
                _pick_group(value['groups'], settings['index'], identity, _queue)
    if panel == 'episodes':
        names = {row['model']: row['name'] for row in report['cases']}
        render_episodes(report['episodes'], names, context, report['budget'], identity)
        return
    if panel == 'dates':
        _dates(report, identity, _queue)
    elif panel == 'skill':
        names = ' − '.join(row['name'] for row in report['cases'])
        st.caption(names + ' · 전체 관측에서 차이 계산')
        _table(table(report['evidence']), label='같은 날짜에서의 예보 점수 차이')
        times = ' / '.join(f'{row["name"]} {row["cpu_ms"]:.2f}ms' if row['cpu_ms'] is not None else f'{row["name"]} 미측정'
                           for row in report['cases'])
        st.caption(f'별도 CPU 추론 중앙값 {times}. {NOTE}')
    else:
        _table([{'예보': row['name'], '평균오차': f'{row["mae"]:.2f}µg/m³', '고농도 / 평상시 대응': f'{row["served"]}일 / {row["ordinary"]}일',
                 '모의 집행액': _won(row['spending'])} for row in report['cases']], label='같은 예산에서의 예보 정확도와 모의 대응')
        st.caption('평균오차는 전체 관측의 평균절대오차입니다. 시행일과 집행액은 입력 조건으로 계산한 모의 결과입니다.')
    st.download_button('달라진 날짜 CSV', export(report, context), 'forecast-operation-dates.csv', 'text/csv',
                       on_click='ignore', key='operation_export_'+identity)
