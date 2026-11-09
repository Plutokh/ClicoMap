"""Show the exact budget required by the selected response goals."""
import csv
from html import escape
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_policy_budget_question import BACK, COMPARE_TOP_UP, CONFIRM_LAST, CONFIRM_SHARED, KEEP_TOP_UP, forecast_sets_error, resolve
from clicomap.assistant.forecast_policy_choice_question import CONFIRM_METHODS
from clicomap.assistant.forecast_replay_rule_question import CONFIRM_RULES
from clicomap.planning.documents import fingerprint
from clicomap.planning.forecast_budget_review import forecast_scope_example, forecast_budget_limits, forecast_budget_plan, forecast_scope_rows, forecast_set_rows, forecast_sets_at_budget, tradeoff_option
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES
from clicomap.planning.forecast_funding_schedule import SHARED_ACCOUNT


def _budget_identity(seal, scope):
    return seal[:12] + fingerprint({key: value for key, value in scope.items() if key != 'budget_plan'})[:8]


def _remember_forecast_selection(identity, key, presets=None, explain=False):
    """Carry the visible selection into chat, including a local view of history."""
    archive = st.session_state.get('cw_open_analysis')
    state = archive['state'] if archive else st.session_state.get('cw_state', {})
    context = state.get('forecast_context') or {}
    current = context.get('replay_choice')
    seal = (state.get('result') or {}).get('seal')
    chosen = st.session_state.get(key)
    if (chosen is None or not current or not seal or _budget_identity(seal, current) != identity
            or presets is not None and chosen not in presets):
        return
    scope = dict(current)
    if presets is None:
        scope['budget_plan'] = chosen
    else:
        scope.update(budget_focus='same_budget', same_budget=presets[chosen])
        if explain:
            scope.setdefault('same_budget_detail', 'ALL')
        else:
            scope.pop('same_budget_detail', None)
    context['replay_choice'] = scope


def render(replay, scope, seal, context):
    from .conversation_workspace import _queue

    identity = _budget_identity(seal, scope)
    heading, link = st.columns([3, 2], vertical_alignment='center')
    rule_comparison = bool(scope.get('budget_rules'))
    title = '경보 기준별 최소 예산' if rule_comparison else '목표를 충족하는 최소 예산'
    if scope.get('budget_focus') == 'same_budget':
        title = '같은 예산의 예보 조합 비교'
    elif scope.get('budget_focus') == 'forecast_sets' and not rule_comparison:
        title = '예보 조합별 최소 예산'
    heading.subheader('공통 보충 규칙 비교' if scope.get('compare_top_up') else title)
    link.button('경보 비교로 돌아가기' if rule_comparison else '기존 일정 보기', key='replay_budget_back_' + identity,
                on_click=_queue, args=(BACK,), width='stretch')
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
    if status == 'forecast_rule':
        st.info(value)
        rules = replay['request']['rules']
        for column, key in zip(st.columns(len(rules)), rules, strict=True):
            label = RESPONSE_RULES[key]
            column.button(label, key=f'forecast_budget_rule_{identity}_{key}', on_click=_queue,
                          args=(label,), width='stretch')
        return
    if status == 'forecast_budgets':
        first, = value['cases']
        ordinary = f' · 평상시 {first["max_ordinary"]}일 이하' if first['max_ordinary'] is not None else ''
        st.caption(f'{RESPONSE_RULES[first["rule"]]} 기준 · 고농도일 {first["target"]}일 이상{ordinary} · 한도 {_won(first["upper"])}')
        _forecast_sets_view(value, context, identity, scope, replay.get('comparison'))
        return
    if status == 'rule_budgets':
        _rule_budgets(value, context, identity, scope, replay.get('comparison'))
        return
    if status != 'result':
        st.info(value)
        confirmations = {'payment': ('마지막 지급액만 조정', CONFIRM_LAST),
                         'funding': ('전용액 유지 · 공통액만 조정', CONFIRM_SHARED),
                         'methods': ('연결된 예보 모두로 계산', CONFIRM_METHODS),
                         'alert_rules': ('같은 조건에서 두 기준 계산', CONFIRM_RULES)}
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


