"""Explore a bounded grid and transfer a chosen pair before widgets remount."""
from .evidence_notes import caption as evidence_caption
from copy import deepcopy
from contextlib import nullcontext
import json

import pandas as pd
import plotly.express as px
import streamlit as st

from clicomap.planning.candidate_explorer import defaults, context, explore, source_hash, apply_pair
from clicomap.planning.documents import fingerprint, dumps
from clicomap.planning.state import update_draft
from . import theme, planning_state
from . import candidate_decision
from .schedule_picker import day_calendar


STATUS = {'pass': '설정한 조건 충족', 'fail': '조건 미충족', 'unknown': '비용 자료 필요'}


def _apply(result, capss, versions):
    mode = st.session_state.pw_mode
    document = st.session_state.planning_documents[mode]
    try:
        changed = apply_pair(document['draft'], result, st.session_state.cx_A, st.session_state.cx_B, capss, versions)
    except (ValueError, KeyError, TypeError) as exc:
        st.session_state['cx_notice_error'] = str(exc)
        return
    st.session_state.planning_documents[mode] = update_draft(document, changed)
    st.session_state.setdefault('_planning_plan_editors',{}).pop(mode,None)
    planning_state.set_from_draft(changed)
    st.session_state['planning_purpose_'+mode]='정책 비교'
    st.session_state['regional_notice'] = ('선택한 후보로 A/B를 교체했습니다. 시행일·예상 준수율·공공 지출·판단 조건을 함께 반영했습니다. '
        '기존 전체 비용 가정은 해제했으므로 필요하면 다시 입력하세요. 결과 계산하기를 눌러 비교를 확인하세요.')


def _quick_summary(result):
    """Present the existing search selections without ranking policies anew."""
    if result['input']['budget_million_krw'] is None:
        st.info('예산 한도를 입력하면 예산 안의 후보를 확인할 수 있습니다.')
        return
    if not result['maximum_reduction_id']:
        st.info('현재 조건을 충족하는 후보가 없습니다. 아래에서 비용 자료와 조건 조정 방법을 확인하세요.')
        return
    lookup = {row['candidate_id']: row for row in result['candidates']}
    best = lookup[result['maximum_reduction_id']]
    st.markdown('### 예산 안에서 NOx 감축량이 가장 큰 후보')
    st.write(f"차량 운행제한 **{best['scheduled_days']}일** · 예상 준수율 **{best['compliance']:.0%}**")
    cost, reduction, count = st.columns(3)
    cost.metric('추가 공공 지출', f"{best['budget_outlay']:g} 백만원")
    reduction.metric('예상 NOx 감축', f"{best['reduction_tonnes']:.3f} t")
    count.metric('조건을 충족한 후보', f"{result['feasible_count']}개")
    evidence_caption('시행일: ' + ', '.join(best['active_dates']))
    cheapest = lookup.get(result['cheapest_id'])
    if cheapest:
        evidence_caption(f"최소 지출 후보: {cheapest['scheduled_days']}일 · 준수율 {cheapest['compliance']:.0%} · "
                   f"{cheapest['budget_outlay']:g} 백만원 · NOx {cheapest['reduction_tonnes']:.3f} t")
    evidence_caption('입력한 날짜 순서·준수율 후보 안에서 계산한 결과입니다. 실제 미세먼지 농도 저감이나 모든 정책의 최적 조합을 뜻하지 않습니다.')


