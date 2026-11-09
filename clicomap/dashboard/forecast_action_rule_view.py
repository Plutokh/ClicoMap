"""Compact views for action-specific thresholds, budget intervals and matched dates."""
import csv
from io import StringIO

import streamlit as st

from clicomap.assistant import forecast_action_rule_question as intake
from clicomap.planning.documents import fingerprint
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES, label as decision_label
from clicomap.reporting.forecast_action_rule_replay import CUSTOM, date_evidence
from clicomap.reporting.forecast_vote_budget import outcome_at_budget, outcome_status

from .forecast_policy_budget_view import _table, _won


_REASON = intake.ACTION_OUTCOMES


def _actions(keys):
    return ' · '.join(RESPONSE_ACTIONS[key] for key in keys) or '미대응'


def report(status, value, context):
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    result = value if status == 'summary' else value['result']
    common = [context, result['plan'], result['selected']]
    base = ['비교 조건', '시행안', '사용 예보']
    if status == 'dates':
        headers = ['예산(원)', '공통 기준', '조치별 기준', '날짜', '관측 PM2.5', '고농도일', '조치', '공통 판정', '조치별 판정',
                   '공통 집행 가능액(원)', '조치별 집행 가능액(원)', '공통 당일 집행액(원)', '조치별 당일 집행액(원)',
                   '사용 가능 관측일', '공통 실측 분류 기준', '조치 발동 기준', '조치 하루 비용(원)', '조치 변경 근거',
                   '공통 경보 값 종류', '공통 경보 값(µg/m³)', '공통 동의 수', '공통 필요 동의 수',
                   '조치별 경보 값 종류', '조치별 경보 값(µg/m³)', '조치별 동의 수', '조치별 필요 동의 수',
                   '조치별 사용 가능 관측일']
        writer.writerow([*base, *headers])
        reference = result['variants'][value['reference']]
        configured = result['variants'][CUSTOM]
        labels = [reference['label'], configured['label']]
        for row in value['rows']:
            before, after = row['old'], row['new']
            for key in result['actions']:
                evidence = date_evidence(result, value['reference'], row, key)
                sides = [evidence['before'], evidence['after']]
                signals = [item for side in sides for item in
                           (RESPONSE_RULES[side['field']], side['forecast'], side['votes'], side['required'])]
                writer.writerow([*common, result['budget'], *labels, row['date'], row['observed'], '예' if row['event'] else '아니요',
                    RESPONSE_ACTIONS[key], _REASON[before['actions'][key]], _REASON[after['actions'][key]],
                    before['action_cash'].get(key, {}).get('available_krw'), after['action_cash'].get(key, {}).get('available_krw'),
                    before['spent_krw'], after['spent_krw'], evidence['before']['as_of'], result['event_label'],
                    evidence['trigger'], evidence['cost'], _REASON.get(evidence['cause'], ''), *signals, evidence['after']['as_of']])
    elif status == 'summary':
        writer.writerow([*base, '경보 기준', '예산 한도(원)', '관측 고농도일', '고농도 대응일', '평상시 대응일', '가정 집행액(원)'])
        for row in result['variants'].values():
            stats = row['stats']
            writer.writerow([*common, row['label'], result['budget'], stats['observed_events'],
                stats['events_served'], stats['non_events_served'], stats['spent_krw']])
    else:
        budget = value['budget']
        fixed = ' · '.join(f'{row["date"]} {row["account"]} {row["amount_krw"]:,}원' for row in budget['fixed_releases'])
        writer.writerow([*base, '경보 기준', '최소 고농도 대응', '최대 평상시 대응', '조정 지급일', '고정 지급',
                         '예산 시작(원)', '예산 끝(원)', '시작 예산 고농도 대응일', '시작 예산 평상시 대응일', '시작 예산 집행액(원)', '판정'])
        for row in budget['methods'].values():
            current = value['current']
            ranges = [(current, current)] if current is not None else row['intervals']
            common_row = [*common, row['label'], budget['target'], budget['max_ordinary'], budget['final_payment'], fixed]
            if not ranges:
                writer.writerow([*common_row, '', '', '', '', '', '검토 범위 내 미충족'])
            for lower, upper in ranges:
                outcome = outcome_at_budget(row, lower)
                writer.writerow([*common_row, lower, upper, outcome.events, outcome.ordinary, outcome.spent,
                                 outcome_status(outcome, budget['target'], budget['max_ordinary'])])
    return stream.getvalue().encode('utf-8-sig')


def _summary(result):
    st.caption(f'같은 예산 {_won(result["budget"])} · 실측 고농도 {result["variants"][CUSTOM]["stats"]["observed_events"]}일')
    _table([{'기준': '조치별 기준' if key == CUSTOM else row['label'],
             '고농도 / 평상시': f'{row["stats"]["events_served"]} / {row["stats"]["non_events_served"]}일',
             '가정 집행액': _won(row['stats']['spent_krw'])} for key, row in result['variants'].items()],
           label='공통 경보와 조치별 경보 결과')