def _rule_budgets(comparison, context, identity, scope, evidence=None):
    focus = scope.get('budget_focus')
    cases = comparison['cases']
    first = cases[0]
    ordinary = f' · 평상시 {first["max_ordinary"]}일 이하' if first['max_ordinary'] is not None else ''
    st.caption(f'고농도일 {first["target"]}일 이상{ordinary} · 예보 {len(first["methods"])}개 · 예산 한도 {_won(first["upper"])}')
    diagnostic = '미충족 이유' if comparison['common'][0]['first_budget'] is None else '조건별 한계'
    views = ['기준별 최소', '어느 기준에서도', diagnostic]
    if len(first['methods']) > 1 or focus in ('forecast_sets', 'same_budget'):
        views.append('예보 범위')
    default = diagnostic if focus else views[0]
    if focus in ('forecast_scope', 'forecast_sets', 'same_budget') and '예보 범위' in views:
        default = '예보 범위'
    view = st.segmented_control('두 경보 기준의 최소 예산', views, default=default,
                                key='rule_budget_view_' + identity, label_visibility='collapsed')
    if view == '예보 범위':
        if focus in ('forecast_sets', 'same_budget'):
            _forecast_sets_view(comparison, context, identity, scope, evidence)
        else:
            _forecast_scope_view(comparison, context, identity, scope.get('omitted_forecast'))
        return
    if view == diagnostic:
        _rule_budget_diagnostics(comparison, context, identity, focus)
        return
    if view == '어느 기준에서도':
        rows = []
        for row in comparison['common']:
            ranges = row['intervals']
            end = _won(ranges[0][1]) if ranges else '—'
            rows.append({'같은 시행안': row['plan'], '최소 총예산': _won(row['first_budget']),
                         '첫 구간 상한': end + (f' 외 {len(ranges) - 1}개' if len(ranges) > 1 else '')})
        note = '같은 시행안과 예산이 두 경보 기준과 선택한 모든 예보에서 목표를 충족해야 합니다.'
    else:
        rows = []
        for case in cases:
            minimum = case['rows'][0]['first_budget']
            plans = ' · '.join(row['plan'] for row in case['rows'] if minimum is not None and row['first_budget'] == minimum)
            rows.append({'경보 기준': RESPONSE_RULES[case['rule']], '최소 총예산': _won(minimum), '시행안': plans or '—'})
        note = '경보 기준마다 가장 적은 예산으로 목표를 충족하는 시행안을 표시합니다.'
    _table(rows)
    st.caption(note)
    st.download_button('경보별 예산 저장', rule_budget_csv(comparison, context), 'alert-rule-budgets.csv', 'text/csv',
                       key='rule_budget_export_' + identity, on_click='ignore')


def _forecast_sets_view(comparison, context, identity, scope, evidence):
    if error := forecast_sets_error(scope):
        st.info(error)
        return
    plans = comparison['common']
    try:
        plan = forecast_budget_plan(comparison, scope.get('budget_plan'))
    except ValueError as exc:
        st.info(str(exc))
        return
    if len(plans) > 1:
        choices = {row['plan_id']: row['plan'] for row in plans}
        key = 'rule_budget_sets_plan_' + identity
        plan_id = st.selectbox('시행안', list(choices), index=list(choices).index(plan['plan_id']), format_func=choices.get,
                               key=key, label_visibility='collapsed', on_change=_remember_forecast_selection, args=(identity, key))
        plan = forecast_budget_plan(comparison, plan_id)
    try:
        cases = forecast_set_rows(plan, scope['forecast_sets'])
    except ValueError as exc:
        st.info(str(exc))
        return
    stats = (evidence or {}).get('methods', {})
    distinct = list(dict.fromkeys(model for case in cases for model in case['models']))
    options = ['최소 예산', '같은 예산', '판정 근거']
    if all(model in stats for model in distinct):
        options.append('예보 근거')
    default = '최소 예산'
    if scope.get('budget_focus') == 'same_budget':
        default = '판정 근거' if scope.get('same_budget_detail') else '같은 예산'
    detail = st.segmented_control('예보 조합 비교 항목', options, default=default,
                                  key='rule_budget_sets_detail_' + identity, label_visibility='collapsed')
    if detail == '예보 근거':
        _forecast_sets_evidence(cases, stats, identity)
        return
    if detail in ('같은 예산', '판정 근거'):
        _forecast_same_budget(comparison, plan, cases, context, identity, scope, explain=detail == '판정 근거')
        return
    rows = []
    for case in cases:
        spans = case['intervals']
        label = ' · '.join(_short_method(method) for method in case['kept'])
        rows.append({'조합과 포함 예보': f'{case["group"]} · {label}',
                     '최소 총예산': _won(spans[0][0] if spans else None),
                     '가능 구간': f'{len(spans)}개' if spans else '—'})
    _table(rows)
    rule = '두 경보 기준' if len(comparison['cases']) == 2 else RESPONSE_RULES[comparison['cases'][0]['rule']] + ' 기준'
    st.caption(f'지급·운영 조건을 유지하고, 각 조합의 모든 예보가 {rule}에서 목표를 충족하는 예산을 비교했습니다.')
    st.download_button('조합별 예산 저장', forecast_scope_csv(comparison, plan, cases, context),
                       'forecast-set-budgets.csv', 'text/csv', key='rule_budget_sets_export_' + identity, on_click='ignore')


