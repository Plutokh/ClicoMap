"""Runtime validation of planning inputs and saved project series."""
from copy import deepcopy
from datetime import date
import math
from clicomap.scenarios.regional import PolicyScenario, POLLUTANTS
from clicomap.scenarios.policy_catalog import validate_project_policy
from .contracts import PLAN_KEYS, PlanningRequest
from .drafts import new_draft, evaluation_window
from .policy_goals import validate_goal_overlap
from clicomap.scenarios.industrial_shutdown import is_shutdown

def _number(value, low, high, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{label}: {low}~{high} 범위의 숫자가 필요합니다.')


def validate_draft(draft: PlanningRequest, codes, receptor_ids) -> PlanningRequest:
    if not isinstance(draft, dict) or draft.get('workflow') not in ('research', 'emissions'):
        raise ValueError('지원하지 않는 비교 유형입니다.')
    expected = set(new_draft(draft['workflow'], ''))
    # Original v3/v4 drafts and calculation inputs keep their exact signed shape.
    if 'project_kind' not in draft and 'end_year' not in draft:
        expected -= {'project_kind', 'end_year'}
    if 'decision_support' in draft:
        from .economics import validate_support
        validate_support(draft['decision_support'])
        expected.add('decision_support')
    if 'assessment' in draft:
        from .impact_contract import validate_assessment
        validate_assessment(draft['assessment'])
        expected.add('assessment')
    if 'road_comparison' in draft:
        expected.add('road_comparison')
    if 'compound_comparison' in draft:
        expected.add('compound_comparison')
    if 'decision_review' in draft:
        expected.add('decision_review')
    if 'candidate_explorer' in draft:
        expected.add('candidate_explorer')
    if 'multi_species' in draft:
        expected.add('multi_species')
    if 'acute_health' in draft:
        from .acute_health import validate_profile
        validate_profile(draft['acute_health'])
        expected.add('acute_health')
    if set(draft) != expected:
        raise ValueError('계획의 필수 항목이 없거나 알 수 없는 항목이 있습니다.')
    kind = draft.get('project_kind', 'legacy')
    if 'acute_health' in draft and kind != 'short_term':
        raise ValueError('단기 건강편익은 단기 비상 대응에서만 적용할 수 있습니다.')
    if kind not in ('research', 'legacy', 'long_term', 'short_term') or (kind in ('long_term', 'short_term') and draft['workflow'] != 'emissions'):
        raise ValueError('프로젝트 유형을 확인해 주세요.')
    if not isinstance(draft['name'], str) or not 1 <= len(draft['name'].strip()) <= 120:
        raise ValueError('계획 이름은 1~120자로 입력해 주세요.')
    for key in ('input_note', 'background'):
        if not isinstance(draft[key], str) or len(draft[key]) > 4000:
            raise ValueError(f'{key}: 설명이 너무 길거나 올바른 문자가 아닙니다.')
    if not draft['background'].strip():
        raise ValueError('공통 외부 조건의 이름을 입력해 주세요.')
    if draft['reference_mode'] not in ('none', 'planned') or type(draft['b_enabled']) is not bool or type(draft['example']) is not bool:
        raise ValueError('기준 또는 대안 상태를 확인해 주세요.')
    if draft['region'] not in (receptor_ids if draft['workflow'] == 'research' else codes):
        raise ValueError('이 파일의 결과 지역은 현재 지원 범위에 없습니다.')
    if not isinstance(draft['reductions'], dict) or set(draft['reductions']) != set(PLAN_KEYS):
        raise ValueError('기준/A/B의 감축률이 모두 필요합니다.')
    for value in draft['reductions'].values():
        _number(value, 0, 30, '충남 산업부문 감축률 (%)')
    if not isinstance(draft['plans'], dict) or set(draft['plans']) != set(PLAN_KEYS):
        raise ValueError('기준/A/B의 정책 목록이 모두 필요합니다.')
    for records in draft['plans'].values():
        if not isinstance(records, list) or len(records) > 100:
            raise ValueError('각 계획에는 최대 100개 정책을 저장할 수 있습니다.')
        for record in records:
            if not isinstance(record, dict):
                raise ValueError('정책 항목의 형식이 올바르지 않습니다.')
            policy = PolicyScenario(**record)
            policy.validate(codes)
            validate_project_policy(kind, policy)
            if is_shutdown(record) and (kind != 'short_term' or policy.shutdown_baseline_year != draft['base_year']):
                raise ValueError('전면중단 산정은 단기 대응에서 같은 배출 기준연도의 자료로 사용하세요.')
        validate_goal_overlap(records)
    for key in ('year', 'base_year'):
        if type(draft[key]) is not int or not 2000 <= draft[key] <= 2100:
            raise ValueError('평가연도 또는 기준연도를 확인해 주세요.')
    if 'end_year' in draft and (type(draft['end_year']) is not int or not 2000 <= draft['end_year'] <= 2100):
        raise ValueError('평가 종료연도를 확인해 주세요.')
    if draft['pollutant'] not in POLLUTANTS or draft['period_mode'] not in ('annual', 'custom', 'multi_year'):
        raise ValueError('배출물질 또는 기간 단위를 확인해 주세요.')
    if ((kind == 'long_term' and draft['period_mode'] != 'multi_year')
            or (kind == 'short_term' and draft['period_mode'] != 'custom')
            or (draft['period_mode'] == 'multi_year' and kind != 'long_term')):
        raise ValueError('프로젝트 유형과 평가기간 단위가 다릅니다.')
    for key, low, high in [('activity', -30, 30), ('factor', -30, 30), ('max_km', 10, 500),
                           ('decay_km', 10, 200), ('spill', 0, 1)]:
        _number(draft[key], low, high, key)
    sensitivity = draft['sensitivity']
    if sensitivity is not None:
        if not isinstance(sensitivity, list) or len(sensitivity) != 3:
            raise ValueError('수동 계수는 낮음·기준·높음 세 값이 필요합니다.')
        for value in sensitivity:
            _number(value, 0, 1e6, '수동 계수')
        if sensitivity != sorted(sensitivity):
            raise ValueError('수동 계수를 낮음 ≤ 기준 ≤ 높음 순서로 입력해 주세요.')
    for value in (draft['start'], draft['end']):
        if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
            raise ValueError('날짜는 YYYY-MM-DD 형식이어야 합니다.')
    if draft['workflow'] == 'emissions':
        start, end = map(date.fromisoformat, evaluation_window(draft))
        limit = 30 if kind == 'short_term' else 366
        if start > end or (kind != 'long_term' and (end - start).days >= limit):
            raise ValueError(f'평가기간은 시작일 이후 최대 {limit}일까지 선택해 주세요.')
        if not draft['base_year'] < start.year <= end.year <= draft['base_year'] + 5:
            raise ValueError('평가기간은 배출 기준연도 다음 해부터 5년 이내여야 합니다.')
    if 'road_comparison' in draft:
        from .road_comparison import validate_road_comparison
        validate_road_comparison(draft)
    if 'compound_comparison' in draft:
        from .compound_comparison import validate_compound_comparison
        validate_compound_comparison(draft)
    if 'decision_review' in draft:
        from .decision_review import validate_review
        validate_review(draft)
    if 'candidate_explorer' in draft:
        from .candidate_explorer import validate_config
        validate_config(draft, draft['candidate_explorer'])
    if 'multi_species' in draft:
        from .multi_species import validate_config
        validate_config(draft)
    return deepcopy(draft)


def validate_project_results(calculation, window):
    draft = calculation['input']
    annual = draft['project_kind'] == 'long_term'
    if calculation.get('series_resolution') != ('annual' if annual else 'daily'):
        raise ValueError('결과 시계열 단위가 프로젝트 유형과 다릅니다.')
    series = calculation.get('series')
    if not isinstance(series, list) or not 1 <= len(series) <= (2500 if annual else 732):
        raise ValueError('결과 시계열 크기를 확인해 주세요.')
    numeric = ('reference_emission_tonnes', 'scenario_emission_tonnes', 'delta_emission_tonnes', 'reduction_tonnes')
    summaries = {(row['plan'], row['region']): row for row in calculation['records']}
    pairs = set()
    for row in [*calculation['records'], *series]:
        for key in numeric:
            if key not in row or (row[key] is not None and (type(row[key]) not in (int, float) or not math.isfinite(row[key]))):
                raise ValueError('기간 감축량의 숫자·단위를 확인해 주세요.')
        for key in ('evaluated_days', 'active_days', 'scheduled_days'):
            if type(row.get(key)) is not int or not 0 <= row[key] <= 1830:
                raise ValueError('평가일수·시행일수를 확인해 주세요.')
        if not row['active_days'] <= row['scheduled_days'] <= row['evaluated_days']:
            raise ValueError('시행일수가 평가일수보다 많습니다.')
    start, end = map(date.fromisoformat, window)
    for row in series:
        key = (row.get('plan'), row.get('region'))
        if key not in summaries or (not annual and row['region'] != draft['region']):
            raise ValueError('결과 시계열의 대안·지역을 확인해 주세요.')
        period = row.get('period')
        if annual:
            if period not in [str(y) for y in range(start.year, end.year + 1)]:
                raise ValueError('시계열 연도가 평가기간 밖입니다.')
        elif not isinstance(period, str) or not start <= date.fromisoformat(period) <= end:
            raise ValueError('시계열 날짜가 평가기간 밖입니다.')
        pair = (*key, period)
        if pair in pairs:
            raise ValueError('결과 시계열의 기간이 중복되었습니다.')
        pairs.add(pair)
    for key, summary in summaries.items():
        if not annual and key[1] != draft['region']:
            continue
        rows = [row for row in series if (row['plan'], row['region']) == key]
        expected = end.year - start.year + 1 if annual else (end - start).days + 1
        if len(rows) != expected:
            raise ValueError('결과 시계열에서 평가기간 일부가 누락되었습니다.')
        for field in numeric:
            total = None if any(row[field] is None for row in rows) else sum(row[field] for row in rows)
            value = summary[field]
            if (total is None) != (value is None) or (total is not None and not math.isclose(total, value, rel_tol=1e-10, abs_tol=1e-10)):
                raise ValueError('시계열 합계와 지역 요약이 다릅니다.')
