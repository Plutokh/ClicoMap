"""User-facing conditions, assumption cases and inspectable candidate evidence."""
from .evidence_notes import caption as evidence_caption
from copy import deepcopy

import pandas as pd
import streamlit as st

from clicomap.planning.candidate_decision import CASE_NAMES, MULTIPLIERS, case_defaults
from clicomap.planning.candidate_explorer import source_hash
from clicomap.reporting.candidate_decision import decision_brief, pair_cases
from clicomap.planning.road_collection import collection_bundle


STATE = {'pass': '충족', 'fail': '미충족', 'unknown': '자료 부족', 'not_set': '미설정'}
FIELDS = {'compliance': '예상 준수율', 'activity': '연간 활동 총량', 'driving_reduction': '준수 차량 주행 감소', 'cost': '추가 공공 지출'}


def case_inputs(config):
    with st.expander('가정이 바뀌어도 조건을 지키는지 비교', expanded=False):
        st.session_state.setdefault('cx_cases_enabled', 'decision_cases' in config)
        enabled = st.checkbox('공통 가정 세 조건 비교 사용', key='cx_cases_enabled')
        evidence_caption('모든 후보에 같은 배율을 적용하고 시행일은 고정합니다. 준수율·주행 감소는 100%를 상한으로 합니다. '
                   '연간 활동 총량 배율은 상대 일별 패턴과 별개입니다. 예정 기준 조치도 같은 가정으로 계산합니다.')
        if not enabled:
            config.pop('decision_cases', None)
            return
        spec = deepcopy(config.get('decision_cases', case_defaults()))
        evidence_caption('기준 배율은 모두 1입니다. 초기 배율도 1이며, 아직 실측 범위를 연결하지 않았습니다. 낮음은 효과가 낮고 비용이 높은 조건입니다.')
        for col, index in zip(st.columns(2), (0, 2)):
            row = spec['cases'][index]
            col.markdown('**' + CASE_NAMES[row['case']] + '**')
            for field in MULTIPLIERS:
                key = f"cx_case_{row['case']}_{field}"
                st.session_state.setdefault(key, float(row[field]))
                low_side = (index == 0) != (field == 'cost')
                row[field] = col.number_input(FIELDS[field] + ' 배율 · ' + ('낮음' if index == 0 else '높음'),
                    min_value=0. if low_side else 1., max_value=1. if low_side else 3., step=.1, key=key)
        st.session_state.setdefault('cx_case_source', spec['source'])
        spec['source'] = st.text_area('공통 가정 범위의 근거 또는 명시적 가정', key='cx_case_source', max_chars=2000,
            placeholder='참여 실적·교통량 변동·비용 견적 범위, 또는 아직 검증하지 않은 가정임을 기록')
        config['decision_cases'] = spec


def _set_conditions(result, conditions, capss, versions):
    from clicomap.planning.documents import fingerprint
    mode = st.session_state.pw_mode
    draft = st.session_state.planning_documents[mode]['draft']
    current = st.session_state.cx_config
    try:
        if fingerprint(current) != fingerprint(result['input']) or source_hash(draft, capss, current, versions) != result['source_hash']:
            raise ValueError('조건이 바뀌었습니다. 다시 탐색한 뒤 완화 조건을 선택하세요.')
    except (ValueError, TypeError, KeyError) as exc:
        st.session_state['cx_notice_error'] = str(exc)
        return
    for field, key in [('budget_million_krw', 'cx_budget'), ('max_restriction_days', 'cx_days'), ('minimum_reduction_tonnes', 'cx_target')]:
        st.session_state[key] = conditions[field]
        st.session_state.cx_config[field] = conditions[field]
    st.session_state['cx_notice_error'] = '선택한 완화 조건을 입력했습니다. 후보를 다시 탐색하면 새 조건으로 판단합니다.'


