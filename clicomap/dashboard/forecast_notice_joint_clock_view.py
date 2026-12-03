"""Keep the four timing variants and their dated proof in separate compact panels."""
import streamlit as st

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_advance_commitment import STATUS
from clicomap.reporting.forecast_notice_clock import MODE_LABELS, describe, episode_labels
from clicomap.reporting.forecast_notice_joint_clock import SCENARIOS, export, labels

from .forecast_policy_budget_view import _table, _won
from .forecast_episode_response_view import render as render_episodes


def _dates(model, names, identity):
    rows = model['changed']
    if not rows:
        st.info('시행 판정·집행·환급이 달라진 날짜가 없습니다.')
        return
    widget = 'notice_joint_clock_date_' + identity
    index = st.selectbox('달라진 날짜와 조치', range(len(rows)),
                         format_func=lambda i: f'{rows[i]["day"]} · {RESPONSE_ACTIONS[rows[i]["action"]]}',
                         label_visibility='collapsed', key=widget)
    item = rows[index]
    st.caption(f'{item["day"]} 관측 {item["observed"]:.1f}µg/m³ · {"고농도일" if item["high"] else "평상시"}')
    records = []
    for key in SCENARIOS:
        row = item['scenarios'][key]['ledger']
        records.append({'변경안': names[key], '확정일 / 관측일': f'{row["decision_day"]} / {row["as_of"]}',
                        '판정': STATUS[row['status']], '순집행액': _won(row['spent_krw'])})
    _table(records, label='네 시점 조합의 날짜별 시행과 집행')
    from .conversation_workspace import _queue
    from .forecast_notice_clock_day_view import queue_selection

    st.button('이날 판단 근거', on_click=queue_selection, args=(widget, rows, _queue, model['name']),
              key='notice_joint_day_open_' + identity)


def render(report, identity, context=''):
    from .forecast_record_selection import prepare, from_widget, remember, panel as choose_panel
    names = labels(report)
    st.caption(f'{MODE_LABELS[report["mode"]]} · 같은 지급일과 중단 공지')
    models = {row['model']: row for row in report['models']}
    first = next(iter(models))
    if len(models)>1:
        left, right = st.columns([1,1])
        key = 'notice_joint_clock_model_' + identity
        preferred = prepare(identity, 'model', key, tuple(models))
        chosen = left.segmented_control('예보', tuple(models), default=preferred or first, format_func=lambda key: models[key]['name'],
                                        label_visibility='collapsed', key=key, on_change=from_widget, args=(identity, 'model', key))
    else:
        chosen = first
        right = st
    model = models[chosen or first]
    remember(identity, model=model['model'])
    panels = ('조합 비교', '고농도 흐름', '달라진 날') if 'episodes' in report else ('조합 비교', '달라진 날')
    default = '고농도 흐름' if report.get('episode_view') and 'episodes' in report else '조합 비교'
    with right:
        panel = choose_panel(identity, '조합 결과', panels, default, 'notice_joint_clock_panel_' + identity)
    if panel == '고농도 흐름':
        render_episodes(report['episodes'], episode_labels(report, model['model']), context, report['budget'], identity)
        return
    if panel == '달라진 날':
        _dates(model, names, identity + model['model'])
    else:
        rows = []
        for key in SCENARIOS:
            value = model['scenarios'][key]
            row = {'변경안': names[key], '고농도일': value['high'], '평상시': value['ordinary'],
                   '순집행액': _won(value['spent_krw'])}
            if report['has_target']:
                row['기존 목표'] = '충족' if model['goals'][key] else '미충족'
            rows.append(row)
        _table(rows, label='각각 또는 함께 시점을 바꾼 모의 시행 결과')
        delta = model['interaction']
        st.caption(f'동시 적용 − 개별 변화 합계 · 고농도 {delta["high"]:+d}일 · 평상시 {delta["ordinary"]:+d}일 · 순집행 {delta["spent_krw"]:+,}원')
    st.download_button('시점 조합 CSV', export(report), 'notice-clock-combinations.csv', 'text/csv', on_click='ignore',
                       key='notice_joint_clock_csv_' + identity)
    with st.expander('조치별 변경 조건'):
        for action, timing in report['timings'].items():
            before, after = describe(timing)
            st.write(f'{RESPONSE_ACTIONS[action]} · {before} → {after}')
        recheck = ' · 시행일 재확인 유지' if report['recheck'] else ''
        st.caption(f'관측 고농도일 {report["high"]}일{recheck}. 같은 날 여러 조치를 시행하면 대응 일수는 하루로 집계합니다.')
