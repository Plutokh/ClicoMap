"""Expose bounded budget searches without changing the saved policy."""
import csv
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_notice_search_input import BASELINE, BUDGET_BACK, MODELS
from clicomap.assistant.forecast_notice_budget_edge_input import question as edge_question
from clicomap.reporting.forecast_action_rule_replay import short_model
from clicomap.reporting.forecast_notice_budget_edge import boundaries

from .forecast_advance_models_view import _millions
from .forecast_policy_budget_view import _table, _won


def _intervals(row, settings):
    if not row['intervals']:
        if row['structural']:
            return '운영·예보 한계'
        if row['maximum_high'] is not None and row['minimum_ordinary'] is None:
            return f'고농도 최대 {row["maximum_high"]}일'
        if settings.max_ordinary is not None and row['minimum_ordinary'] is not None:
            return f'평상시 최소 {row["minimum_ordinary"]}일'
        return '검토 범위 미충족'
    first, last = row['intervals'][0]
    span = _millions(first) if first == last else f'{_millions(first)}–{_millions(last)}'
    return f'{span} 외 {len(row["intervals"]) - 1}구간' if len(row['intervals']) > 1 else span


def export(review):
    budget, settings = review['budget_review'], review['settings']
    output = StringIO(newline='')
    rows = csv.writer(output)
    rows.writerow(['후보', '공지일 조합', '예보', '예산 검토 시작(원)', '예산 검토 상한(원)', '증액 지급일',
                   '최소 고농도 대응일', '최대 평상시 대응일', '운영·예보상 고농도 상한', '운영·예보상 고농도 목표 미달',
                   '예산 범위 고농도 최대 대응일', '고농도 목표 충족 시 평상시 최소 대응일', '충족 구간 시작(원)', '충족 구간 끝(원)'])
    for case in budget['cases']:
        label = '예보 공통' if budget.get('models') else '기준 예보'
        breakdown = [(label, case)]
        if budget.get('models'):
            breakdown.extend((short_model(model), row) for model, row in case['by_model'].items())
        for label, row in breakdown:
            for first, last in row['intervals'] or [(None, None)]:
                rows.writerow([case['index'], ' / '.join(case['dates']), label, budget['lower'], budget['upper'], budget['payment_day'],
                               settings.min_high, settings.max_ordinary, row['eligible_high'], '예' if row['structural'] else '아니요',
                               row['maximum_high'], row['minimum_ordinary'], first, last])
    return output.getvalue().encode('utf-8-sig')


def _constraints(settings):
    conditions = []
    if settings.min_high is not None:
        conditions.append(f'고농도 ≥ {settings.min_high}일')
    if settings.max_ordinary is not None:
        conditions.append(f'평상시 ≤ {settings.max_ordinary}일')
    return ' · '.join(conditions)


def render(review, identity):
    from .conversation_workspace import _queue
    from .forecast_notice_search_view import _action_labels, _short
    from .forecast_record_selection import from_widget, prepare, remember

    if edge := review.get('budget_edge'):
        from .forecast_notice_budget_edge_view import render as render_edge

        render_edge(review, edge, identity)
        return
    budget = review['budget_review']
    models = budget.get('models')
    scope = f'{len(models)}개 예보 공통' if models else '기준 예보'
    minimum = budget['minimum']
    outcome = f'최소 {_won(minimum)}' if minimum is not None else '검토 범위 미충족'
    st.caption(f'{scope} · {_constraints(review["settings"])} · {outcome}')
    st.caption(f'{_won(budget["lower"])}–{_won(budget["upper"])} · 추가액 지급 {budget["payment_day"]}')
    if review.get('omitted'):
        st.caption('관측 시점 자료가 부족한 예보 · ' + ', '.join(review['omitted']))
    panel = '공지 조합별'
    evidence = review.get('forecast_evidence')
    if models or evidence:
        options = ('공지 조합별', *(['선택 조합 예보별'] if models else []), *(['예보 성능'] if evidence else []))
        default = '예보 성능' if evidence and review.get('show_forecast_evidence') else panel
        panel = st.segmented_control('증액 검토 보기', options, default=default, label_visibility='collapsed',
                                     key='notice_funding_panel_' + identity) or default
    if panel == '예보 성능':
        from .forecast_notice_skill_view import render as render_evidence

        render_evidence(evidence, identity)
        return
    cases = sorted(budget['cases'], key=lambda row: (not row['intervals'], row['intervals'][:1], row['index']))
    years = len({day[:4] for row in cases for day in row['dates']}) > 1
    st.caption('공지일 순서 · ' + ' / '.join(_action_labels(review['notices'])))
    key = 'notice_funding_case_' + identity
    values = {index: row['index'] for index, row in enumerate(cases)}
    initial = prepare(identity, 'case', key, values)
    selected = st.selectbox('예산을 볼 공지일 조합', range(len(cases)), index=initial or 0, label_visibility='collapsed',
                            format_func=lambda index: f'{cases[index]["index"]} · {_short(cases[index], years)}',
                            key=key, on_change=from_widget, args=(identity, 'case', key, values))
    remember(identity, case=cases[selected]['index'])
    if panel == '선택 조합 예보별':
        title = '예보'
        data = [(short_model(model), row) for model, row in cases[selected]['by_model'].items()]
    else:
        title = '공지일 조합'
        indices = dict.fromkeys((*range(min(2, len(cases))), selected))
        data = [(f'{cases[index]["index"]} · {_short(cases[index], years)}', cases[index]) for index in indices]
    _table([{title: label, '충족 예산 또는 미충족 사유': _intervals(row, review['settings']),
             '고농도 상한': f'{row["eligible_high"]}일'}
            for label, row in data], label='공지일과 예보별 목표 충족 예산 구간')
    st.caption('금액은 백만 원입니다. 고농도 상한은 운영일과 발동·재확인 조건으로 계산했습니다.')
    case = cases[selected]
    edges = tuple(boundaries(case, budget))
    if edges:
        download, detail, alternate, back = st.columns(4)
        with detail.popover('경계 근거'):
            selected_edge = st.selectbox('어느 예산 경계를 볼까요?', range(len(edges)),
                                        format_func=lambda index: _edge_label(edges[index]),
                                        key='notice_funding_edge_' + identity)
            edge = edges[selected_edge]
            st.button('앞뒤 예산 비교', on_click=_queue, key='notice_funding_open_edge_' + identity,
                      args=(edge_question(case['index'], edge['interval'], edge['direction']),))
    else:
        download, alternate, back = st.columns(3)
    download.download_button('CSV 저장', export(review), 'forecast-notice-budget-intervals.csv', 'text/csv',
                             key='notice_funding_csv_' + identity, on_click='ignore')
    alternate.button('기준 예보' if models else '예보별 후보', key='notice_funding_alternate_' + identity,
                     on_click=_queue, args=(BASELINE if models else MODELS,))
    back.button('공지일 조합', key='notice_funding_back_' + identity, on_click=_queue, args=(BUDGET_BACK,))


def _edge_label(edge):
    direction = '하한' if edge['direction'] == 'entry' else '상한'
    before, after = edge['amounts']
    return f'{edge["interval"]}번 구간 {direction} · {_won(before)} → {_won(after)}'
