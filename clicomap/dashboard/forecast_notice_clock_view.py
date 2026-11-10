"""Compact comparison of the same candidate at two decision timings."""
import streamlit as st

from clicomap.assistant.forecast_notice_clock_question import BACK, model_command, pair_command
from clicomap.assistant.forecast_notice_clock_day_question import BACK as DAY_BACK
from clicomap.assistant.forecast_notice_response_weight_input import resolve
from clicomap.planning.documents import fingerprint
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_advance_commitment import STATUS
from clicomap.reporting.forecast_notice_clock import MODE_LABELS, describe, episode_labels, export

from .forecast_notice_day_view import _choose, case_label
from .forecast_policy_budget_view import _table, _won
from .forecast_episode_response_view import render as render_episodes


def _submit_pair(key, queue):
    pair = st.session_state[key]
    if len(pair) == 2:
        queue(pair_command(pair))


def _actions(value, identity, queue):
    if value.get('candidates') or value.get('choices'):
        _choose(value, identity, queue)
        return
    st.info(value['prompt'])
    if options := value.get('pair_options'):
        key = 'notice_joint_pair_' + identity
        chosen = st.multiselect('시점 비교 조치', options, default=value['selected'], max_selections=2,
                                format_func=RESPONSE_ACTIONS.get, key=key, label_visibility='collapsed')
        st.button('두 조치 비교', on_click=_submit_pair, args=(key,queue), key='notice_joint_submit_' + identity,
                  disabled=len(chosen)!=2)
        return
    commands = value.get('commands', ()) or tuple(model_command(item) for item in value.get('options', ()))
    for index, label in enumerate(commands):
        st.button(label.removeprefix('시점 비교 예보: '), key=f'notice_clock_clarify_{identity}_{index}',
                  on_click=queue, args=(label,))


def _dates(report, identity, queue):
    changes = report['changed']
    if not changes:
        st.info('시행 판정·집행·환급이 달라진 날짜가 없습니다.')
        return
    widget = 'notice_clock_date_' + identity
    index = st.selectbox('달라진 날짜와 조치', range(len(changes)),
                         format_func=lambda i: f'{changes[i]["day"]} · {RESPONSE_ACTIONS[changes[i]["action"]]} · {changes[i]["model"]}',
                         label_visibility='collapsed', key=widget)
    item = changes[index]
    st.caption(f'{item["day"]} 관측 {item["observed"]:.1f}µg/m³ · {"고농도일" if item["high"] else "평상시"}')
    records = []
    for key, label in (('before', '기존'), ('after', '비교')):
        part = item[key]
        row = part['ledger']
        records.append({'조건': label, '확정일 / 관측일': f'{row["decision_day"]} / {row["as_of"]}',
                        '예보값': f'{part["signal"]:.1f}', '판정': STATUS[row['status']], '순집행액': _won(row['spent_krw'])})
    _table(records, label='시점 변경 전후의 조치 판정과 비용')
    from .forecast_notice_clock_day_view import queue_selection

    st.button('이날 판단 근거', on_click=queue_selection, args=(widget, changes, queue),
              key='notice_clock_day_open_' + identity)


def render(doc, choice, seal):
    from .conversation_workspace import _queue
    from .forecast_action_rule_view import _resolve_view

    scope = choice['clock_scope']
    identity = seal[:12] + fingerprint(scope)[:8]
    title, back = st.columns([3, 2], vertical_alignment='center')
    title.subheader('판단 시점을 바꾸면')
    focus = scope.get('notice_clock', {}).get('day_focus')
    back.button('시점 비교 요약으로' if focus else '예보 비교로', on_click=_queue,
                args=(DAY_BACK if focus else BACK,), key='notice_clock_back_' + identity)
    context = f'{doc["region_name"]} · {doc["start"]}–{doc["end"]}'
    st.caption(context)
    status, value, commands = resolve(doc, scope, _resolve_view)
    if status == 'prompt':
        _actions(dict(prompt=value, commands=commands), identity, _queue)
        return
    report = value['clock_review']
    candidate = report.get('case_info')
    st.caption(f'총예산 {_won(value["budget"])}' + (f' · 기존 {case_label(candidate)}' if candidate else ''))
    if 'prompt' in report:
        _actions(report, identity, _queue)
        return
    context += f' · 공지 후보 {report["case"]}번 · {MODE_LABELS[report["mode"]]}'
    if report.get('evidence_day'):
        from .forecast_notice_clock_day_view import render as render_day

        render_day(report, identity)
        return
    if report.get('joint'):
        from .forecast_notice_joint_clock_view import render as render_joint

        render_joint(report, identity, context)
        return
    before, after = describe(report)
    st.caption(f'{RESPONSE_ACTIONS[report["action"]]} · {MODE_LABELS[report["mode"]]} · {before} → {after}')
    panels = ('대응·비용', '고농도 흐름', '달라진 날') if 'episodes' in report else ('대응·비용', '달라진 날')
    default = '고농도 흐름' if report.get('episode_view') and 'episodes' in report else '대응·비용'
    panel = st.segmented_control('시점 비교 보기', panels, default=default,
                                 label_visibility='collapsed', key='notice_clock_panel_' + identity)
    if panel == '고농도 흐름':
        render_episodes(report['episodes'], episode_labels(report), context, report['budget'], identity)
        return
    if panel == '달라진 날':
        _dates(report, identity, _queue)
    else:
        rows = []
        for model in report['models']:
            a, b = model['before'], model['after']
            row = {'예보': model['name'], '고농도일': f'{a["high"]} → {b["high"]}',
                         '평상시': f'{a["ordinary"]} → {b["ordinary"]}',
                         '순집행액': f'{_won(a["spent_krw"])} → {_won(b["spent_krw"])}'}
            if report['has_target']:
                row['변경 후 목표'] = '충족' if model['meets_after'] else '미충족'
            rows.append(row)
        _table(rows, label='같은 공지와 예산에서의 모의 시행')
        recheck = ' · 시행일 재확인 유지' if report['recheck'] else ''
        st.caption(f'관측 고농도일 {report["high"]}일 · 같은 예산 지급일·중단 공지{recheck}')
    if report['changed']:
        st.download_button('시점 차이 CSV', export(report), 'notice-clock-comparison.csv', 'text/csv',
                           on_click='ignore', key='notice_clock_csv_' + identity)