def _forecast_same_budget(comparison, plan, cases, context, identity, scope, *, explain=False):
    presets = {f'{case["group"]}의 최소 예산': {'reference':case['group']} for case in cases if case['intervals']}
    presets['현재 예산 한도'] = {'reference':'cap'}
    request = scope.get('same_budget')
    needs_budget = request is None or request == {'reference':'choose'}
    if request is not None and not needs_budget and request not in presets.values():
        reference = request.get('reference')
        label = f'{reference}의 최소 예산' if reference in ('A', 'B') else '질문에서 지정한 예산'
        presets = {label:request, **presets}
    names = list(presets)
    default = None if needs_budget else next((i for i,name in enumerate(names) if presets[name]==request), 0)
    key = 'rule_budget_same_reference_' + identity
    chosen = st.selectbox('비교 기준 예산', names, index=default, key=key, placeholder='비교할 예산 선택',
                          label_visibility='collapsed', on_change=_remember_forecast_selection,
                          args=(identity, key, presets, explain))
    if chosen is None:
        st.info('기준 예산을 선택하거나 질문에서 금액을 직접 알려주세요.')
        return
    try:
        budget, groups = forecast_sets_at_budget(comparison, plan, scope['forecast_sets'], presets[chosen])
    except ValueError as exc:
        st.info(str(exc))
        return
    if explain:
        _forecast_budget_evidence(comparison['cases'][0], budget, groups, scope, identity)
    else:
        rows = []
        for group in groups:
            reasons = list(dict.fromkeys(reason for item in group['records'] for reason in item['failures']))
            rows.append({'조합':group['group'], '고농도 최소 / 평상시 최대':f'{group["events"]}일 / {group["ordinary"]}일',
                         '목표 판정':' · '.join(reasons) if reasons else '충족'})
        _table(rows, label='같은 예산 비교')
        st.caption(f'두 조합에 동일한 {_won(budget)}을 적용하고 지급·운영 조건을 유지했습니다.')
    st.download_button('같은 예산 결과 저장', same_budget_csv(comparison, plan, groups, budget, context),
                       'forecast-sets-at-budget.csv', 'text/csv', key='rule_budget_same_export_' + identity, on_click='ignore')