def decision_overview(result, capss, versions, *, disabled=False):
    decision = result['decision']
    st.markdown('**선택 가능한 조건과 판단 근거**')
    evidence_caption('입력한 재고·활동 패턴·대상 비중·준수율·비용에 따른 계산입니다. 조건 충족과 실제 정책 효과의 검증 여부를 구분해 표시합니다.')
    counts = decision['failure_counts']
    st.write(f"예산 초과 {counts['budget']}개 · 감축 목표 미달 {counts['minimum_reduction']}개 · 예산 판단 자료 부족 {decision['unknown_budget_count']}개")
    evidence_caption('한 후보가 여러 조건을 동시에 넘을 수 있습니다.')
    if decision['missing_cost_fields']:
        labels = {'setup': '준비비', 'per_day': '일 기본비', 'per_compliance_day': '준수율별 일 추가비'}
        st.info('비용 미입력: ' + ', '.join(labels[k] for k in decision['missing_cost_fields']) + '. 자료를 보완하기 전에는 예산 충족을 확인할 수 없습니다. 예산이 미설정이면 비용을 조건으로 평가하지 않습니다.')
    guidance = decision['relaxations']
    with st.expander('어떤 조건을 바꾸면 후보가 가능한가?', expanded=result['feasible_count'] == 0):
        evidence_caption(f"같은 시행 가능일 {guidance['available_days']}일과 날짜 순서·준수율 후보에서 {guidance['checked_candidates']}개를 확인했습니다. "
                   '최대 제한일을 늘리는 대안도 이 범위 안에서만 제시합니다. 입력 조건은 자동으로 바뀌지 않습니다.')
        if guidance['input_bound_excluded_candidates']:
            evidence_caption(f"지출 입력의 허용 범위를 넘는 후보 {guidance['input_bound_excluded_candidates']}개는 완화 대안에서 제외했습니다.")
        labels = {'budget_million_krw': ('예산 한도', '백만원', '이상'),
                  'minimum_reduction_tonnes': ('최소 감축 목표', 't', '이하'), 'max_restriction_days': ('최대 제한일', '일', '이상')}
        for field, row in guidance['single'].items():
            label, unit, direction = labels[field]
            suffix = '이상으로' if direction == '이상' else '이하로'
            st.write(f"다른 조건을 유지하면 {label}를 약 {row['value']:.6g} {unit} {suffix} 변경할 때 후보 {row['candidate_id']}가 가능합니다.")
        proposals = guidance['joint']
        if proposals and not result['feasible_count']:
            st.dataframe(pd.DataFrame([dict(후보=r['candidate_id'], **{'예산 한도 (백만원)': r['conditions']['budget_million_krw'],
                '최대 제한일': r['conditions']['max_restriction_days'], '최소 목표 (t)': r['conditions']['minimum_reduction_tonnes'],
                '예산 증가 (백만원)': r['budget_increase'], '추가 제한일': r['extra_days'], '목표 감소 (t)': r['target_decrease']}) for r in proposals]), hide_index=True, width='stretch',
                column_config={name: st.column_config.NumberColumn(format='%.6f') for name in ('최소 목표 (t)', '목표 감소 (t)', '예산 한도 (백만원)', '예산 증가 (백만원)')})
            evidence_caption('표시값은 반올림됩니다. 선택한 완화 조건 입력 버튼은 계산한 정확한 값을 사용하므로 경계값은 버튼으로 입력하세요.')
            evidence_caption(f"조건 완화의 절충 대안 {guidance['joint_count']}개 중 최대 8개를 표시합니다. 하나의 최적 대안으로 순위를 매기지 않았습니다.")
            ids = [r['candidate_id'] for r in proposals]
            if st.session_state.get('cx_relax_choice') not in ids:
                st.session_state['cx_relax_choice'] = ids[0]
            chosen = st.selectbox('검토할 조건 완화 대안', ids, key='cx_relax_choice')
            condition = next(r['conditions'] for r in proposals if r['candidate_id'] == chosen)
            st.button('선택한 완화 조건 입력', key='cx_relax_apply', on_click=_set_conditions,
                args=(deepcopy(result), deepcopy(condition), capss, deepcopy(versions)), disabled=disabled)
        elif not result['feasible_count'] and not guidance['single']:
            st.info('현재 자료와 날짜·준수율 범위에서는 조건 완화 값을 확인할 수 없습니다. 비용 누락과 대상·시행 가능일을 먼저 확인하세요.')
    with st.expander('계산 재료·출처·검증 범위 확인', expanded=False):
        for record in decision['evidence']:
            st.markdown('**' + record['item'] + ' · ' + record['kind'] + '**')
            st.text(record['value'])
            st.text('근거: ' + record['source'])
            evidence_caption(record['limit'])
        st.dataframe(pd.DataFrame(decision['annual_weights']).rename(columns={'year': '연도', 'sum': '전체 연도 활동 비중 합계'}), hide_index=True)
        evidence_caption(f"평가기간의 연간 활동 비중 합계: {decision['evaluation_weight_sum']:.6g}. 부분 기간을 1로 다시 정규화하지 않습니다.")
        evidence_caption('추가 자료: 같은 기준연도의 차종·연료·연식별 차량 및 주행거리, 날짜·지점별 교통량과 속도, 대상 차량의 시행 참여 실적, 공공 집행 비용과 발행 시점. 확보 자료와 요구 형식은 추가 자료 수집 안내에서 구분합니다.')
        st.download_button('추가 자료 수집 양식 ZIP 내려받기', collection_bundle(), 'clicomap-road-data-collection.zip',
            'application/zip', key='cx_collection')
        evidence_caption('출처·단위·결측 사유를 기록하는 빈 양식 6종입니다. 자료를 채워도 앱이 자동으로 가져오거나 계수를 승인하지 않습니다.')


