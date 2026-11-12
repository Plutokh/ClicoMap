"""Compact results for the forecast-agreement dispatch comparison."""
import csv
from html import escape
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_replay_diagnostics import MISSED_REASONS
from clicomap.assistant.forecast_vote_question import BACK, EPISODE_BACK, baseline, resolve
from clicomap.assistant.forecast_vote_budget_question import OPEN
from clicomap.assistant.forecast_vote_episode_goal_question import OPEN as GOAL_OPEN
from clicomap.planning.documents import fingerprint
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES
from clicomap.reporting.forecast_vote_episode import compare as episode_report
from clicomap.reporting.forecast_vote_replay import differences

from .forecast_policy_budget_view import _short_method, _table, _won
from .forecast_episode_response_view import render as render_episodes


def _method_title(result):
    return f'{len(result["models"])}개 중 {result["required"]}개 이상'


def _time(value):
    return f'{value:.3g}ms' if value is not None else '미측정 포함'


def _comparison_table(result, reference):
    methods = ((_method_title(result), result['stats']),
               (_short_method(reference['label']), reference['stats']))
    rows = ''.join(
        f'<tr><th scope="row">{escape(name)}</th><td>{values["events_served"]}일</td>'
        f'<td>{values["non_events_served"]}일</td><td>{_won(values["spent_krw"])}</td></tr>'
        for name, values in methods
    )
    st.html('<table class="cw-comparison" aria-label="예보 합의와 단독 대응 비교"><thead><tr>'
            '<th scope="col">예보 방식</th><th scope="col">고농도 대응</th><th scope="col">평상시 대응</th>'
            '<th scope="col">모의 집행액</th></tr></thead><tbody>'+rows+'</tbody></table>')


def _scope(result):
    return [result['plan'], RESPONSE_RULES[result['rule']], _method_title(result), result['budget']]


def summary_csv(result, context):
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['비교 조건', '시행안', '경보 기준', '합의 조건', '총예산(원)', '사용 예보', '방식', '관측 고농도일',
                     '고농도 대응일', '평상시 대응일', '가정 집행액(원)', '추론시간 추정(ms)'])
    common = [context, *_scope(result), ' · '.join(result['baselines'][model]['label'] for model in result['models'])]
    for name, stats, timing in [(_method_title(result), result['stats'], result['timing']),
                                *((item['label'], item['stats'], item['timing']) for item in result['baselines'].values())]:
        writer.writerow([*common, name, stats['observed_events'], stats['events_served'], stats['non_events_served'],
                         stats['spent_krw'], timing if timing is not None else '미측정'])
    return stream.getvalue().encode('utf-8-sig')


def _actions(actions):
    return ' · '.join(RESPONSE_ACTIONS[key] for key in actions) or '미대응'


def dates_csv(result, model, rows, context):
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['비교 조건', '시행안', '경보 기준', '합의 조건', '총예산(원)', '단독 예보', '날짜', '관측 PM2.5',
                     '관측 고농도일', '단독 조치', '합의 조치', '단독 판정', '합의 판정', '조치별 동의 예보 수'])
    common = [context, *_scope(result), result['baselines'][model]['label']]
    for row in rows:
        votes = ' · '.join(f'{RESPONSE_ACTIONS[key]} {count}개' for key, count in row['votes'].items())
        writer.writerow([*common, row['date'], row['observed'], '예' if row['event'] else '아니요', _actions(row['prior']),
                         _actions(row['executed']), MISSED_REASONS.get(row['prior_reason'], '대응'),
                         MISSED_REASONS.get(row['reason'], '대응'), votes])
    return stream.getvalue().encode('utf-8-sig')


def _view_identity(seal, choice):
    return seal[:12] + '_' + fingerprint({key: value for key, value in choice.items() if key != 'reference_model'})[:8]


def _remember_reference(identity, key, models):
    archive = st.session_state.get('cw_open_analysis')
    state = archive['state'] if archive else st.session_state.get('cw_state', {})
    context = state.get('forecast_context') or {}
    current = context.get('replay_choice')
    seal = (state.get('result') or {}).get('seal')
    selected = st.session_state.get(key)
    if current and seal and selected in models and _view_identity(seal, current) == identity:
        context['replay_choice'] = {**current, 'reference_model': selected}


def _episodes(doc, vote, model, context, identity, budget=None):
    from .conversation_workspace import _queue

    try:
        report, labels, amount = episode_report(doc, vote, model, budget)
    except ValueError as exc:
        st.info(str(exc))
        return
    replay_context = f'{context} · {vote["plan"]} · {RESPONSE_RULES[vote["rule"]]}'
    render_episodes(report, labels, replay_context, amount, identity)
    st.button('첫날·지속일 목표의 최소 예산', key='vote_episode_goal_open_'+identity, on_click=_queue, args=(GOAL_OPEN,))