def _forecast_budget_evidence(base, budget, groups, scope, identity):
    requested = scope.get('same_budget_detail')
    default = requested if requested in ('A', 'B') else next((row['group'] for row in groups if not row['feasible']), 'A')
    name = st.segmented_control('판정 근거를 볼 조합', ('A', 'B'), default=default, required=True,
                                format_func=lambda value: value + ' 조합', key='rule_budget_evidence_group_' + identity,
                                label_visibility='collapsed')
    group = next(row for row in groups if row['group'] == name)
    limits = forecast_budget_limits(group, base['target'], base['max_ordinary'])
    rows = [
        {'예보 · 경보 기준': f'{_short_method(row["label"])} · {RESPONSE_RULES[row["rule"]]}',
         '고농도 / 평상시': f'{row["events"]}일 / {row["ordinary"]}일',
         '목표 판정': ' · '.join(row['failures']) if row['failures'] else '충족'}
        for row in limits
    ]
    _table(rows, label=f'{name} 조합의 판정 근거')
    st.caption(f'같은 예산 {_won(budget)}에서 가장 낮은 고농도 대응 또는 가장 많은 평상시 대응을 표시합니다. 전체 예보별 결과는 CSV에 있습니다.')


def same_budget_csv(comparison, plan, groups, budget, context):
    buffer = StringIO(newline='')
    writer = csv.writer(buffer)
    base = comparison['cases'][0]
    writer.writerow(['비교 조건', '시행안', '같은 예산(원)', '고정 지급', '조정 지급일', '최소 고농도 대응일',
                     '최대 평상시 대응일', '예보 조합', '예보', '경보 기준', '고농도 대응일', '평상시 대응일', '집행액(원)', '목표 판정',
                     '고농도 부족일', '평상시 초과일'])
    fixed = _fixed_schedule(base) if base['fixed_releases'] or not base['final_payment'] else ''
    terms = [context, plan['plan'], budget, fixed, base['final_payment'], base['target'], base['max_ordinary']]
    for group in groups:
        for row in group['records']:
            writer.writerow([*terms, group['group'], row['label'], RESPONSE_RULES[row['rule']], row['events'],
                             row['ordinary'], row['spent'], ' · '.join(row['failures']) if row['failures'] else '충족',
                             max(0, base['target'] - row['events']),
                             max(0, row['ordinary'] - base['max_ordinary']) if base['max_ordinary'] is not None else ''])
    return buffer.getvalue().encode('utf-8-sig')


def _short_method(label):
    name = label.split('·', 1)[0]
    return name.removeprefix('지역별 PM ').removeprefix('6지역 PM ').removeprefix('기존 ').removeprefix('최신 ')


def _forecast_sets_evidence(cases, stats, identity):
    groups = {}
    for case in cases:
        name, models = case['group'], case['models']
        if len(models) > 4:
            groups[f'{name} 1–3'] = models[:3]
            groups[f'{name} 4–5'] = models[3:]
        else:
            groups[name] = models
    first = next(iter(groups))
    side = st.segmented_control('예보 근거의 조합', tuple(groups), default=first,
                                key='rule_budget_sets_side_' + identity, label_visibility='collapsed')
    rows = []
    for model in groups[side or first]:
        record = stats[model]
        error = record['all_score']['mae']
        interval = record['event_score']['interval_score']
        runtime = record['timing']
        error_range = f'{error:.2f} / {interval:.2f}' if interval is not None else f'{error:.2f} / 해당일 없음'
        rows.append({'예보': _short_method(record['label']), '평균절대오차 / 기준일 구간점수': error_range,
                     '1건 CPU (ms)': f'{runtime["single_median_ms"]:.3g}' if runtime else '미측정'})
    _table(rows)
    st.caption('같은 지역·기간의 보관 예보입니다. 오차와 구간점수는 낮을수록 좋고, CPU 시간은 별도 측정의 중앙값입니다.')