def candidate_details(result, *, disabled=False):
    rows = result['candidates']
    if not rows:
        return
    lookup = {r['candidate_id']: r for r in rows}
    with st.expander('후보 하나의 조건 여유와 계산 과정', expanded=False):
        if st.session_state.get('cx_inspect') not in lookup:
            st.session_state['cx_inspect'] = result['cheapest_id'] or rows[0]['candidate_id']
        key = st.selectbox('근거를 확인할 후보', list(lookup), key='cx_inspect')
        row = lookup[key]
        margin = next(r for r in result['decision']['margins'] if r['candidate_id'] == key)
        config = result['input']
        st.dataframe(pd.DataFrame([
            dict(조건='추가 공공 지출', 계산값=row['budget_outlay'], 한도또는목표=config['budget_million_krw'], 여유=margin['budget_remaining'], 단위='백만원', 판정=STATE[row['checks']['budget']]),
            dict(조건='운행제한 예정일', 계산값=row['scheduled_days'], 한도또는목표=config['max_restriction_days'], 여유=margin['remaining_days'], 단위='일', 판정=STATE[row['checks']['restriction_days']]),
            dict(조건='기준 대비 NOx 감축', 계산값=row['reduction_tonnes'], 한도또는목표=config['minimum_reduction_tonnes'], 여유=margin['reduction_margin'], 단위='t', 판정=STATE[row['checks']['minimum_reduction']])]), hide_index=True, width='stretch')
        evidence_caption('여유가 양수면 조건 안쪽, 음수면 조건 초과·미달입니다. 미입력 조건의 여유는 계산하지 않습니다.')
        st.write('시행일: ' + ', '.join(row['active_dates']))
        policy = row['policy']
        st.write(f"대상 {policy['reduction_pct']:g}% × 적용 {policy['eligible_fraction']:.1%} × 효율 {policy['efficiency']:.1%} × 제외 후 {1-policy['excluded_fraction']:.1%} × 준수율 {row['compliance']:.1%} × 주행 감소 {policy['activity_reduction_fraction']:.1%} × 시간대 활동 {policy['time_activity_fraction']:.1%}")
        evidence_caption('각 시행일의 도로 재고 × 연도별 활동·배출계수 경로 × 연간 일별 비중에 정책 계수와 시행 일정을 적용합니다. 같은 기간의 예정 기준 감축을 차감해 추가 감축량을 구합니다. 시행 지연·확대가 있으면 일별 일정 계수도 적용합니다.')
        st.write(f"예정 기준의 기간 감축: {result['reference_reduction_tonnes']:.6g} t · 후보의 기준 대비 추가 감축: {row['reduction_tonnes']:.6g} t")
        costs = config['costs']
        shown = {k: '미입력' if v is None else f'{v:g}' for k, v in costs.items()}
        st.write(f"공공 지출(백만원): {shown['setup']} + {row['scheduled_days']} × ({shown['per_day']} + {row['compliance']:.6g} × {shown['per_compliance_day']}) = {row['budget_outlay'] if row['budget_outlay'] is not None else '자료 부족'}")
    cases = result['decision']['cases']
    if cases:
        st.markdown('**공통 가정 세 조건에서의 후보 비교**')
        frame = pd.DataFrame(cases['summaries']).rename(columns={'candidate_id': '후보', 'passed_cases': '조건 충족 횟수 (3개 중)',
            'unknown_cases': '자료 부족 조건수', 'all_cases_pass': '세 조건 모두 충족', 'minimum_reduction_tonnes': '세 조건 중 최소 감축 (t)', 'maximum_budget_outlay': '세 조건 중 최대 지출 (백만원)'})
        st.dataframe(frame, hide_index=True, width='stretch')
        evidence_caption('범위의 근거: ' + cases['input']['source'])
        if all(r[field] == 1 for r in cases['input']['cases'] for field in MULTIPLIERS):
            st.info('세 조건의 배율이 모두 1로 같습니다. 변동 범위가 입력되지 않아 안정성을 추가로 확인한 것은 아닙니다.')
        evidence_caption('선언한 세 조건의 충족 횟수입니다. 성공 확률·실측 정책 효과·예측 신뢰구간으로 해석하지 않습니다.')
        exports = pd.DataFrame(cases['rows'])
        exports['result_hash'] = result['result_hash']
        st.download_button('공통 가정별 후보 CSV 내려받기', exports.to_csv(index=False).encode('utf-8-sig'),
            'clicomap-road-candidate-cases.csv', 'text/csv', key='cx_case_csv', disabled=disabled)


