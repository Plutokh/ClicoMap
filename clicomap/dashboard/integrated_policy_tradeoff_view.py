"""Compact comparison for selected pollutants and one policy cost measure."""
import streamlit as st

from clicomap.assistant.integrated_policy_tradeoff_question import ALL, BACK, command, review
from clicomap.planning.documents import fingerprint
from clicomap.planning.integrated_policy import window
from clicomap.reporting.integrated_policy_tradeoff import COSTS, STATUS, export
from clicomap.scenarios.emission_inventory import SPECIES

from .forecast_policy_budget_view import _table


def _number(value):
    return '자료 필요' if value is None else f'{value:,.5g}'


def _controls(doc, scope, identity, queue):
    default = scope['pollutants'] or [doc['primary_pollutant']]
    pollutants = st.multiselect('비교할 배출물질', list(SPECIES), default=default, key='policy_tradeoff_species_' + identity)
    options = tuple(COSTS)
    basis = st.selectbox('비용 기준', options, index=options.index(scope['basis'] or 'net'),
                         format_func=lambda key: COSTS[key][1], key='policy_tradeoff_basis_' + identity)
    if pollutants:
        st.button('선택한 기준 비교', on_click=queue, args=(command(pollutants, basis),), key='policy_tradeoff_run_' + identity)
    if scope['pollutants'] and scope['basis'] is not None:
        options = (ALL, *(p + ' 감축 우선' for p in scope['pollutants']), COSTS[scope['basis']][1] + ' 우선')
        choice = st.selectbox('우선할 항목', options, key='policy_tradeoff_priority_' + identity)
        st.button('우선순위 적용', on_click=queue, args=(choice,), key='policy_tradeoff_apply_' + identity)


def _detail(report, identity):
    rows = report['rows']
    current = st.selectbox('근거를 확인할 후보', range(len(rows)), format_func=lambda i: rows[i]['name'],
                           label_visibility='collapsed', key='policy_tradeoff_detail_' + identity)
    row = rows[current]
    if row['issues']:
        st.caption(STATUS[row['status']] + ' · ' + ' / '.join(row['issues']))
    if row['better']:
        choices = ', '.join(rows[index - 1]['name'] for index in row['better'])
        st.caption(f'같은 기준에서 모두 같거나 나은 대안 · {choices}')
    _table([{'물질': item, '순감축량(t)': _number(value), '근거 구분': row['evidence'][item][0],
             '근거': row['evidence'][item][1]} for item, value in row['amounts'].items()], label='물질별 배출 근거')


def render(doc, scope, queue):
    identity = fingerprint(scope)[:12]
    title, back = st.columns([3, 2], vertical_alignment='center')
    title.subheader('감축량과 비용 비교')
    back.button('원래 결과로', on_click=queue, args=(BACK,), key='policy_tradeoff_back_' + identity)
    request = doc['request']
    budget = f'예산 {_number(request["budget_million"])}백만원' if request['budget_million'] is not None else '예산 한도 없음'
    start, end = window(request)
    st.caption(f'{request["region_name"]} · {start}–{end} · {budget} · {request["price_year"]}년 가격')
    report = review(doc, scope)
    if 'prompt' in report:
        st.info(report['prompt'])
        _controls(doc, scope, identity, queue)
        return
    controls, more = st.columns([4, 2], vertical_alignment='center')
    panel = controls.segmented_control('비교 보기', ('후보 비교', '근거 보기'), default='후보 비교',
                                       label_visibility='collapsed', key='policy_tradeoff_panel_' + identity)
    with more.popover('비교 기준'):
        _controls(doc, scope, identity, queue)
    if panel == '근거 보기':
        _detail(report, identity)
    else:
        chosen = report['pollutants']
        if len(chosen) > 2:
            focus = st.selectbox('표에 표시할 물질', chosen, label_visibility='collapsed', key='policy_tradeoff_focus_' + identity)
            shown = [focus]
        else:
            shown = chosen
        rows = report['rows']
        order = report['frontier'] + [row['index'] for row in rows if row['index'] not in report['frontier']]
        _table([{'후보': row['name'], **{item + ' (t)': _number(row['amounts'][item]) for item in shown},
                 report['cost_label'] + ' (백만원)': _number(row['cost']),
                 '판정': ('우선 검토' if i in report['best'] else STATUS[row['status']])}
                for i in order for row in [rows[i - 1]]], label='선택한 배출 감축량과 비용')
        criteria = ' · '.join(chosen)
        st.caption(f'{criteria} 순감축량을 각각 비교했습니다. 음수는 배출 증가입니다.' +
                   (f' 자료 확인이 필요한 후보 {report["pending"]}개는 우선순위 보류입니다.' if report['pending'] else ''))
    st.download_button('감축·비용 비교 CSV', export(doc, report), 'policy-emissions-cost-tradeoff.csv', 'text/csv',
                       on_click='ignore', key='policy_tradeoff_csv_' + identity)