def _forecast_scope_view(comparison, context, identity, omitted):
    plans = comparison['common']
    example, _ = forecast_scope_example(comparison, omitted)
    plan = st.selectbox('시행안', plans, index=plans.index(example) if example else 0,
                        format_func=lambda row: row['plan'], key='rule_budget_scope_plan_' + identity,
                        label_visibility='collapsed') if len(plans) > 1 else plans[0]
    rows = []
    cases = forecast_scope_rows(plan)
    shown = cases
    if len(cases) > 5:
        default = '4–5' if any(row['omitted'] == omitted for row in cases[4:]) else '1–3'
        page = st.segmented_control('제외할 예보 목록', ('1–3', '4–5'), default=default,
                                    key='rule_budget_scope_page_' + identity, label_visibility='collapsed')
        shown = [cases[0], *(cases[4:] if page == '4–5' else cases[1:4])]
    for row in shown:
        ranges = row['intervals']
        label = row['label'].removesuffix('·연구 보정') + ' 제외' if row['omitted'] else '현재 예보 모두'
        rows.append({'비교할 예보': label, '최소 총예산': _won(ranges[0][0] if ranges else None),
                     '가능 구간': f'{len(ranges)}개' if ranges else '—'})
    _table(rows)
    st.caption('지급·운영 조건은 그대로 두고, 남은 예보와 두 경보 기준을 모두 충족하는 예산을 비교했습니다.')
    st.download_button('예보 범위 결과 저장', forecast_scope_csv(comparison, plan, cases, context),
                       'forecast-scope-budgets.csv', 'text/csv', key='rule_budget_scope_export_' + identity, on_click='ignore')


def forecast_scope_csv(comparison, plan, cases, context):
    buffer = StringIO(newline='')
    writer = csv.writer(buffer)
    first = comparison['cases'][0]
    grouped = 'group' in cases[0]
    scope_column = '예보 조합' if grouped else '제외 예보'
    writer.writerow(['비교 조건', '시행안', '경보 기준', '최소 고농도 대응일', '최대 평상시 대응일', '예산 검토 하한(원)',
                     '예산 검토 상한(원)', '고정 전용액', '공통 보충', '고정 지급', '조정 지급일', scope_column, '포함 예보', '목표 충족',
                     '가능 예산 시작(원)', '가능 예산 끝(원)'])
    rules = ' 및 '.join(RESPONSE_RULES[case['rule']] for case in comparison['cases'])
    fixed = _fixed_schedule(first) if first['fixed_releases'] or not first['final_payment'] else ''
    top_up = ('허용' if first['top_up'] else '제한') if first['reserved'] else ''
    terms = [context, plan['plan'], rules, first['target'], first['max_ordinary'], first['lower'], first['upper'],
             _account_text(first['reserved']), top_up, fixed, first['final_payment']]
    for case in cases:
        for start, end in case['intervals'] or [(None, None)]:
            writer.writerow([*terms, case['group'] if grouped else case['label'] or '없음', ' · '.join(case['kept']),
                             '충족' if start is not None else '미충족', start, end])
    return buffer.getvalue().encode('utf-8-sig')


def _rule_budget_diagnostics(comparison, context, identity, focus):
    plans = comparison['common']
    best, _ = tradeoff_option(comparison, 'high' if focus == 'ordinary' else 'ordinary')
    picked = st.selectbox('시행안', plans, index=plans.index(best) if best else 0,
                          format_func=lambda item: item['plan'], key='rule_budget_diagnosis_plan_' + identity,
                          label_visibility='collapsed') if len(plans) > 1 else plans[0]
    info = picked['tradeoff']
    first = comparison['cases'][0]
    if info['different_budgets']:
        st.caption('각 기준·예보의 가능 예산이 서로 겹치지 않습니다.')
    notes = [_bound('평상시 상한 유지', info['with_ordinary'], '고농도 최대'),
             _bound('고농도 목표 유지', info['with_high'], '평상시 최소')]
    if first['max_ordinary'] is None:
        notes[0] = _bound('현재 예산 범위', info['with_ordinary'], '고농도 최대')
    st.caption(' · '.join(notes))
    rules = tuple(case['rule'] for case in comparison['cases'])
    rule = st.segmented_control('상세 경보 기준', rules, default=rules[0], format_func=RESPONSE_RULES.get,
                                key='rule_budget_diagnosis_rule_' + identity, label_visibility='collapsed') or rules[0]
    rows = [{'예보': row['label'].removesuffix('·연구 보정'), '목표 판단': _finding(row)}
            for row in info['by_forecast'] if row['rule'] == rule]
    _table(rows)
    st.download_button('조건별 근거 저장', diagnostic_csv(comparison, picked, context), 'alert-rule-budget-diagnostics.csv', 'text/csv',
                       key='rule_budget_diagnosis_export_' + identity, on_click='ignore')