def selected_pair(result, a_id=None, b_id=None, *, disabled=False):
    if a_id and b_id and result['decision']['cases']:
        rows = pair_cases(result, a_id, b_id)
        st.markdown('**선택한 A/B가 바뀌는 조건**')
        st.dataframe(pd.DataFrame([dict(조건=r['condition'], **{'A 감축 (t)': r['a_reduction'], 'B 감축 (t)': r['b_reduction'],
            '감축량 우위': r['reduction_preferred'], 'A 공공 지출 (백만원)': r['a_cost'], 'B 공공 지출 (백만원)': r['b_cost'],
            'A 조건': STATE[r['a_status']], 'B 조건': STATE[r['b_status']]}) for r in rows]), hide_index=True, width='stretch')
        preferences = {r['reduction_preferred'] for r in rows}
        st.info('공통 가정에 따라 감축량 우위가 A/B 사이에서 바뀝니다.' if {'A', 'B'} <= preferences else '세 조건에서는 감축량 우위가 A/B 사이에서 뒤집히지 않았습니다. 그 밖의 조건까지 보장하지 않습니다.')
    st.download_button('선택 조건·근거 HTML 내려받기', decision_brief(result, a_id, b_id).encode('utf-8'),
        'clicomap-road-candidate-decision.html', 'text/html', key='cx_brief', disabled=disabled)
