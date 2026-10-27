"""Explain bounded candidate decisions without inventing probabilities or evidence."""
from copy import deepcopy
from dataclasses import replace
import math

import numpy as np
import pandas as pd

from .drafts import active_reference
from clicomap.scenarios.assessment import ReferencePathway
from clicomap.scenarios.regional import PolicyScenario


CASE_VERSION = 'road_decision_cases_v1'
CASE_NAMES = {'low': '효과 낮음·비용 높음', 'base': '기준 가정', 'high': '효과 높음·비용 낮음'}
MULTIPLIERS = ('compliance', 'activity', 'driving_reduction', 'cost')


def case_defaults():
    # Neutral values ask the user to declare ranges; they are not calibrated priors.
    return dict(version=CASE_VERSION, source='', cases=[
        dict(case=key, **{field: 1. for field in MULTIPLIERS}) for key in CASE_NAMES])


def validate_cases(spec):
    if not isinstance(spec, dict) or set(spec) != {'version', 'source', 'cases'} or spec['version'] != CASE_VERSION:
        raise ValueError('공통 가정 비교의 형식과 버전을 확인하세요.')
    if not isinstance(spec['source'], str) or not 1 <= len(spec['source'].strip()) <= 2000:
        raise ValueError('공통 가정 범위의 근거 또는 명시적 가정을 입력하세요.')
    cases = spec['cases']
    if not isinstance(cases, list) or len(cases) != 3:
        raise ValueError('공통 가정은 낮음·기준·높음 세 조건이 필요합니다.')
    for row, key in zip(cases, CASE_NAMES):
        if not isinstance(row, dict) or set(row) != {'case', *MULTIPLIERS} or row['case'] != key:
            raise ValueError('공통 가정 조건의 순서와 항목을 확인하세요.')
        for field in MULTIPLIERS:
            value = row[field]
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 3:
                raise ValueError('공통 가정 배율은 0~3의 유한한 숫자여야 합니다.')
    if any(cases[1][field] != 1 for field in MULTIPLIERS):
        raise ValueError('기준 가정의 배율은 모두 1이어야 합니다.')
    for field in MULTIPLIERS:
        values = [row[field] for row in cases]
        expected = sorted(values, reverse=field == 'cost')
        if values != expected:
            raise ValueError('효과 배율은 낮음 ≤ 기준 ≤ 높음, 비용 배율은 반대 순서로 입력하세요.')


def rounded_mass(value):
    # Same 15-decimal serialization as the planning summary, including exact targets.
    import json
    return json.loads(pd.Series([value]).to_json(double_precision=15))['0']


def checks(config, reduction, cost, days):
    budget = config['budget_million_krw']
    result = dict(budget='not_set' if budget is None else 'unknown' if cost is None else 'pass' if cost <= budget else 'fail',
        restriction_days='pass' if days <= config['max_restriction_days'] else 'fail',
        minimum_reduction='pass' if reduction >= config['minimum_reduction_tonnes'] else 'fail')
    return result, 'fail' if 'fail' in result.values() else 'unknown' if 'unknown' in result.values() else 'pass'