def _bound(label, option, measure):
    if option is None:
        return f'{label} 불가'
    days, budget = option
    return f'{label} 시 {measure} {days}일 ({_won(budget)})'


def _finding(item):
    reasons = item['reasons']
    labels = []
    if 'high_days' in reasons:
        labels.append(f'고농도 최대 {item["highest"]}일')
    if 'ordinary_days' in reasons:
        labels.append(f'평상시 최소 {item["lowest"]}일')
    if 'day_tradeoff' in reasons:
        labels.append(f'평상시 상한을 지키면 고농도 최대 {item["with_ordinary"][0]}일')
    return ' · '.join(labels) if labels else '목표 충족 예산 있음'


def diagnostic_csv(comparison, plan, context):
    buffer = StringIO(newline='')
    writer = csv.writer(buffer)
    writer.writerow(['비교 조건', '시행안', '최소 고농도 대응일', '최대 평상시 대응일', '예산 검토 하한(원)', '예산 검토 상한(원)',
                     '경보 기준', '예보', '목표 판단', '평상시 상한 유지 시 최대 고농도 대응일', '상한 유지 예산(원)',
                     '고농도 목표 유지 시 최소 평상시 대응일', '목표 유지 예산(원)'])
    basis = comparison['cases'][0]
    conditions = [context, plan['plan'], basis['target'], basis['max_ordinary'], basis['lower'], basis['upper']]
    info = plan['tradeoff']
    common = '가능 예산이 서로 겹치지 않음' if info['different_budgets'] else _finding(info)
    writer.writerow([*conditions, '두 기준', '선택한 모든 예보', common, *(info['with_ordinary'] or ('불가', '')),
                     *(info['with_high'] or ('불가', ''))])
    for row in info['by_forecast']:
        writer.writerow([*conditions, RESPONSE_RULES[row['rule']], row['label'], _finding(row),
                         *(row['with_ordinary'] or ('불가', '')), *(row['with_high'] or ('불가', ''))])
    return buffer.getvalue().encode('utf-8-sig')


def rule_budget_csv(comparison, context):
    buffer = StringIO(newline='')
    writer = csv.writer(buffer)
    cases = comparison['cases']
    base = cases[0]
    writer.writerow(['비교 조건', '최소 고농도 대응일', '최대 평상시 대응일', '예산 검토 하한(원)', '예산 검토 상한(원)',
                     '예보', '고정 전용액(조치별 원)', '고정 지급(날짜·재원·원)', '조정 지급일', '공통 보충',
                     '경보 기준', '시행안', '목표 충족', '예산 시작(원)', '예산 끝(원)'])
    top_up = ('허용' if base['top_up'] else '제한') if base['reserved'] else ''
    fixed = _fixed_schedule(base) if base['fixed_releases'] or not base['final_payment'] else ''
    conditions = [context, base['target'], base['max_ordinary'], base['lower'], base['upper'], ' · '.join(base['methods']),
                  _account_text(base['reserved']), fixed, base['final_payment'], top_up]
    labels = [RESPONSE_RULES[case['rule']] for case in cases]
    for label, rows in zip([*labels, ' 및 '.join(labels)], [*(case['rows'] for case in cases), comparison['common']], strict=True):
        for row in rows:
            for start, end in row['intervals'] or [(None, None)]:
                writer.writerow([*conditions, label, row['plan'], '충족' if start is not None else '미충족', start, end])
    return buffer.getvalue().encode('utf-8-sig')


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


def _table(rows, *, label='최소 예산 비교'):
    with st.container(key='cw_replay_budget_grid'):
        st.dataframe(rows, height=142, row_height=23, hide_index=True, width='stretch')
    headers = ''.join(f'<th scope="col">{escape(heading)}</th>' for heading in rows[0])
    body = ''.join('<tr>' + ''.join(f'<td>{escape(str(value))}</td>' for value in row.values()) + '</tr>' for row in rows)
    st.html(f'<div class="cw-tradeoff-mobile cw-replay-budget-mobile"><table aria-label="{escape(label, quote=True)}"><thead><tr>{headers}</tr></thead><tbody>{body}</tbody></table></div>')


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
