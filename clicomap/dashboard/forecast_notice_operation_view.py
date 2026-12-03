"""Show simulated operations and separate forecast scores for a notice candidate."""
import streamlit as st

from clicomap.assistant.forecast_notice_clock_question import JOINT, OPEN as CLOCK_COMPARE
from clicomap.assistant.forecast_notice_operation_question import EXPAND
from clicomap.assistant.forecast_notice_response_weight_input import resolve
from clicomap.assistant.forecast_operation_question import BACK
from clicomap.planning.documents import fingerprint
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, label
from clicomap.reporting.forecast_notice_comparison_answer import CLOCK, LABEL
from clicomap.reporting.forecast_notice_operation import export
from clicomap.reporting.forecast_paired_uncertainty import NOTE, table

from .forecast_notice_day_view import _cash_row, _choose, _signal_row, case_label
from .forecast_operation_view import PANELS, _pick_models
from .forecast_episode_response_view import render as render_episodes
from .forecast_policy_budget_view import _table, _won


def _dates(report, identity, queue):
    from .forecast_record_selection import prepare, from_widget, remember
    changed = report['changed']
    if not changed:
        st.info('조치 판정·예약·집행·환급 기록에 차이가 없습니다.')
        return
    key = 'notice_operation_date_' + identity
    preferred = prepare(identity, 'method', key, range(len(changed)))
    selected = st.selectbox('달라진 시행일과 조치', range(len(changed)), index=preferred if preferred is not None else 0, label_visibility='collapsed',
                            format_func=lambda i: f'{changed[i][0][0]} · {RESPONSE_ACTIONS[changed[i][0][1]]}',
                            key=key, on_change=from_widget, args=(identity, 'method', key))
    remember(identity, method=selected)
    (day, action), group = changed[selected]
    st.caption(f'{day} 관측 {group["observed"]:.1f}µg/m³ · 사용 관측 {group["models"][0]["ledger"]["as_of"]}')
    cash = st.toggle('예약·환급 보기', key='notice_operation_cash_' + identity)
    record = _cash_row if cash else _signal_row
    _table([record(dict(row, model_label=case['name']))
            for case, row in zip(report['cases'], group['models'], strict=True)],
           label=f'{RESPONSE_ACTIONS[action]}의 날짜별 판단과 비용')
    st.button('이날 예산 흐름', on_click=queue, args=(f'{day} {RESPONSE_ACTIONS[action]} 예산 흐름 보기',),
              key='notice_operation_cash_open_' + identity)


def _skill(report, identity, settings):
    from .forecast_record_selection import prepare, from_widget, remember
    times = report['skill']
    horizons = tuple(times)
    clock, sample = st.columns([1, 1])
    requested = settings.get('skill_horizon')
    default = requested if requested in horizons else horizons[0]
    key = 'notice_operation_clock_' + identity
    chosen = prepare(identity, 'horizon', key, horizons)
    horizon = (clock.segmented_control('예보 관측 시점', horizons, default=chosen or default, format_func=CLOCK.get,
                                   label_visibility='collapsed', key=key, on_change=from_widget, args=(identity, 'horizon', key))
               if len(horizons) > 1 else default) or default
    key = 'notice_operation_sample_' + identity
    chosen = prepare(identity, 'sample', key, (False, True))
    high = sample.segmented_control('비교할 관측일', (False, True), default=chosen if chosen is not None else settings.get('skill_high', False),
                                    format_func=lambda value: '고농도일' if value else '전체',
                                    label_visibility='collapsed', key=key, on_change=from_widget, args=(identity, 'sample', key)) or False
    remember(identity, horizon=horizon, sample=high)
    current = times[horizon]
    score = current['scores'][high]
    if not score['mae']:
        st.info('선택한 조건의 관측일이 없습니다.')
        return
    names = ' − '.join(row['name'] for row in report['cases'])
    mae = ' / '.join(f'{score["mae"][row["model"]]:.2f}' for row in report['cases'])
    st.caption(f'{CLOCK[horizon]} · {score["evidence"]["dates"]}일 · {names} · 평균절대오차 {mae}µg/m³')
    metric = settings.get('skill_metric', 'mae')
    rows = sorted(table(score['evidence']), key=lambda row: row['지표'] != LABEL[metric])
    _table(rows[:4], label='같은 관측일의 예보 점수 차이')
    speed = ' / '.join(f'{current["timing"][row["model"]]:.2f}ms' if row['model'] in current['timing'] else '미측정'
                       for row in report['cases'])
    st.caption(f'보관 CPU 추론 중앙값 {speed}. {NOTE}')