def _relaxations(config, all_rows):
    """Offer single and joint changes inside the same declared schedule strategy."""
    examined = len(all_rows)
    costs = config['costs']
    if all(value is not None for value in costs.values()):
        # A new day limit must validate every rate in the saved grid, not only
        # the rate of the proposed candidate.
        all_rows = [r for r in all_rows if costs['setup'] + r['scheduled_days'] *
            (costs['per_day'] + costs['per_compliance_day'] * max(config['compliance_grid'])) <= 1e12]
    budget, target, limit = config['budget_million_krw'], config['minimum_reduction_tonnes'], config['max_restriction_days']
    def affordable(row):
        return budget is None or row['budget_outlay'] is not None and row['budget_outlay'] <= budget
    single = {}
    if budget is not None:
        pool = [r for r in all_rows if r['scheduled_days'] <= limit and r['reduction_tonnes'] >= target
                and r['budget_outlay'] is not None and r['budget_outlay'] <= 1e12]
        best = min(pool, key=lambda r: (r['budget_outlay'], r['scheduled_days'], r['candidate_id']), default=None)
        if best and best['budget_outlay'] > budget:
            single['budget_million_krw'] = dict(value=best['budget_outlay'], candidate_id=best['candidate_id'])
    pool = [r for r in all_rows if r['scheduled_days'] <= limit and affordable(r) and r['reduction_tonnes'] >= 0]
    best = max(pool, key=lambda r: (r['reduction_tonnes'], -r['scheduled_days'], r['candidate_id']), default=None)
    if best and best['reduction_tonnes'] < target:
        single['minimum_reduction_tonnes'] = dict(value=best['reduction_tonnes'], candidate_id=best['candidate_id'])
    pool = [r for r in all_rows if affordable(r) and r['reduction_tonnes'] >= target]
    best = min(pool, key=lambda r: (r['scheduled_days'], r['candidate_id']), default=None)
    if best and best['scheduled_days'] > limit:
        single['max_restriction_days'] = dict(value=best['scheduled_days'], candidate_id=best['candidate_id'])
    proposals = []
    for row in all_rows:
        outlay = row['budget_outlay']
        if row['reduction_tonnes'] < 0 or budget is not None and (outlay is None or outlay > 1e12):
            continue
        delta = [0. if budget is None else max(0., outlay - budget),
                 max(0, row['scheduled_days'] - limit), max(0., target - row['reduction_tonnes'])]
        if not any(delta):
            continue
        proposals.append(dict(candidate_id=row['candidate_id'], budget_increase=delta[0], extra_days=delta[1],
            target_decrease=delta[2], changes=sum(v > 0 for v in delta),
            conditions=dict(budget_million_krw=None if budget is None else max(budget, outlay),
                max_restriction_days=max(limit, row['scheduled_days']), minimum_reduction_tonnes=min(target, row['reduction_tonnes'])),
            active_dates=deepcopy(row['active_dates']), reduction_tonnes=row['reduction_tonnes'], budget_outlay=outlay))
    # Keep alternatives requiring no strictly larger relaxation in all dimensions.
    fields = ('budget_increase', 'extra_days', 'target_decrease')
    frontier = [r for r in proposals if not any(
        all(other[k] <= r[k] for k in fields) and any(other[k] < r[k] for k in fields) for other in proposals)]
    unique = {}
    for row in sorted(frontier, key=lambda r: (r['changes'], r['extra_days'], r['budget_increase'], r['target_decrease'], r['candidate_id'])):
        unique.setdefault(tuple(row[k] for k in fields), row)
    return dict(single=single, joint=list(unique.values())[:8], joint_count=len(unique),
        checked_candidates=examined, input_bound_excluded_candidates=examined-len(all_rows), available_days=len(config['eligible_dates']),
        scope='same_eligible_dates_prefix_strategy_and_compliance_grid', changes_applied=False)


def _case_rows(draft, config, rows, weights, inventory):
    spec = config.get('decision_cases')
    if spec is None:
        return None
    pathway = ReferencePathway(draft['activity'], draft['factor'])
    def altered(raw, case):
        policy = PolicyScenario(**raw)
        return replace(policy, compliance_fraction=min(1., policy.compliance_fraction * case['compliance']),
            activity_reduction_fraction=min(1., policy.activity_reduction_fraction * case['driving_reduction']))
    results = []
    complete = all(v is not None for v in config['costs'].values())
    for row in rows:
        for case in spec['cases']:
            policy = altered(row['policy'], case)
            refs = [altered(raw, case) for raw in active_reference(draft)]
            if case['case'] == 'base':
                reduction, outlay = row['reduction_tonnes'], row['budget_outlay']
            else:
                yearly = []
                for year in weights.index.year.unique():
                    annual = inventory * pathway.multiplier(draft['base_year'], int(year)) * case['activity']
                    delta = [(annual * (1 - policy.fraction(day)) - annual * (1 - sum(ref.fraction(day) for ref in refs))) * float(weight)
                             for day, weight in weights.loc[weights.index.year == year].items()]
                    yearly.append(np.asarray(delta).sum())
                reduction = rounded_mass(-float(np.asarray(yearly).sum()))
                costs = config['costs']
                outlay = (costs['setup'] + row['scheduled_days'] * (costs['per_day'] + costs['per_compliance_day'] * policy.compliance_fraction)) * case['cost'] if complete else None
            state, status = checks(config, reduction, outlay, row['scheduled_days'])
            results.append(dict(candidate_id=row['candidate_id'], case=case['case'], reduction_tonnes=reduction,
                budget_outlay=outlay, realized_compliance=policy.compliance_fraction,
                realized_driving_reduction=policy.activity_reduction_fraction, checks=state, status=status))
    summaries = []
    for row in rows:
        group = [r for r in results if r['candidate_id'] == row['candidate_id']]
        summaries.append(dict(candidate_id=row['candidate_id'], passed_cases=sum(r['status'] == 'pass' for r in group),
            unknown_cases=sum(r['status'] == 'unknown' for r in group), all_cases_pass=all(r['status'] == 'pass' for r in group),
            minimum_reduction_tonnes=min(r['reduction_tonnes'] for r in group),
            maximum_budget_outlay=max(r['budget_outlay'] for r in group) if complete else None))
    return dict(input=deepcopy(spec), rows=results, summaries=summaries,
        robust_ids=[r['candidate_id'] for r in summaries if r['all_cases_pass']],
        interpretation='three_declared_conditions_not_probability_or_forecast_interval',
        same_schedules=True, same_perturbed_reference=True, rates_capped_at_one=True)