def _budget(value):
    budget, current = value['budget'], value['current']
    custom_label = intake.configured_label(value['result'])
    if budget['target'] is not None:
        goal = f'고농도일 {budget["target"]}일 이상'
        if budget['max_ordinary'] is not None:
            goal += f' · 평상시 {budget["max_ordinary"]}일 이하'
        st.caption(goal)
    if current is None:
        rows = []
        for key, row in budget['methods'].items():
            span = row['intervals'][0] if row['intervals'] else None
            rows.append({'기준': custom_label if key == CUSTOM else row['label'],
                         '최소 예산': _won(span[0] if span else None),
                         '첫 구간 끝': _won(span[1]) if span else '—'})
        _table(rows, label='경보 기준별 최소 예산')
    else:
        st.caption(f'같은 예산 {_won(current)}')
        rows = []
        for key, row in budget['methods'].items():
            stats = outcome_at_budget(row, current)
            rows.append({'기준': custom_label if key == CUSTOM else row['label'],
                         '고농도 / 평상시': f'{stats.events} / {stats.ordinary}일', '가정 집행액': _won(stats.spent)})
        _table(rows, label='같은 예산의 경보 기준별 결과')
    if budget['final_payment']:
        st.caption(f'{budget["final_payment"]} 공통 지급액만 조정 · 전체 구간은 CSV에 있습니다.')


def _date_cell(side, show_as_of):
    available = f' · 가능 {_won(side["available"])}' if side['available'] is not None else ''
    last_obs = f' · 관측 {side["as_of"][5:]}까지' if show_as_of else ''
    return f'{_REASON[side["status"]]} · {intake.date_signal(side)}{last_obs}{available}'


def _date_details(value):
    day, result = value['focus'], value['result']
    show_as_of = result['action_clocks'] is not None
    observation = f' · 사용 관측 {day["latest_observation_date"]}까지' if not show_as_of else ''
    st.caption(f'{day["date"]} 실측 {day["observed"]:.2f}µg/m³{observation}')
    reference = result['variants'][value['reference']]['label']
    st.caption(f'{reference}와 비교 · 실측 고농도 {result["event_label"]} · 예산 {_won(result["budget"])}')
    if not value['rows']:
        st.info('이날 시행한 조치는 두 방식에서 같습니다.')
        return
    row, = value['rows']
    evidence = {action: date_evidence(result, value['reference'], row, action) for action in result['actions']}
    _table([{'조치 · 발동 기준': f'{RESPONSE_ACTIONS[action]} · {proof["trigger"]} · {_won(proof["cost"])}',
             '공통': _date_cell(proof['before'], show_as_of), '조치별': _date_cell(proof['after'], show_as_of)}
            for action, proof in evidence.items() if proof['changed']], label='날짜별 예보와 집행 근거')


def _visible_dates(rows):
    return sorted(rows, key=lambda row: (not row['event'], row['date']))[:3]


def _date_buttons(value, queue, identity):
    if 'focus' in value:
        st.columns(2)[0].button(intake.DATE_LIST, key='action_rule_date_list_' + identity,
                                on_click=queue, args=(intake.DATE_LIST,), width='stretch')
        return
    dates = _visible_dates(value['rows'])
    for slot, row in zip(st.columns(max(2, len(dates))), dates):
        day = row['date']
        slot.button(f'{day[5:]} 근거', key=f'action_rule_date_{identity}_{day}', on_click=queue,
                    args=(f'{day} 근거 보기',), width='stretch')


def _dates(value):
    if 'focus' in value:
        _date_details(value)
        return
    rows = value['rows']
    result = value['result']
    reference = result['variants'][value['reference']]['label']
    st.caption(f'{_won(result["budget"])} · {reference} 비교 · 다른 날짜 {len(rows)}일'
               f' · 관측 고농도 {sum(row["event"] for row in rows)}일')
    if not rows:
        st.info('두 기준으로 대응한 날짜와 조치가 같습니다.')
        return
    selected = _visible_dates(rows)
    entries = []
    for row in selected:
        reasons = {date_evidence(result, value['reference'], row, key)['cause'] for key in result['actions']}
        entries.append({'날짜 · 실측': f'{row["date"]} · {row["observed"]:.2f}',
                        '공통 → 조치별': f'{_actions(row["before"])} → {_actions(row["after"])}',
                        '달라진 근거': ' · '.join(label for key, label in _REASON.items() if key in reasons)})
    _table(entries, label='경보 기준에 따라 조치가 달라진 날')