def render(doc, choice, seal):
    from .conversation_workspace import _queue
    from .forecast_action_rule_view import _resolve_view

    scope = choice['notice_scope']
    identity = seal[:12] + fingerprint(scope)[:8]
    title, back = st.columns([3, 2], vertical_alignment='center')
    title.subheader('공지 후보의 예보와 대응')
    back.button('이전 결과로', on_click=_queue, args=(BACK,), key='notice_operation_back_' + identity)
    context = f'{doc["region_name"]} · {doc["start"]}–{doc["end"]} · {label(doc["decision"])}'
    st.caption(context)
    status, value, choices = resolve(doc, scope, _resolve_view)
    if status == 'prompt':
        st.info(value)
        for i, command in enumerate(choices):
            st.button(command, on_click=_queue, args=(command,), key=f'notice_operation_budget_{identity}_{i}')
        return
    review = value['operation_review']
    st.caption(f'총예산 {_won(value["budget"])}' + (f' · {case_label(review["case"])}' if 'case' in review else ''))
    if 'prompt' in review:
        _choose(review, identity, _queue)
        if review.get('options'):
            _pick_models(review, identity, _queue, choice['forecast_operation_pair']['view'])
        elif review.get('expand'):
            st.button('공지 후보를 예보별로 계산', on_click=_queue, args=(EXPAND,), key='notice_operation_expand_' + identity)
        return
    report = review['result']
    times = [f'{RESPONSE_ACTIONS[action]} {CLOCK[h]}' for action, h in report['clocks'].items()]
    if report['recheck']:
        times.append('재확인 전날')
    st.caption('사용 예보 · ' + ' / '.join(times))
    settings = choice['forecast_operation_pair']
    default = settings['view']
    with st.container(key='cw_operation_controls'):
        controls, selector = st.columns([4, 2], vertical_alignment='center')
        from .forecast_record_selection import panel as choose_panel

        with controls:
            panel = choose_panel(identity, '공지 후보 비교 보기', tuple(PANELS), default, 'notice_operation_panel_' + identity,
                                 format_func=PANELS.get)
        with selector.popover('비교 옵션'):
            st.button('한 조치의 판단 시점', on_click=_queue, args=(CLOCK_COMPARE,), key='notice_operation_clock_compare_' + identity)
            st.button('두 조치의 판단 시점', on_click=_queue, args=(JOINT,), key='notice_operation_joint_clock_' + identity)
            _choose(dict(prompt='같은 예산에서 다른 공지일 후보 보기', candidates=review['candidates']), identity, _queue)
    if panel == 'episodes':
        names = {row['model']: row['name'] for row in report['cases']}
        render_episodes(report['episodes'], names, f'{context} · 후보 {report["case"]}번', report['budget'], identity)
        return
    if panel == 'skill':
        _skill(report, identity, settings)
    elif panel == 'dates':
        _dates(report, identity, _queue)
    else:
        _table([{'예보': row['name'], '고농도 / 평상시 대응': f'{row["served"]}/{report["high"]}일 / {row["ordinary"]}일',
                 '순집행액': _won(row['spending']), '환급 입금 / 대기': f'{_won(row["credited"])} / {_won(row["pending"])}'}
                for row in report['cases']], label='같은 예산과 공지일에서의 모의 대응과 비용')
        overlap = report['response_overlap']
        st.caption(f'고농도일 모의 대응 · 공통 {overlap["both"]}일 / 첫 예보만 {overlap["first_only"]}일 / '
                   f'둘째만 {overlap["second_only"]}일 / 둘 다 미대응 {overlap["neither"]}일')
    if report['changed']:
        st.download_button('달라진 날짜 CSV', export(report, context), 'notice-operation-dates.csv', 'text/csv',
                           on_click='ignore', key='notice_operation_csv_' + identity)
