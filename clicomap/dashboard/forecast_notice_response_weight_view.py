"""Show the fixed-budget notice comparison and its exact switches."""
import csv
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_notice_response_weight_input import resolve
from clicomap.assistant.forecast_response_weight_question import caption, peak_label, weight_label
from clicomap.reporting.forecast_action_rule_replay import short_model

from .forecast_notice_day_view import case_label, render as render_day
from .forecast_notice_funding_view import _constraints
from .forecast_notice_search_view import _action_labels
from .forecast_notice_weight_dates_view import render as render_dates
from .forecast_policy_budget_view import _table, _won


def _model(model):
    return short_model(model) if model else '기준 예보 조합'


def _dates(row, years=False):
    return ' / '.join(day if years else day[5:] for day in row['dates'])


def export(result, context):
    buffer = StringIO(newline='')
    output = csv.writer(buffer)
    output.writerow(['검토 범위', '총예산(원)', '최소 기준일 대응', '최대 기준 밖 대응', '공지일 순서',
                     '구분', '부담 배수', '공지일 조합', '예보',
                     '기존 목표 충족', '관측 기준일', '기준일 미대응', '기준 밖 대응', '집행액(원)',
                     '예보 부담 점수', '후보 최대 부담 점수', '전환 전 최저', '전환 후 최저',
                     '미대응 최고 농도(µg/m³)', '미대응 최고 농도 날짜'])
    settings = result['settings']
    base = [context, result['budget'], settings.min_high, settings.max_ordinary,
            ' / '.join(_action_labels(result['notices']))]
    for case in result['cases']:
        for row in case['forecasts']:
            weight = result['weight']
            peak = row.get('peak') or {}
            output.writerow([*base, '입력 배수' if weight is not None else '미대응 농도',
                             caption(weight) if weight is not None else '', _dates(case, True), _model(row['model']),
                             '충족' if case['feasible'] else '미충족', result['high'], row['missed'], row['ordinary'],
                             row['spending'], caption(row['score']) if weight is not None else '',
                             caption(case['score']) if weight is not None else '', '', '', peak.get('observed'), peak.get('date')])
    labels = {row['index']: _dates(row, True) for row in result['cases']}
    for row in result['crossings']:
        output.writerow([*base, '전환점', caption(row['weight']), '', '', '', result['high'], '', '', '', '', '',
                         ' · '.join(labels[i] for i in row['below']), ' · '.join(labels[i] for i in row['above']), '', ''])
    return buffer.getvalue().encode('utf-8-sig')


def _side(indices, labels):
    return labels[indices[0]] + (f' 외 {len(indices) - 1}개' if len(indices) > 1 else '')


def _case(rows, identity, key, label, container=st):
    from .forecast_record_selection import from_widget, prepare, remember

    values = {i: row['index'] for i, row in enumerate(rows)}
    preferred = prepare(identity, 'case', key, values)
    selected = container.selectbox(label, tuple(values), index=preferred if preferred is not None else 0,
        format_func=lambda i: case_label(rows[i]), label_visibility='collapsed', key=key,
        on_change=from_widget, args=(identity, 'case', key, values))
    remember(identity, case=values[selected])
    return selected


