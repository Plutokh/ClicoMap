"""Show which candidate announcement dates meet the saved policy constraints."""
import csv
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_advance_notice_input import SUMMARY
from clicomap.assistant.forecast_notice_search_input import BASELINE, MODELS
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_action_rule_replay import short_model
from clicomap.reporting.forecast_notice_search import OBJECTIVES, diagnostic_case

from .forecast_advance_models_view import _millions
from .forecast_policy_budget_view import _table, _won


def _action_labels(notices):
    return [f'{RESPONSE_ACTIONS[item.action]}({item.start})' if sum(row.action == item.action for row in notices) > 1
            else RESPONSE_ACTIONS[item.action] for item in notices]


def _short(row, include_year):
    return ' / '.join(day if include_year else day[5:] for day in row['dates'])


def scenario_question(notices, dates):
    clauses = []
    for item, announced in zip(notices, dates, strict=True):
        span = item.start if item.start == item.end else f'{item.start}부터 {item.end}까지'
        particle = '는' if item.action == 'water' else '은'
        clauses.append(f'{RESPONSE_ACTIONS[item.action]}{particle} {span} 중단한다고 {announced}에 공지해줘')
    return '; '.join(clauses)


def export(review, amount):
    stream = StringIO(newline='')
    output = csv.writer(stream)
    notices = review['notices']
    models = review.get('models')
    fields = []
    for index in range(1, len(notices) + 1):
        fields.extend(f'공지 {index} {name}' for name in ('조치', '공지일', '중단 시작일', '중단 종료일'))
    output.writerow(['구분', *(['예보'] if models else []), '비교 기준', '총예산(원)', '최소 고농도 대응일', '최대 평상시 대응일', '조건 충족', *fields,
                     '고농도 대응일', '평상시 대응일', '순집행액(원)', '공지 취소 건수', '공지 취소 비용(원)',
                     '고농도 부족일', '평상시 초과일'])
    settings = review['settings']
    cases = [('기존 일정', review['baseline']), *[(index, row) for index, row in enumerate(review['rows'], 1)]]
    for number, row in cases:
        dates = [part for item, day in zip(notices, row['dates'], strict=True)
                 for part in (RESPONSE_ACTIONS[item.action], day, item.start, item.end)]
        records = [((), row)]
        if models:
            records = [(('예보별 최저·최고',), row)]
            records.extend(((short_model(model),), row['by_model'][model]) for model in models)
        for label, record in records:
            output.writerow([number, *label, OBJECTIVES.get(settings.objective, '날짜 비교'), amount,
                             settings.min_high, settings.max_ordinary, '예' if record['feasible'] else '아니요', *dates,
                             record['high'], record['ordinary'], record['spent_krw'], record['cancelled'], record['fee_krw'],
                             record['high_gap'], record['ordinary_excess']])
    return stream.getvalue().encode('utf-8-sig')


def _caption(review, amount):
    settings = review['settings']
    constraints = []
    if settings.min_high is not None:
        constraints.append(f'고농도 ≥ {settings.min_high}일')
    if settings.max_ordinary is not None:
        constraints.append(f'평상시 ≤ {settings.max_ordinary}일')
    baseline = review['baseline']
    st.caption(f'같은 총예산 {_won(amount)} · ' + (' · '.join(constraints) if constraints else '대응일 제한 없음'))
    models = review.get('models')
    scope = f'{len(models)}개 예보 공통' if models else '기준 예보'
    lead = f'{scope} 충족 {review["feasible"]}/{len(review["rows"])}개'
    if review['tied']:
        lead += f' · {OBJECTIVES[settings.objective]} 동률 {review["tied"]}개'
    if models:
        st.caption(lead)
    else:
        st.caption(f'{lead} · 기존 고농도 {baseline["high"]}일 / 취소 비용 {_won(baseline["fee_krw"])}')


def adjustment_question(row):
    limits = []
    if row['min_high'] is not None:
        limits.append(f'고농도 최소 {row["min_high"]}일')
    if row['max_ordinary'] is not None:
        limits.append(f'평상시 최대 {row["max_ordinary"]}일')
    return '공지 후보에서 ' + ', '.join(limits)


def _adjustments(review, identity):
    rows, settings = review['relaxations'], review['settings']
    selected = 0
    if len(rows) > 1:
        selected = st.selectbox('검토할 기준 변경', range(len(rows)),
                                format_func=lambda index: adjustment_question(rows[index]).removeprefix('공지 후보에서 '),
                                label_visibility='collapsed', key='notice_search_adjustment_' + identity)
    display = []
    for index in dict.fromkeys((*range(min(2, len(rows))), selected)):
        row = rows[index]
        values = {}
        if settings.min_high is not None:
            values['고농도 하한'] = f'{settings.min_high} → {row["min_high"]}일'
        if settings.max_ordinary is not None:
            values['평상시 상한'] = f'{settings.max_ordinary} → {row["max_ordinary"]}일'
        display.append({**values, '충족 후보': f'{row["count"]}개'})
    _table(display, label='최소 기준 변경과 충족 후보 수')
    if counts := review.get('feasible_by_model'):
        zero = [short_model(model) for model, count in counts.items() if not count]
        st.caption('충족 후보가 없는 예보 · ' + ', '.join(zero) if zero else '예보별로 충족한 후보가 서로 달랐습니다.')
    st.caption('표는 같은 날짜 후보에서 목표값을 바꾼 경우입니다.')
    return adjustment_question(rows[selected])