def build_decision(draft, config, rows, all_rows, weights, inventory, versions):
    from .road_comparison import activity_weights
    from .capss_inventory import source_label
    profile = draft.get('road_comparison', {}).get('profile')
    if profile is None:
        from .road_comparison import defaults
        profile = defaults(draft)['profile']
    policy = config['template']
    evidence = [
        dict(item='도로이동 NOx 재고', kind='입력 자료', value=f"{inventory:g} t/년 · {draft['base_year']}년 · {draft['region']}",
            source=source_label(versions,draft['base_year']) or str(versions.get('capss_sector_yearly.parquet', '자료 버전 미제공')),
            limit='현재 계산에 사용한 지역·부문 재고. 자료 버전은 독립 효과 검증이나 원본 전자서명이 아닙니다.'),
        dict(item='일별 활동 배분', kind='사용자 가정', value='균등 배분' if profile['mode'] == 'uniform' else '평일·주말·공휴일·월별 상대 활동',
            source=profile['source'], limit='전체 연도 합계를 1로 정규화합니다. 관측 교통량 연결은 아직 없습니다.'),
        dict(item='대상 차량과 적용 비중', kind='사용자 가정', value=f"{policy['target_group']} · 대상 비중 {policy['reduction_pct']:g}% · 적용 {policy['eligible_fraction']:.1%}",
            source=policy['assumption_note'], limit='차종·연식·주행거리에 따른 대상 배출량 검증은 아직 없습니다.'),
        dict(item='예상 준수율과 주행 감소', kind='사용자 가정', value=f"준수율 후보 {config['compliance_grid']} · 준수 차량 주행 감소 {policy['activity_reduction_fraction']:.1%}",
            source=config['source'], limit='실측 참여율이 아닙니다. 제외·시간대·효율 계수도 함께 적용합니다.'),
        dict(item='추가 공공 지출', kind='입력 비용 또는 명시적 가정', value=str(config['costs']), source=config['source'],
            limit='준비비 + 시행일수 × (일 기본비 + 준수율 × 일 추가비). 미입력은 0이 아닙니다. 할인·편익 차감 없이 기준 대비 추가 지출을 계산합니다.'),
        dict(item='정책 효과의 검증 범위', kind='독립 검증 미완료', value='조건부 배출 질량 비교', source='현재 도로이동 NOx 계산 계약',
            limit='이 결과로 PM2.5 농도·건강 편익·실제 인과효과를 검증한 것은 아닙니다.')]
    if draft['base_year'] == 2020:
        evidence[0]['limit'] += ' 기존 기본 입력의 2020 CAPSS 오류가 알려져 있으므로 보정본 적용 여부를 확인해야 합니다.'
    if config.get('decision_cases') is not None:
        evidence.append(dict(item='공통 가정 범위', kind='사용자 가정', value='효과 낮음 / 기준 / 효과 높음의 세 조건',
            source=config['decision_cases']['source'], limit='같은 시행일을 유지하고 기준계획도 같은 배율로 변경합니다. 조건 충족 횟수는 성공 확률이 아닙니다.'))
    return dict(version='road_candidate_decision_v1',
        failure_counts={key: sum(r['checks'][key] == 'fail' for r in rows) for key in ('budget', 'minimum_reduction')},
        unknown_budget_count=sum(r['checks']['budget'] == 'unknown' for r in rows),
        missing_cost_fields=[key for key, value in config['costs'].items() if value is None],
        relaxations=_relaxations(config, all_rows), cases=_case_rows(draft, config, rows, weights, inventory),
        margins=[dict(candidate_id=r['candidate_id'], budget_remaining=None if config['budget_million_krw'] is None or r['budget_outlay'] is None else config['budget_million_krw'] - r['budget_outlay'],
            remaining_days=config['max_restriction_days'] - r['scheduled_days'], reduction_margin=r['reduction_tonnes'] - config['minimum_reduction_tonnes']) for r in rows],
        evidence=evidence, annual_weights=[dict(year=int(year), sum=float(group.sum())) for year, group in
            activity_weights(
                {**draft, 'road_comparison': {**draft.get('road_comparison', {}), 'profile': profile}}).groupby(lambda day: day.year)],
        evaluation_weight_sum=float(weights.sum()), policy_effect_validated=False)
