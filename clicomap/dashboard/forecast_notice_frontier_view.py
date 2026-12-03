"""Inspect the same-budget notice choices and why another candidate was set aside."""
import streamlit as st

from clicomap.assistant.forecast_notice_frontier_question import ALL, ALL_MODELS, BACK
from clicomap.assistant.forecast_notice_response_weight_input import resolve
from clicomap.planning.documents import fingerprint
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, label
from clicomap.reporting.forecast_notice_frontier import LABELS, evidence, export, failure_label, model_label

from .forecast_notice_day_view import case_label
from .forecast_notice_funding_view import _constraints
from .forecast_policy_budget_view import _table, _won


def _scope_picker(available, model, identity, queue):
    if len(available) == 1:
        return
    options = (None, *available)
    chosen = st.selectbox('비교할 예보', options, index=options.index(model) if model in options else 0,
                          format_func=lambda key: '모든 예보' if key is None else model_label(key),
                          key='notice_frontier_model_' + identity)
    command = ALL_MODELS if chosen is None else f'{model_label(chosen)} 기준으로 비교'
    st.button('이 예보 범위로 보기', on_click=queue, args=(command,), key='notice_frontier_apply_model_' + identity)


def _pick_options(result, identity, queue):
    selection = st.selectbox('우선할 기준', (ALL, *LABELS.values()),
                             index=tuple((None, *LABELS)).index(result['priority']), key='notice_frontier_priority_' + identity)
    st.button('이 기준으로 보기', on_click=queue, args=(selection,), key='notice_frontier_apply_' + identity)
    _scope_picker(result['available'], result['models'][0] if len(result['models']) == 1 else None, identity, queue)


def _row(row, best):
    def span(key, formatter):
        low, high = row['bounds'][key]
        return formatter(low) if low == high else f'{formatter(low)}~{formatter(high)}'

    return {'후보': f'{row["index"]}번' + (' · 우선' if row['index'] in best else ''),
            '공지일': ' / '.join(row['dates']), '고농도 대응': span('high', lambda n: f'{n}일'),
            '평상시 시행': span('ordinary', lambda n: f'{n}일'), '순집행액': span('cost', _won)}


def _detail(result, number):
    row = result['rows'][number]
    st.caption(case_label(row))
    if not row['feasible'] and (why := failure_label(row)):
        st.caption(why)
    rows = evidence(result, number)
    if row['dominators']:
        witness = row['dominators'][0]
        st.caption(f'{witness}번으로 바꿀 때의 차이입니다. 같은 예보에서 비교했습니다.')
        table = [{'예보': model_label(model), '고농도 대응': f'{item["high"]:+}일', '평상시 시행': f'{item["ordinary"]:+}일',
                  '순집행액': f'{item["cost"]:+,}원'} for model, item in rows.items()]
    else:
        table = [{'예보': model_label(model), '고농도 대응': f'{item["high"]}일', '평상시 시행': f'{item["ordinary"]}일',
                  '순집행액': _won(item['cost'])} for model, item in rows.items()]
    _table(table, label='후보의 예보별 대응과 비용 근거')


def render(doc, choice, seal):
    from .conversation_workspace import _queue
    from .forecast_action_rule_view import _resolve_view
    from .forecast_record_selection import panel as choose_panel, prepare, from_widget, remember

    scope = choice['frontier_scope']
    identity = seal[:12] + fingerprint(scope)[:8]
    title, back = st.columns([3, 2], vertical_alignment='center')
    title.subheader('대응일과 비용의 절충')
    back.button('이전 결과로', on_click=_queue, args=(BACK,), key='notice_frontier_back_' + identity)
    context = f'{doc["region_name"]} · {doc["start"]}–{doc["end"]} · {label(doc["decision"])}'
    st.caption(context)
    status, value, choices = resolve(doc, scope, _resolve_view)
    if status == 'prompt':
        st.info(value)
        for i, command in enumerate(choices):
            st.button(command, on_click=_queue, args=(command,), key=f'notice_frontier_budget_{identity}_{i}')
        return
    view = value['frontier_review']
    if 'prompt' in view:
        st.info(view['prompt'])
        if 'available' in view:
            _scope_picker(view['available'], None, identity, _queue)
    if 'result' not in view:
        return
    result = view['result']
    names = model_label(result['models'][0]) if len(result['models']) == 1 else f'같은 예보 {len(result["models"])}개'
    constraints = _constraints(result['settings'])
    st.caption(f'총예산 {_won(result["budget"])} · {names}' + (f' · 기존 목표 {constraints}' if constraints else ''))
    controls, more = st.columns([4, 2], vertical_alignment='center')
    case = view.get('case')
    with controls:
        panel = choose_panel(identity, '절충 비교 보기', ('후보 비교', '후보 근거'),
                             '후보 근거' if case else '후보 비교', 'notice_frontier_panel_' + identity)
    with more.popover('비교 기준'):
        _pick_options(result, identity, _queue)
    if panel == '후보 근거' and result['rows']:
        keys = tuple(result['rows'])
        start = case or (result['frontier'] or keys)[0]
        key = 'notice_frontier_case_' + identity
        preferred = prepare(identity, 'case', key, keys)
        selected = st.selectbox('확인할 후보', keys, index=keys.index(preferred if preferred is not None else start),
                                format_func=lambda i: case_label(result['rows'][i]), label_visibility='collapsed',
                                key=key, on_change=from_widget, args=(identity, 'case', key))
        remember(identity, case=selected)
        _detail(result, selected)
    elif result['frontier']:
        st.caption('공지일 순서 · ' + ' / '.join(RESPONSE_ACTIONS[row.action] for row in result['notices']))
        _table([_row(result['rows'][index], result['best']) for index in result['frontier']], label='대응일과 비용 절충 후보')
        st.caption(f'서로 다른 성과·비용 조합 {result["profile_count"]}개. 같은 예보끼리 세 항목의 모의 결과를 비교했습니다.')
    else:
        st.info('이 예산에서 기존 목표를 모두 충족한 후보가 없습니다. 후보 근거에서 예보별 결과를 확인할 수 있습니다.')
    st.download_button('절충 비교 CSV', export(result, context), 'notice-response-frontier.csv', 'text/csv',
                       on_click='ignore', key='notice_frontier_export_' + identity)
