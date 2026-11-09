"""Show the exact budget required by the selected response goals."""
import csv
from html import escape
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_policy_budget_question import BACK, COMPARE_TOP_UP, CONFIRM_LAST, CONFIRM_SHARED, KEEP_TOP_UP, resolve
from clicomap.assistant.forecast_policy_choice_question import CONFIRM_METHODS
from clicomap.planning.documents import fingerprint
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES
from clicomap.planning.forecast_funding_schedule import SHARED_ACCOUNT


def render(replay, scope, seal, context):
    from .conversation_workspace import _queue

    identity = seal[:12] + fingerprint(scope)[:8]
    heading, link = st.columns([3, 2], vertical_alignment='center')
    heading.subheader('공통 보충 규칙 비교' if scope.get('compare_top_up') else '목표를 충족하는 최소 예산')
    link.button('기존 일정 보기', key='replay_budget_back_' + identity, on_click=_queue, args=(BACK,), width='stretch')
    st.caption(context)
    try:
        status, value = resolve(replay, scope)
        if status == 'rule':
            rule = st.selectbox('비교할 경보 기준', replay['request']['rules'], format_func=RESPONSE_RULES.get,
                                index=None, key='replay_budget_rule_' + identity, placeholder='경보 기준 선택')
            if rule is not None:
                status, value = resolve(replay, scope, rule=rule)
    except ValueError as exc:
        st.info(str(exc))
        return
    if status == 'comparison':
        _comparison(value, context, identity, _queue)
        return
    if status != 'result':
        st.info(value)
        confirmations = {'payment': ('마지막 지급액만 조정', CONFIRM_LAST),
                         'funding': ('전용액 유지 · 공통액만 조정', CONFIRM_SHARED),
                         'methods': ('연결된 예보 모두로 계산', CONFIRM_METHODS)}
        if status in confirmations:
            label, text = confirmations[status]
            st.button(label, key='replay_budget_confirm_' + identity, on_click=_queue, args=(text,), width='stretch')
        return
    result = value
    qualifier = f' · 기준 밖 {result["max_ordinary"]}일 이하' if result['max_ordinary'] is not None else ''
    st.caption(f'고농도일 {result["target"]}일 이상{qualifier} · 예보 {len(result["methods"])}개 · 검토 {result["lower"]:,}–{result["upper"]:,}원')
    if result['reserved']:
        fixed = ' · '.join(f'{action} {_won(amount)}' for action, amount in result['reserved'].items())
        top_up = '공통 보충 허용' if result['top_up'] else '지정 조치는 전용 재원만 사용'
        timing = f' · {result["final_payment"]} 공통 지급액만 조정' if result['final_payment'] else ''
        st.caption(f'고정 전용액 {fixed} · {top_up}{timing}')
    elif result['final_payment']:
        st.caption(f'마지막 지급일 {result["final_payment"]}의 금액만 바꿨습니다. 해당 지급을 생략하는 경우도 포함합니다.')
    display = st.segmented_control('최소 예산 결과', ('시행안 비교', '가능 예산', '예보별 집행'), default='시행안 비교',
                                   key='replay_budget_display_' + identity, label_visibility='collapsed')
    if display in ('가능 예산', '예보별 집행'):
        viable = [row for row in result['rows'] if row['first_budget'] is not None]
        if not viable:
            st.info('목표를 모두 충족한 시행안이 없습니다.')
            return
        selected = st.selectbox('시행안 선택', viable, format_func=lambda row: row['plan'],
                                key='replay_budget_plan_' + identity, label_visibility='collapsed')
        if display == '가능 예산':
            rows = [{'최소 예산': _won(start), '최대 예산': _won(end)} for start, end in selected['intervals']]
        else:
            rows = [{'예보': method, '고농도일': f'{value.events}일', '기준 밖': f'{value.ordinary}일', '가정 집행액': _spending(value)}
                    for method, value in selected['by_method'].items()]
    else:
        rows = []
        for row in result['rows']:
            first = row['first_budget']
            support = (f'{_won(first)}부터 {row["first_range_end"]:,}원까지 · {len(row["intervals"])}구간'
                       if first is not None else f'상한에서 고농도일 최소 {row["worst_events_at_cap"]}일 · 기준 밖 최대 {row["worst_ordinary_at_cap"]}일')
            minimum = _won(first)
            if result['reserved'] and first is not None:
                minimum += f' (공통 {_won(first - result["reserve_total"])})'
            rows.append({'시행안': row['plan'], '최소 총예산': minimum, '목표 충족 구간': support})
    _table(rows)
    st.caption('고농도일은 과거 관측으로 판정했습니다. 집행액은 가정 단가와 날짜순 시행의 계산값입니다.')
    save = st
    if result['reserved']:
        save, compare = st.columns(2)
        compare.button('공통 보충 비교', key='replay_budget_topup_' + identity, on_click=_queue, args=(COMPARE_TOP_UP,), width='stretch')
    save.download_button('최소 예산 결과 저장', csv_report(result, f'{context} · {RESPONSE_RULES[result["rule"]]}'),
                         'minimum-response-budget.csv', 'text/csv', key='replay_budget_export_' + identity, on_click='ignore')