def _resolve_view(doc, choice, choice_digest=None):
    from .conversation_workspace import NOTICE_BUDGET_VIEW_CACHE

    scope = choice['action_rule_review']
    advance = scope.get('advance') or {}
    session = st.session_state
    fixed_case = 'notice_case_amount' in advance
    if (scope['view'] != 'advance' or not advance.get('notice_search_query')
            or (advance.get('notice_budget') is None and not fixed_case)):
        session.pop(NOTICE_BUDGET_VIEW_CACHE, None)
        return intake.resolve(doc, choice)

    # Only the last successful render in this session is reused. The document
    # contents and the complete choice, including the boundary, identify it.
    key = (session.get('cw_thread_id'), fingerprint(doc), choice_digest or fingerprint(choice), id(intake.resolve))
    cached = session.get(NOTICE_BUDGET_VIEW_CACHE)
    if cached is not None and cached[0] == key:
        return cached[1]
    session.pop(NOTICE_BUDGET_VIEW_CACHE, None)
    resolved = intake.resolve(doc, choice)
    search = resolved[1].get('notice_search') if resolved[0] == 'advance' else None
    if search is not None and (fixed_case or 'budget_review' in search):
        session[NOTICE_BUDGET_VIEW_CACHE] = (key, resolved)
    return resolved


def render(doc, choice, seal, context):
    from .conversation_workspace import _queue

    choice_digest = fingerprint(choice)
    identity = seal[:12] + '_' + choice_digest[:8]
    title, back = st.columns([3, 2], vertical_alignment='center')
    scope = choice['action_rule_review']
    clock_view = 'action_clocks' in scope
    model_view = 'action_models' in scope
    if clock_view:
        context = f'{doc["region_name"]} · {doc["start"]}–{doc["end"]} · {decision_label(doc["decision"])}'
    heading = intake.clock_input.OPEN if clock_view else '조치별 예보 비교' if model_view else '조치별 경보 기준'
    if scope['view'] == 'advance':
        advance = scope['advance']
        heading = intake.advance_input.OPEN
        if advance.get('notice_search_query'):
            heading = intake.advance_input.notice_search_input.OPEN
        elif advance.get('notice_query'):
            heading = (intake.advance_input.notice_input.MODELS if advance.get('notice_models')
                       else '중단 공지 시점 비교')
        elif pause := advance.get('pause_view'):
            heading = (intake.advance_input.PAUSE_MODELS if pause == 'models' and not advance.get('focus_date')
                       else intake.advance_input.PAUSE_COMPARISON)
        elif advance.get('model_review') and not advance.get('focus_date'):
            heading = intake.advance_input.MODEL_COMPARISON
    title.subheader(heading)
    back.button('이전 결과', key='action_rule_back_' + identity, on_click=_queue, args=(intake.BACK,), width='stretch')
    st.caption(context)
    status, value, choices = _resolve_view(doc, choice, choice_digest)
    if status == 'prompt':
        st.info(value)
        if choices:
            for index, label in enumerate(choices):
                st.button(label, key=f'action_rule_confirm_{identity}_{index}', on_click=_queue, args=(label,))
        return
    if status == 'advance':
        from .forecast_advance_view import render as render_advance
        render_advance(value, identity)
        return
    result = value if status == 'summary' else value['result']
    if model_view or clock_view:
        from .forecast_action_source_view import render as render_sources
        render_sources(status, value, context, identity)
        return
    st.caption(f'{result["plan"]} · {result["selected"]}')
    st.caption(result['variants'][CUSTOM]['label'])
    if status == 'summary':
        _summary(result)
    elif status == 'dates':
        _dates(value)
    else:
        _budget(value)
    st.caption('관측으로 고농도일을 분류하고, 대응과 비용은 입력 조건으로 재현했습니다.')
    if status == 'summary':
        left, right, sources = st.columns(3)
        sources.button('조치별 예보', key='action_rule_models_' + identity, on_click=_queue,
                       args=(intake.source_input.OPEN,), width='stretch')
        left.button('최소 예산', key='action_rule_min_' + identity, on_click=_queue, args=(intake.MINIMUM,), width='stretch')
        reference = result['base_rule'] if result['base_rule'] in intake.DATES else 'point'
        right.button('바뀐 날짜', key='action_rule_dates_' + identity, on_click=_queue, args=(intake.DATES[reference],), width='stretch')
    elif status == 'dates' and (value['rows'] or 'focus' in value):
        _date_buttons(value, _queue, identity)
    else:
        st.button('대응·비용 비교', key='action_rule_summary_' + identity, on_click=_queue, args=(intake.SUMMARY,), width='stretch')
    st.download_button('CSV 저장', report(status, value, context), f'forecast-action-rules-{status}.csv',
                       'text/csv', key='action_rule_csv_' + identity, on_click='ignore')
    if status == 'summary':
        st.button('조치별 관측 시점', key='action_rule_clock_' + identity, on_click=_queue, args=(intake.clock_input.OPEN,))