def render(doc, choice, seal, context):
    from .conversation_workspace import _queue

    identity = _view_identity(seal, choice)
    with st.container(key='cw_vote_heading'):
        title, back = st.columns([3, 2], vertical_alignment='center')
        title.subheader('예보 합의에 따른 대응')
        with back, st.container(horizontal=True, horizontal_alignment='right'):
            st.button('기존 대응 보기', key='vote_back_' + identity, on_click=_queue, args=(BACK,))
    st.caption(context)
    status, result, prompts = resolve(doc, choice)
    if status == 'prompt':
        st.info(result)
        if prompts:
            for col, label in zip(st.columns(len(prompts)), prompts, strict=True):
                col.button(label, key=f'vote_confirm_{identity}_{label}', on_click=_queue, args=(label,), width='stretch')
        return
    budget = result if status == 'budget' else None
    goal = result['minimum'] if status == 'episode_goal' else None
    result = result['vote'] if budget is not None or goal is not None else result
    stats = result['stats']
    episode_budget = budget is not None and choice.get('vote_episode') and budget['amount'] is not None
    amount = budget['amount'] if episode_budget else result['budget']
    budget_label = '비교 예산' if episode_budget else '총예산 한도'
    st.html('<dl class="cw-facts" aria-label="시행안의 비교 조건">'
            f'<div><dt>운영 조건</dt><dd>{escape(result["plan"])} · {RESPONSE_RULES[result["rule"]]}</dd></div>'
            f'<div><dt>{budget_label}</dt><dd>{_won(amount)}</dd></div>'
            f'<div><dt>관측 고농도일</dt><dd>{stats["observed_events"]}일</dd></div></dl>')
    key = 'vote_reference_' + identity
    selected = baseline(result, choice.get('reference_model'))
    reference_control, views = (st, None) if budget is not None or goal is not None else st.columns([3, 2], vertical_alignment='center')
    model = reference_control.selectbox('비교할 단독 예보', result['models'], index=result['models'].index(selected),
                                        format_func=lambda method: _short_method(result['baselines'][method]['label']),
                                        key=key, label_visibility='collapsed', on_change=_remember_reference,
                                        args=(identity, key, result['models']))
    if goal is not None:
        from .forecast_vote_episode_goal_view import render as render_goal

        render_goal(goal, f'{context} · {result["plan"]} · {RESPONSE_RULES[result["rule"]]}', identity)
        return
    if budget is not None:
        if episode_budget:
            _episodes(doc, result, model, context, identity, budget)
            st.button('예산 결과로', key='vote_episode_back_'+identity, on_click=_queue, args=(EPISODE_BACK,))
            return
        from .forecast_vote_budget_view import render_budget
        render_budget(budget, model, context, identity)
        return
    default = '고농도 흐름' if choice.get('vote_episode') else '대응·비용'
    focus = views.segmented_control('예보 합의 결과 보기', ('대응·비용', '고농도 흐름', '바뀐 날짜'), default=default, required=True,
                                    key='vote_focus_' + identity, label_visibility='collapsed')
    reference = result['baselines'][model]
    if focus == '고농도 흐름':
        _episodes(doc, result, model, context, identity)
        return
    if focus == '바뀐 날짜':
        rows = differences(result, model)
        st.caption(f'대응 조치가 바뀐 날짜 {len(rows)}일 · 관측 고농도일 {sum(row["event"] for row in rows)}일'
                   + (' · 고농도일 먼저 표시' if rows else ''))
        if rows:
            preview = sorted(rows, key=lambda row: (not row['event'], row['date']))[:2]
            _table([{'날짜': row['date'], '관측': f'{row["observed"]:g}µg/m³',
                     '단독 → 합의': f'{_actions(row["prior"])} → {_actions(row["executed"])}'}
                    for row in preview], label='대응이 바뀐 날짜')
        st.download_button('바뀐 날짜 전체 저장', dates_csv(result, model, rows, context),
                           'forecast-vote-dates.csv', 'text/csv', key='vote_dates_' + identity, on_click='ignore')
        return
    _comparison_table(result, reference)
    st.caption(f'예보 1회 추론시간 기준 · 합의 {_time(result["timing"])}(개별 중앙값 합) · 단독 {_time(reference["timing"])}')
    st.caption('합의 개수는 조치별 발동 기준을 충족한 예보를 센 값입니다. 대응과 집행액은 보관 예보로 재현했습니다.')
    from clicomap.assistant.forecast_action_rule_question import OPEN as ACTION_RULES
    columns = st.columns(3 if len(result['actions']) > 1 else 2)
    save, budget = columns[:2]
    if len(columns) == 3:
        columns[2].button('조치별 기준', key='vote_action_rules_' + identity, on_click=_queue, args=(ACTION_RULES,), width='stretch')
    save.download_button('비교 CSV 저장', summary_csv(result, context), 'forecast-vote-review.csv',
                         'text/csv', key='vote_export_' + identity, on_click='ignore', width='stretch')
    budget.button('최소 예산 비교', key='vote_budget_open_' + identity, on_click=_queue, args=(OPEN,), width='stretch')