def render(doc, scope, context, identity, resolver, queue):
    st.caption(context)
    status, value, choices = resolve(doc, scope, resolver)
    if status == 'prompt':
        st.info(value)
        columns = st.columns(len(choices)) if len(choices) > 1 else [st] * len(choices)
        for index, (column, label) in enumerate(zip(columns, choices, strict=True)):
            column.button(label, key=f'notice_weight_confirm_{identity}_{index}', on_click=queue, args=(label,))
        return
    clocks = scope['previous_choice']['action_rule_review'].get('action_clocks', {})
    actions = [f'{name} ({"전날" if clocks[item.action] == 1 else "이틀 전"})' if item.action in clocks else name
               for name, item in zip(_action_labels(value['notices']), value['notices'], strict=True)]
    constraints = _constraints(value['settings'])
    st.caption(f'총예산 {_won(value["budget"])} · 목표 충족 {len(value["eligible"])}/{len(value["cases"])}개'
               + (f' · {constraints}' if constraints else ''))
    if 'day_review' in value:
        render_day(value['day_review'], value['budget'], identity, queue)
        return
    years = len({day[:4] for row in value['cases'] for day in row['dates']}) > 1
    panel = None
    if not value['eligible']:
        st.info('이 금액에서 기존 목표를 모두 충족한 공지일 후보가 없습니다.')
    else:
        st.caption('공지일 순서 · ' + ' / '.join(actions))
        panel = '놓친 농도'
        if value['weight'] is not None:
            panels = ('현재 배수', '전환점', '예보별', '날짜·비용', '놓친 농도')
            default = ('놓친 농도' if scope.get('missed_peak') else '날짜·비용' if scope.get('compare_notice_dates')
                       else '전환점' if scope.get('switches') else panels[0])
            from .forecast_record_selection import panel as select_panel

            panel = select_panel(identity, '공지 후보 부담 보기', panels, default, 'notice_weight_panel_' + identity)
        if panel == '놓친 농도':
            rows = value['eligible']
            chooser, drill = st.columns([3, 2], vertical_alignment='center')
            selected = _case(rows, identity, 'notice_weight_peak_case_' + identity, '농도를 비교할 공지일 조합', chooser)
            drill.button('날짜 근거', on_click=queue, args=(f'후보 {rows[selected]["index"]}번 날짜 근거',),
                         key='notice_weight_peak_drill_' + identity)
            _table([{'예보': _model(row['model']), '미대응일': row['missed'], '놓친 최고 농도': peak_label(row)}
                    for row in rows[selected]['forecasts']], label='공지일 조합별 미대응 최고 관측 농도')
        if panel == '날짜·비용':
            render_dates(value, identity, context)
            return
        if panel == '전환점':
            points = value['crossings']
            if points:
                labels = {row['index']: _dates(row, years) for row in value['eligible']}
                _table([{'동률 배수': weight_label(row['weight']), '낮을 때 최저': _side(row['below'], labels),
                         '높을 때 최저': _side(row['above'], labels)} for row in points[:3]],
                       label='부담 배수에 따라 유리한 공지일 조합')
            else:
                st.info('검토한 배수 범위에서 최저 점수인 공지일 조합은 바뀌지 않습니다.')
        elif panel == '예보별':
            rows = value['eligible']
            selected = _case(rows, identity, 'notice_weight_case_' + identity, '확인할 공지일 조합')
            _table([{'예보': _model(row['model']), '미대응 / 기준 밖': f'{row["missed"]}일 / {row["ordinary"]}일',
                     '집행액': _won(row['spending'])} for row in rows[selected]['forecasts']],
                   label='선택한 공지일 조합의 예보별 대응과 집행액')
        elif panel == '현재 배수':
            st.caption(f'{weight_label(value["weight"])} 적용 · 최저 {caption(value["leaders"][0]["score"])}점'
                       f' · 공동 최저 {len(value["leaders"])}개')
            _table([{'공지일 조합': _dates(row, years), '부담 점수': caption(row['score']),
                     '최대 점수 예보': _model(row['limiting'][0]['model']) +
                     (f' 외 {len(row["limiting"]) - 1}개' if len(row['limiting']) > 1 else '')}
                    for row in value['eligible'][:3]], label='같은 예산에서 목표를 충족한 공지일 조합의 부담')
    if panel == '놓친 농도' or value['weight'] is None:
        st.caption('기준일 중 모의 대응을 놓친 날의 관측 농도입니다. 후보별 집행액은 CSV에서 확인할 수 있습니다.')
    else:
        note = '후보는 예보별 부담 점수 중 가장 큰 값으로 비교합니다. ' if value['models'] else ''
        st.caption(note + '배수는 사용자 가정입니다. 예보별 대응일과 집행액은 CSV에서 확인할 수 있습니다.')
    st.download_button('비교 CSV 저장', export(value, context), 'notice-response-burden.csv', 'text/csv',
                       on_click='ignore', key='notice_weight_csv_' + identity)