def _cases(review, identity, panel):
    from .forecast_record_selection import from_widget, prepare, remember

    rows, notices = review['rows'], review['notices']
    models = review.get('models')
    gaps = bool(review['relaxations'] or review.get('diagnosis'))
    include_year = len({day[:4] for row in rows for day in row['dates']}) > 1
    st.caption('공지일 순서 · ' + ' / '.join(_action_labels(notices)))
    initial = diagnostic_case(review) if gaps else 0
    key = 'notice_search_case_' + identity
    values = dict(enumerate(range(1, len(rows)+1)))
    preferred = prepare(identity, 'case', key, values)
    if preferred is not None:
        initial = preferred
    selected = st.selectbox('확인할 공지일 조합', range(len(rows)), index=initial, label_visibility='collapsed',
                            format_func=lambda index: f'{index + 1} · {_short(rows[index], include_year)}',
                            key=key, on_change=from_widget, args=(identity, 'case', key, values))
    remember(identity, case=selected+1)
    if panel == '선택 조합 예보별':
        data = [(short_model(model), row) for model, row in rows[selected]['by_model'].items()]
        _results('예보', data, '선택한 공지일 조합의 예보별 대응일과 비용', gaps)
        note = '부족은 고농도, 초과는 평상시 일수입니다. ' if gaps else '같은 공지일을 모든 예보에 적용했습니다. '
    else:
        indices = tuple(dict.fromkeys((*range(min(2, len(rows))), selected)))
        data = [(f'{index + 1} · {_short(rows[index], include_year)}', rows[index]) for index in indices]
        _results('공지일 조합', data, '공지일 조합별 대응일과 비용', gaps)
        if gaps:
            note = '부족은 고농도, 초과는 평상시 일수입니다. '
        else:
            note = '고농도는 예보별 최저, 평상시와 비용은 최고값입니다. ' if models else ''
    st.caption(f'{note}금액은 백만 원입니다.')
    return scenario_question(notices, rows[selected]['dates'])


def render(value, identity):
    from .conversation_workspace import _queue

    review, amount = value['notice_search'], value['amount']
    if 'budget_review' in review:
        from .forecast_notice_funding_view import render as render_funding

        render_funding(review, identity)
        return
    models = review.get('models')
    _caption(review, amount)
    tabs = ['조합 요약']
    if review['relaxations']:
        tabs.insert(0, '조건 조정')
    if models:
        tabs.append('선택 조합 예보별')
    default = '선택 조합 예보별' if models and review.get('diagnosis') else tabs[0]
    panel = (st.segmented_control('후보 비교 보기', tabs, default=default, label_visibility='collapsed',
                                  key='notice_search_panel_' + identity) or default) if len(tabs) > 1 else default
    if panel == '조건 조정':
        question = _adjustments(review, identity)
        inspect_label = '이 기준으로 비교'
    else:
        question = _cases(review, identity, panel)
        inspect_label = '선택 조합 근거'
    if review.get('omitted'):
        st.caption('관측 시점 자료가 부족한 예보 · ' + ', '.join(review['omitted']))
    download, inspect, alternate, back = st.columns(4)
    download.download_button('CSV 저장', export(review, amount), 'forecast-notice-date-combinations.csv', 'text/csv',
                             key='notice_search_csv_' + identity, on_click='ignore')
    inspect.button(inspect_label, key='notice_search_inspect_' + identity, on_click=_queue, args=(question,))
    alternate.button('기준 예보' if models else '예보별 후보', key='notice_search_alternate_' + identity,
                     on_click=_queue, args=(BASELINE if models else MODELS,))
    back.button('중단 공지', key='notice_search_back_' + identity, on_click=_queue, args=(SUMMARY,))


def _results(heading, data, label, gaps):
    rows = []
    for name, row in data:
        condition = ({'부족 / 초과': f'{row["high_gap"]} / {row["ordinary_excess"]}'} if gaps
                     else {'충족': '예' if row['feasible'] else '미충족'})
        rows.append({heading: name, **condition, '고농도 / 평상시': f'{row["high"]} / {row["ordinary"]}',
                     '집행 / 취소': f'{_millions(row["spent_krw"])} / {_millions(row["fee_krw"])}'})
    _table(rows, label=label)