def _comparison(comparison, context, identity, queue):
    cases = comparison['cases']
    basis = cases[0]
    ordinary = f' · 평상시 {basis["max_ordinary"]}일 이하' if basis['max_ordinary'] is not None else ''
    st.caption(f'고농도일 {basis["target"]}일 이상{ordinary} · 예보 {len(basis["methods"])}개 · 검토 {_won(basis["lower"])}–{_won(basis["upper"])}')
    fixed = ' · '.join(f'{action} {_won(amount)}' for action, amount in basis['reserved'].items())
    timing = f' · {basis["final_payment"]} 공통 지급액만 조정' if basis['final_payment'] else ''
    st.caption(f'고정 전용액 {fixed}{timing}')
    view = st.segmented_control('공통 보충 비교 보기', ('최소 예산', '같은 예산'), default='최소 예산',
                                key='budget_topup_view_' + identity, label_visibility='collapsed')
    methods = basis['methods']
    method = methods[0]
    if view == '같은 예산' and len(methods) > 1:
        method = st.selectbox('예보', methods, key='budget_topup_model_' + identity, label_visibility='collapsed')
    rows = []
    for case in cases:
        label = _top_up_label(case, comparison['confirmed'])
        row = case['rows'][0]
        if view == '같은 예산':
            outcome = row['by_method_at_cap'][method]
            rows.append({'공통 보충': label, '고농도일 / 평상시': f'{outcome.events}일 / {outcome.ordinary}일',
                         '가정 집행액': _spending(outcome)})
        else:
            least = row['first_budget']
            rows.append({'공통 보충': label, '최소 총예산': _won(least),
                         '그중 공통 예산': _won(least - case['reserve_total'] if least is not None else None)})
    if view == '같은 예산':
        st.caption(f'같은 총예산 {_won(basis["upper"])} · {method}')
    _table(rows)
    save, back = st.columns(2)
    save.download_button('비교 결과 저장', comparison_csv(comparison, f'{context} · {RESPONSE_RULES[basis["rule"]]}'),
                         'reserve-top-up-comparison.csv', 'text/csv', key='budget_topup_export_' + identity, on_click='ignore')
    back.button('기존 보충 규칙', key='budget_topup_back_' + identity, on_click=queue, args=(KEEP_TOP_UP,), width='stretch')


def _top_up_label(case, confirmed):
    label = '허용' if case['top_up'] else '제한'
    return label + (' · 기존' if case['top_up'] == confirmed else '')


def comparison_csv(comparison, context):
    buffer = StringIO(newline='')
    writer = csv.writer(buffer)
    writer.writerow(['비교 조건', '공통 보충', '최소 고농도 대응일', '최대 평상시 대응일', '전용액(원)', '고정 지급(날짜·재원·원)',
                     '조정 공통 지급일', '최소 총예산(원)', '최소 공통액(원)', '목표 충족 예산 구간(원)', '같은 총예산(원)', '예보',
                     '고농도 대응일', '평상시 대응일', '가정 공통 집행액(원)', '가정 전용 집행액(원)'])
    for case in comparison['cases']:
        row = case['rows'][0]
        minimum = row['first_budget']
        common = minimum - case['reserve_total'] if minimum is not None else None
        intervals = ' · '.join(f'{a}–{b}' for a, b in row['intervals'])
        for method, outcome in row['by_method_at_cap'].items():
            shared = dict(outcome.funding_spent)[SHARED_ACCOUNT]
            writer.writerow([context, _top_up_label(case, comparison['confirmed']), case['target'], case['max_ordinary'],
                             case['reserve_total'], _fixed_schedule(case), case['final_payment'], minimum, common, intervals,
                             case['upper'], method, outcome.events, outcome.ordinary, shared, outcome.spent - shared])
    return buffer.getvalue().encode('utf-8-sig')