def render(draft, capss, versions, *, blocked=False, standalone=False):
    if draft.get('project_kind') != 'short_term' or draft['pollutant'] != 'NOx':
        draft.pop('candidate_explorer', None)
        return
    with nullcontext() if standalone else st.expander('예산 안에서 가능한 정책 후보 탐색', expanded=False):
        if 'multi_species' in draft:
            st.info('다물질 원장을 검토 중입니다. 차량 단독 후보를 찾으려면 분석 범위에서 기본 배출 비교 또는 도로이동 NOx를 선택하세요.')
            return
        if 'compound_comparison' in draft:
            st.info('현재는 차량＋사업장으로 등록한 A/B를 비교합니다. 이 후보 탐색은 차량 단독이므로 복합 비교를 끈 뒤 사용할 수 있습니다.')
            evidence_caption('탐색 조건은 보존됩니다. 복합 조합의 자동 추천은 아직 지원하지 않습니다.')
            return
        evidence_caption('한 시군구·같은 평가기간의 도로이동 NOx. 예상 준수율과 시행일 조합을 계산합니다. '
                   '선택한 날짜 순서와 준수율 격자 안에서 비교하며 모든 가능한 정책의 최적해는 아닙니다.')
        scope = fingerprint(context(draft))
        if st.session_state.get('cx_scope') != scope:
            config = deepcopy(draft.get('candidate_explorer', defaults(draft)))
            fresh = defaults(draft)
            if config['template']['start_date'] != draft['start'] or config['template']['end_date'] != draft['end'] or list(config['template']['targets']) != [draft['region']]:
                config.update(template=fresh['template'], eligible_dates=fresh['eligible_dates'], max_restriction_days=fresh['max_restriction_days'])
                draft.pop('candidate_explorer', None)
            for key in list(st.session_state):
                if key.startswith('cx_') and key not in ('cx_result', 'cx_notice_error'):
                    del st.session_state[key]
            st.session_state['cx_scope'] = scope
            st.session_state['cx_config'] = config
        config = deepcopy(st.session_state.cx_config)
        error = st.session_state.pop('cx_notice_error', None)
        if error:
            st.warning(error)
        columns = st.columns(3)
        for col, key, field, label, initial, step, high in [
            (columns[0], 'cx_budget', 'budget_million_krw', '탐색 예산 (백만원)', config['budget_million_krw'], 1., 1e12),
            (columns[1], 'cx_days', 'max_restriction_days', '최대 운행제한일 (일)', config['max_restriction_days'], 1, 30),
            (columns[2], 'cx_target', 'minimum_reduction_tonnes', '최소 NOx 감축 목표 (t)', config['minimum_reduction_tonnes'], .1, 1e12)]:
            st.session_state.setdefault(key, float(initial) if field != 'max_restriction_days' and initial is not None else initial)
            config[field] = col.number_input(label, min_value=0 if field == 'max_restriction_days' else 0.,
                max_value=high, step=step, key=key, placeholder='미설정' if field == 'budget_million_krw' else None)
        with st.container() if standalone else st.expander('비용·대상·시행일 가정 확인', expanded=True):
            evidence_caption('예산은 기준계획 대비 추가 공공 지출이며 할인·건강편익 차감 없이 계산합니다. '
                       '준비비 + 시행일수 × (일 기본비 + 예상 준수율 × 일 추가비). '
                       '세 항목 모두 입력해야 비용을 계산합니다. 비용이 없다고 확인한 항목에만 0을 입력하세요.')
            for col, field, label in zip(st.columns(3), ('setup', 'per_day', 'per_compliance_day'),
                ('시행 준비비 (백만원)', '시행일당 기본비 (백만원/일)', '준수율 100%일 때 일 추가비 (백만원/일)')):
                key = 'cx_cost_' + field
                st.session_state.setdefault(key, config['costs'][field])
                config['costs'][field] = col.number_input(label, min_value=0., max_value=1e12, step=1.,
                    key=key, placeholder='자료 미입력')
            st.session_state.setdefault('cx_source', config['source'])
            config['source'] = st.text_area('탐색 조건·공공 지출 근거 또는 명시적 가정', key='cx_source', max_chars=2000,
                placeholder='예: 집행 견적의 기준연도·포함 범위, 아직 확인하지 못한 비용·참여 가정')
            policy = config['template']
            for col, field, label in zip(st.columns(3), ('reduction_pct', 'eligible_fraction', 'activity_reduction_fraction'),
                ('운행제한 대상 비중 (%)', '대상 도로 배출 적용 비중 (%)', '준수 차량의 주행 감소 (%)')):
                key = 'cx_policy_' + field
                st.session_state.setdefault(key, float(policy[field] if field == 'reduction_pct' else policy[field] * 100))
                value = col.number_input(label, min_value=0., max_value=100., step=5., key=key)
                policy[field] = value if field == 'reduction_pct' else value / 100
            st.session_state.setdefault('cx_group', policy['target_group'])
            policy['target_group'] = st.text_input('탐색 대상 차량군', key='cx_group', max_chars=200)
            policy['pollutants'] = ['NOx']
            evidence_caption(f"고정 조건: 대상 제외 {policy['excluded_fraction']:.0%}, 시간대 활동 비중 {policy['time_activity_fraction']:.0%}, "
                       f"운영 {policy['daily_start_hour']}~{policy['daily_end_hour']}시. 차량 등록대수 비중이 배출 비중과 같다는 검증은 없습니다.")
            dates = [d.date().isoformat() for d in pd.date_range(draft['start'], draft['end'])]
            st.session_state.setdefault('cx_dates', config['eligible_dates'])
            config['eligible_dates'] = day_calendar('시행 가능한 날짜', dates, 'cx_dates')
            st.session_state.setdefault('cx_rates', [v * 100 for v in config['compliance_grid']])
            options = sorted(set(range(0, 101, 5)) | set(st.session_state.cx_rates))
            config['compliance_grid'] = [v / 100 for v in sorted(st.multiselect('예상 준수율 후보 (%)', options, key='cx_rates', format_func=lambda v: f'{v:g}'))]
            st.session_state.setdefault('cx_order', config['schedule_order'])
            config['schedule_order'] = st.selectbox('제한일을 늘릴 때 날짜 선택 순서', ['earliest', 'activity'], key='cx_order',
                format_func=lambda v: '빠른 날짜부터' if v == 'earliest' else '가정한 도로 활동량이 큰 날짜부터')
            evidence_caption('도로 활동량 순서는 입력한 연간 활동 패턴에 따른 순서입니다. 고농도 예보 순위나 원인 분석이 아닙니다.')
        candidate_decision.case_inputs(config)
        st.session_state['cx_config'] = deepcopy(config)
        if st.button('조건에 맞는 후보 탐색', key='cx_search', type='primary', disabled=blocked):
            try:
                st.session_state['cx_result'] = explore(draft, capss, config, versions)
            except (ValueError, KeyError, TypeError) as exc:
                st.warning(str(exc))
        result = st.session_state.get('cx_result')
        if not result:
            return
        try:
            stale = result['source_hash'] != source_hash(draft, capss, config, versions)
        except (ValueError, TypeError, KeyError):
            stale = True
        if stale:
            st.warning('탐색 조건·지역·기간·자료가 변경되었습니다. 다시 탐색해야 A/B에 넣을 수 있습니다.')
        # Older in-memory results have no explanation; they require a fresh search.
        if 'decision' not in result:
            st.info('조건과 근거 안내를 보려면 후보를 다시 탐색하세요.')
            return
        if standalone and not stale:
            _quick_summary(result)
        with st.expander('조건 충족 근거와 조정 방법', expanded=result['feasible_count'] == 0) if standalone else nullcontext():
            candidate_decision.decision_overview(result, capss, versions, disabled=stale or blocked)
        rows = result['candidates']
        if not rows:
            st.info('탐색할 시행일이 없습니다. 최대 제한일과 시행 가능한 날짜를 확인하세요.')
            candidate_decision.selected_pair(result, disabled=stale or blocked)
            return
        frame = pd.DataFrame([{k: r[k] for k in ('candidate_id', 'scheduled_days', 'compliance', 'reduction_tonnes', 'budget_outlay', 'status')} for r in rows])
        frame['판정'] = frame.status.map(STATUS)
        frame['compliance'] *= 100
        st.write(f"탐색 {len(rows)}개 · 설정한 조건 충족 {result['feasible_count']}개")
        chart = px.scatter(frame, x='budget_outlay' if frame.budget_outlay.notna().any() else 'scheduled_days',
            y='reduction_tonnes', color='판정', hover_data=['candidate_id', 'scheduled_days', 'compliance'],
            labels={'budget_outlay': '추가 공공 지출 (백만원)', 'scheduled_days': '운행제한 예정일 (일)',
                'reduction_tonnes': '기준 대비 NOx 감축량 (t)', 'compliance': '예상 준수율 (%)'})
        chart.add_hline(y=result['input']['minimum_reduction_tonnes'], line_dash='dot', annotation_text='최소 감축 목표')
        if result['input']['budget_million_krw'] is not None and frame.budget_outlay.notna().any():
            chart.add_vline(x=result['input']['budget_million_krw'], line_dash='dot', annotation_text='예산 한도')
        st.plotly_chart(theme.style_fig(chart), width='stretch')
        st.dataframe(frame.drop(columns=['status']).rename(columns={'candidate_id': '후보', 'scheduled_days': '제한일',
            'compliance': '준수율 (%)', 'reduction_tonnes': 'NOx 감축량 (t)', 'budget_outlay': '공공 지출 (백만원)'}), hide_index=True, width='stretch')
        candidate_decision.candidate_details(result, disabled=stale or blocked)
        feasible = [r for r in rows if r['status'] == 'pass']
        if result['input']['budget_million_krw'] is None:
            st.info('예산 한도가 미설정입니다. 설정한 감축 목표와 제한일 조건만 평가했습니다.')
        if any(r['budget_outlay'] is None for r in rows):
            st.info('비용 단가가 부족합니다. 예산이 설정된 후보는 판단을 보류합니다.')
        if feasible:
            if result['cheapest_id']:
                evidence_caption(f"설정한 조건을 충족하는 격자 안의 최소 공공 지출 후보: {result['cheapest_id']} · 최대 감축 후보: {result['maximum_reduction_id']}")
            with st.container() if standalone else nullcontext():
                ids = [r['candidate_id'] for r in feasible]
                lookup = {r['candidate_id']: r for r in feasible}
                for col, plan, initial in zip(st.columns(2), ('A', 'B'), (result['cheapest_id'], result['maximum_reduction_id'])):
                    key = 'cx_' + plan
                    if st.session_state.get(key) not in ids:
                        st.session_state[key] = initial or ids[0]
                    col.selectbox(f'{plan}안에 넣을 후보', ids, key=key,
                        format_func=lambda v: f"{v} · {lookup[v]['scheduled_days']}일 / 준수율 {lookup[v]['compliance']:.0%} / {lookup[v]['reduction_tonnes']:.3f} t")
                evidence_caption('선택 후보가 기존 A/B 정책 전체를 교체합니다. 기준계획은 유지합니다. 전체 비용 가정은 해제하고, 기존 비금전 메모에는 재검토 표시를 붙입니다. 공공 지출은 판단 조건에 기록합니다.')
                st.button('선택 후보로 A/B 교체', key='cx_apply', on_click=_apply, args=(deepcopy(result), capss, deepcopy(versions)), disabled=stale or blocked)
                candidate_decision.selected_pair(result, st.session_state.cx_A, st.session_state.cx_B, disabled=stale or blocked)
        else:
            st.info('조건을 모두 충족한 후보가 없습니다. 예산·최소 목표·시행일 또는 비용 근거를 확인하세요.')
            candidate_decision.selected_pair(result, disabled=stale or blocked)
        exported = frame.copy()
        exported['active_dates'] = [json.dumps(r['active_dates'], ensure_ascii=False) for r in rows]
        exported['input_json'] = dumps(result['input'])
        exported['context_json'] = dumps(result['context'])
        exported['versions_json'] = dumps(result['versions'])
        exported['result_hash'] = result['result_hash']
        st.download_button('탐색 후보 CSV 내려받기', exported.to_csv(index=False).encode('utf-8-sig'),
            'clicomap-road-candidates.csv', 'text/csv', key='cx_csv', disabled=stale or blocked)
        st.download_button('탐색 기록 JSON 내려받기', dumps(result), 'clicomap-road-candidate-search.json',
            'application/json', key='cx_json', disabled=stale or blocked)