def _won(value):
    return '충족 안 됨' if value is None else f'{value:,}원'


def _spending(value):
    if not value.funding_spent:
        return _won(value.spent)
    shared = dict(value.funding_spent)[SHARED_ACCOUNT]
    return f'{_won(value.spent)} (공통 {_won(shared)} · 전용 {_won(value.spent - shared)})'


def _table(rows):
    with st.container(key='cw_replay_budget_grid'):
        st.dataframe(rows, height=142, row_height=23, hide_index=True, width='stretch')
    headers = ''.join(f'<th scope="col">{escape(label)}</th>' for label in rows[0])
    body = ''.join('<tr>' + ''.join(f'<td>{escape(str(value))}</td>' for value in row.values()) + '</tr>' for row in rows)
    st.html(f'<div class="cw-tradeoff-mobile cw-replay-budget-mobile"><table aria-label="최소 예산 비교"><thead><tr>{headers}</tr></thead><tbody>{body}</tbody></table></div>')


def csv_report(result, context):
    buffer = StringIO(newline='')
    writer = csv.writer(buffer)
    headers = ['비교 조건', '최소 고농도 대응일', '최대 기준 밖 대응일', '검토 하한(원)', '검토 상한(원)',
               '금액을 바꾼 지급일', '구분', '시행안', '예산 시작(원)', '예산 끝(원)', '예보',
               '고농도 대응일', '기준 밖 대응일', '가정 집행액(원)']
    fixed = result.get('reserved')
    if fixed:
        headers += ['고정 전용액(조치별 원)', '고정 지급(날짜·재원·원)', '공통 보충', '최소 공통 예산(원)',
                    '가정 공통 집행액(원)', '가정 전용 집행액(조치별 원)']
    writer.writerow(headers)
    condition = [context, result['target'], result['max_ordinary'], result['lower'], result['upper'], result['final_payment']]
    fixed_schedule = _fixed_schedule(result)

    def funding(row, outcome=None):
        if not fixed:
            return []
        budget = row['first_budget']
        spent = dict(outcome.funding_spent) if outcome else {}
        return [_account_text(fixed), fixed_schedule, '허용' if result['top_up'] else '제한',
                budget - result['reserve_total'] if budget is not None else '', spent.get(SHARED_ACCOUNT, ''),
                _account_text({RESPONSE_ACTIONS[action]: amount for action, amount in spent.items() if action != SHARED_ACCOUNT})]

    for row in result['rows']:
        plan = row['plan']
        if not row['intervals']:
            writer.writerow([*condition, '목표 미충족 · 상한에서의 범위', plan, result['upper'], result['upper'], '',
                             row['worst_events_at_cap'], row['worst_ordinary_at_cap'], '', *funding(row)])
        for start, end in row['intervals']:
            writer.writerow([*condition, '목표 충족 구간', plan, start, end, '', '', '', '', *funding(row)])
        for method, outcome in row['by_method'].items():
            budget = row['first_budget']
            writer.writerow([*condition, '최소 예산에서의 가상 집행', plan, budget, budget, method,
                             outcome.events, outcome.ordinary, outcome.spent, *funding(row, outcome)])
    return buffer.getvalue().encode('utf-8-sig')


def _account_text(amounts):
    return ' · '.join(f'{action}={value}' for action, value in amounts.items())


def _fixed_schedule(result):
    return ' · '.join(f'{row["date"]} {RESPONSE_ACTIONS.get(row["account"], "공통")}={row["amount_krw"]}'
                      for row in result.get('fixed_releases', [])) or '시작일 전액'
