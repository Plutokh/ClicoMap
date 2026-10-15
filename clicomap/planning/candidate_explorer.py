"""Finite, reproducible road-NOx exploration; no optimizer or fitted cost claims."""
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import date
import math
import json

import numpy as np
import pandas as pd

from clicomap.scenarios.assessment import ReferencePathway
from clicomap.scenarios.regional import PolicyScenario
from .drafts import active_reference, evaluation_window
from .road_comparison import defaults as road_defaults, activity_weights, road_inventory
from .decision_review import defaults as review_defaults


VERSION = 'road_candidates_v1'


def defaults(draft):
    start, end = evaluation_window(draft)
    template = asdict(PolicyScenario('vehicle_restriction', (draft['region'],), start, end, 50.,
        effect_mode='temporary', pollutants=('NOx',), target_group='도로이동 대상 차량군 · 범위 가정',
        assumption_note='대상 도로 배출 비중 50%, 대상 주행 감소 100%의 탐색 가정. 실측 효과 미검증.'))
    records = draft['plans']['A']
    if len(records) == 1 and records[0]['policy_type'] == 'vehicle_restriction' and list(records[0]['targets']) == [draft['region']]:
        template = deepcopy(records[0])
        template.update(start_date=start, end_date=end)
    days = [d.date().isoformat() for d in pd.date_range(start, end)]
    allowed = days if template.get('active_dates') is None else [d for d in days if d in template['active_dates']]
    template['active_dates'] = None
    template['effect_mode'] = 'temporary'
    template['targets'] = [draft['region']]
    template['pollutants'] = ['NOx']
    review = draft.get('decision_review', review_defaults())
    return dict(version=VERSION, budget_million_krw=review['budget_million_krw'],
        max_restriction_days=min(review['max_restriction_days'] if review['max_restriction_days'] is not None else len(days), len(days)),
        minimum_reduction_tonnes=review['minimum_reduction_tonnes'] or 0., eligible_dates=allowed,
        compliance_grid=[i / 10 for i in range(5, 11)], schedule_order='earliest', template=template,
        costs=dict(setup=None, per_day=None, per_compliance_day=None), source='')


def _number(value, high, label):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= high:
        raise ValueError(f'{label}: 0~{high:g} 범위의 유한한 숫자가 필요합니다.')


def validate_config(draft, config):
    if draft.get('project_kind') != 'short_term' or draft['workflow'] != 'emissions' or draft['pollutant'] != 'NOx':
        raise ValueError('후보 탐색은 한 시군구의 단기 도로이동 NOx에서 사용하세요.')
    expected = set(defaults(draft))
    if isinstance(config, dict) and 'decision_cases' in config:
        expected.add('decision_cases')
    if not isinstance(config, dict) or set(config) != expected or config['version'] != VERSION:
        raise ValueError('후보 탐색 입력의 형식과 버전을 확인하세요.')
    if 'decision_cases' in config:
        from .candidate_decision import validate_cases
        validate_cases(config['decision_cases'])
    start, end = map(date.fromisoformat, evaluation_window(draft))
    if start > end or (end - start).days >= 30:
        raise ValueError('탐색 평가기간은 최대 30일입니다.')
    if config['budget_million_krw'] is not None:
        _number(config['budget_million_krw'], 1e12, '예산')
    _number(config['minimum_reduction_tonnes'], 1e12, '최소 감축 목표')
    if type(config['max_restriction_days']) is not int or not 0 <= config['max_restriction_days'] <= 30:
        raise ValueError('최대 제한일은 0~30일의 정수로 입력하세요.')
    dates = config['eligible_dates']
    if not isinstance(dates, list) or len(dates) > 30 or any(not isinstance(d, str) for d in dates) or len(set(dates)) != len(dates):
        raise ValueError('시행 가능일은 중복 없는 최대 30일 목록이어야 합니다.')
    for value in dates:
        try:
            day = date.fromisoformat(value)
            if day.isoformat() != value or not start <= day <= end:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError('시행 가능일은 평가기간 안의 YYYY-MM-DD 날짜여야 합니다.') from None
    rates = config['compliance_grid']
    if not isinstance(rates, list) or not 1 <= len(rates) <= 21:
        raise ValueError('준수율 후보는 1~21개를 입력하세요.')
    for value in rates:
        _number(value, 1., '준수율')
    if rates != sorted(set(rates)):
        raise ValueError('준수율 후보는 중복 없이 오름차순이어야 합니다.')
    if config['schedule_order'] not in ('earliest', 'activity'):
        raise ValueError('지원하지 않는 시행일 선택 방식입니다.')
    costs = config['costs']
    if not isinstance(costs, dict) or set(costs) != {'setup', 'per_day', 'per_compliance_day'}:
        raise ValueError('준비비·시행일당 비용·준수율별 비용을 확인하세요.')
    for value in costs.values():
        if value is not None:
            _number(value, 1e12, '추가 공공 지출 단가')
    if all(v is not None for v in costs.values()):
        maximum = costs['setup'] + min(config['max_restriction_days'], len(dates)) * (costs['per_day'] + costs['per_compliance_day'] * max(rates))
        _number(maximum, 1e12, '후보의 전체 추가 공공 지출')
    if not isinstance(config['source'], str) or not 1 <= len(config['source'].strip()) <= 2000:
        raise ValueError('비용과 판단 조건의 근거·가정을 입력하세요.')
    try:
        policy = PolicyScenario(**config['template'])
        policy.validate([draft['region']])
    except (TypeError, KeyError) as exc:
        raise ValueError('탐색할 차량 운행제한의 입력 형식을 확인하세요.') from exc
    if (policy.policy_type != 'vehicle_restriction' or list(policy.targets) != [draft['region']]
            or policy.start_date != draft['start'] or policy.end_date != draft['end']
            or policy.active_dates is not None or policy.input_basis not in ('detailed', 'policy_action_v1')
            or policy.effect_mode != 'temporary'
            or policy.pollutants != ('NOx',) and policy.pollutants != ['NOx']):
        raise ValueError('탐색 기준은 선택 지역·평가기간의 NOx 차량 운행제한이어야 합니다.')
    reference = active_reference(draft)
    if len(reference) > 1:
        raise ValueError('탐색의 예정 기준 조치는 최대 한 개입니다.')
    for raw in reference:
        ref = PolicyScenario(**raw)
        ref.validate([draft['region']])
        if ref.policy_type != 'vehicle_restriction' or (ref.pollutants is not None and 'NOx' not in ref.pollutants):
            raise ValueError('예정 기준도 선택 지역의 NOx 차량 운행제한이어야 합니다.')
        if 'decision_cases' in config and ref.input_basis not in ('detailed', 'policy_action_v1'):
            raise ValueError('공통 가정 비교의 예정 기준은 준수율·주행 감소를 적용할 수 있는 세부 차량 운행제한이어야 합니다.')


def context(draft):
    """A/B are outputs; reference, activity and period are shared search inputs."""
    return dict(scope={k: deepcopy(draft[k]) for k in ('workflow', 'project_kind', 'region', 'base_year',
        'pollutant', 'start', 'end', 'period_mode', 'activity', 'factor', 'reference_mode')},
        reference=deepcopy(active_reference(draft)),
        profile=deepcopy(draft.get('road_comparison', road_defaults(draft))['profile']))


def _inventory(draft, capss):
    road = road_inventory(draft, capss)
    selected = road.loc[road.sgg_code.eq(draft['region']) & road.year.eq(draft['base_year'])]
    if len(selected) != 1:
        raise ValueError('선택 지역·기준연도의 도로 배출량은 중복 없는 한 행이어야 합니다.')
    return float(selected.iloc[0].nox_tpy)


def source_hash(draft, capss, config, versions):
    from .documents import fingerprint
    return fingerprint(dict(context=context(draft), config=config, inventory_tpy=_inventory(draft, capss), versions=versions))


def explore(draft, capss, config, versions=None):
    """Each prefix is one declared schedule strategy, not all calendar subsets."""
    if 'compound_comparison' in draft:
        raise ValueError('차량 단독 후보 탐색은 복합 비교를 끈 뒤 사용하세요.')
    from .documents import fingerprint
    from .validation import validate_draft
    validate_config(draft, config)
    inventory = _inventory(draft, capss)
    trial = deepcopy(draft)
    trial.pop('candidate_explorer', None)
    trial.update(b_enabled=True, road_comparison=deepcopy(draft.get('road_comparison', road_defaults(draft))))
    for plan in ('A', 'B'):
        trial['plans'][plan] = [deepcopy(config['template'])]
    trial['road_comparison']['compliance'] = {p: [0., config['template'].get('compliance_fraction', 1.), 1.] for p in ('A', 'B')}
    validate_draft(trial, capss.sgg_code.astype(str).unique().tolist(), [])
    weights = activity_weights(trial).loc[slice(*evaluation_window(trial))]
    pathway = ReferencePathway(draft['activity'], draft['factor'])
    daily = {d.date().isoformat(): inventory * pathway.multiplier(draft['base_year'], d.year) * float(w) for d, w in weights.items()}
    reference = math.fsum(daily[d] * PolicyScenario(**raw).fraction(pd.Timestamp(d)) for raw in active_reference(draft) for d in daily)
    dates = sorted(config['eligible_dates'], key=lambda d: (-daily[d], d) if config['schedule_order'] == 'activity' else (d,))
    rows = []
    complete = all(v is not None for v in config['costs'].values())
    costs = config['costs']
    # Also evaluate longer prefixes for explicit day-limit relaxation guidance.
    # They stay outside the selectable grid until the user changes that limit.
    for count in range(1, len(dates) + 1):
        active = sorted(dates[:count])
        for rate in config['compliance_grid']:
            policy = replace(PolicyScenario(**config['template']), active_dates=tuple(active), compliance_fraction=rate)
            # Match the engine's annual-rate subtraction and yearly NumPy sum.
            # Strict target checks must not change at an exact floating-point boundary.
            yearly = []
            for year in weights.index.year.unique():
                annual = inventory * pathway.multiplier(draft['base_year'], int(year))
                delta = []
                for day, weight in weights.loc[weights.index.year == year].items():
                    ref_fraction = sum(PolicyScenario(**raw).fraction(day) for raw in active_reference(draft))
                    delta.append((annual * (1 - policy.fraction(day)) - annual * (1 - ref_fraction)) * float(weight))
                yearly.append(np.asarray(delta).sum())
            reduction = json.loads(pd.Series([-float(np.asarray(yearly).sum())]).to_json(double_precision=15))['0']
            outlay = costs['setup'] + count * (costs['per_day'] + costs['per_compliance_day'] * rate) if complete else None
            budget = config['budget_million_krw']
            checks = dict(budget='not_set' if budget is None else 'unknown' if outlay is None else 'pass' if outlay <= budget else 'fail',
                restriction_days='pass', minimum_reduction='pass' if reduction >= config['minimum_reduction_tonnes'] else 'fail')
            status = 'fail' if 'fail' in checks.values() else 'unknown' if 'unknown' in checks.values() else 'pass'
            rate_id = f'{int(round(rate * 1000000)):06d}' if rate * 1000000 == round(rate * 1000000) else fingerprint(rate)[:16]
            row = dict(candidate_id=f'd{count:02d}-c{rate_id}', scheduled_days=count,
                compliance=rate, active_dates=active, reduction_tonnes=reduction, budget_outlay=outlay,
                unit_cost_million_krw_per_tonne=outlay / reduction if outlay is not None and reduction > 0 else None,
                checks=checks, status=status, policy=asdict(policy))
            rows.append(row)
    all_rows = rows
    rows = [r for r in all_rows if r['scheduled_days'] <= config['max_restriction_days']]
    feasible = [r for r in rows if r['status'] == 'pass']
    least = min((r for r in feasible if r['budget_outlay'] is not None),
        key=lambda r: (r['budget_outlay'], r['scheduled_days'], -r['reduction_tonnes'], r['candidate_id']), default=None)
    best = max(feasible, key=lambda r: (r['reduction_tonnes'], -r['scheduled_days'], r['candidate_id']), default=None)
    result = dict(version=VERSION, input=deepcopy(config), context=context(draft), versions=deepcopy(versions or {}),
        inventory_tpy=inventory, reference_reduction_tonnes=reference, candidates=rows,
        source_hash=source_hash(draft, capss, config, versions or {}),
        feasible_count=len(feasible), cheapest_id=least['candidate_id'] if least else None,
        maximum_reduction_id=best['candidate_id'] if best else None, policy_effect_validated=False,
        interpretation='declared_grid_and_cost_assumptions_not_global_optimum')
    from .candidate_decision import build_decision
    result['decision'] = build_decision(draft, config, rows, all_rows, weights, inventory, versions or {})
    result['result_hash'] = fingerprint(result)
    return result


def apply_pair(draft, result, a_id, b_id, capss, versions=None):
    """Recompute before mutation; stale or modified search results cannot transfer."""
    if 'compound_comparison' in draft:
        raise ValueError('차량 단독 후보로 복합 A/B를 교체할 수 없습니다. 복합 비교를 먼저 끄세요.')
    from .documents import fingerprint
    from .validation import validate_draft
    if result.get('source_hash') != source_hash(draft, capss, result['input'], versions or {}):
        raise ValueError('지역·기간·활동량·기준·자료가 바뀌었습니다. 후보를 다시 탐색하세요.')
    actual = explore(draft, capss, result['input'], versions)
    if fingerprint(result) != fingerprint(actual):
        raise ValueError('탐색 기록이 원 계산과 다릅니다. 다시 탐색하세요.')
    selected = {p: next((r for r in actual['candidates'] if r['candidate_id'] == key), None) for p, key in (('A', a_id), ('B', b_id))}
    if any(r is None or r['status'] != 'pass' for r in selected.values()):
        raise ValueError('조건을 충족한 후보를 A/B 각각 선택하세요.')
    changed = deepcopy(draft)
    changed['candidate_explorer'] = deepcopy(actual['input'])
    changed['b_enabled'] = True
    changed['road_comparison'] = deepcopy(draft.get('road_comparison', road_defaults(draft)))
    changed['road_comparison']['profile'] = deepcopy(actual['context']['profile'])
    review = deepcopy(changed.get('decision_review', review_defaults()))
    config = actual['input']
    note = (f"탐색 {actual['result_hash'][:12]} · 기간 {draft['start']}~{draft['end']} · 비용(백만원): "
        f"준비비 {config['costs']['setup']} + 시행일×(일 기본비 {config['costs']['per_day']} + "
        f"준수율×일 추가비 {config['costs']['per_compliance_day']}). 기준 대비 추가 공공 지출 가정. {config['source']}")
    review.update(budget_million_krw=config['budget_million_krw'], minimum_reduction_tonnes=config['minimum_reduction_tonnes'],
        max_restriction_days=config['max_restriction_days'], constraint_source=note)
    for plan, value in review['nonmonetary'].items():
        if value.strip() and not value.startswith('이전 대안 메모 · 재검토 필요:'):
            review['nonmonetary'][plan] = ('이전 대안 메모 · 재검토 필요: ' + value)[:4000]
    for plan, row in selected.items():
        policy = deepcopy(row['policy'])
        policy['assumption_note'] = (policy['assumption_note'] + '\n' + note)[-4000:]
        changed['plans'][plan] = [policy]
        changed['road_comparison']['compliance'][plan] = [0., row['compliance'], 1.]
        review['budget_outlay'][plan] = row['budget_outlay']
    changed['decision_review'] = review
    # Existing total/social cost assumptions belong to the replaced policies.
    if 'decision_support' in changed and 'economics' in changed['decision_support']:
        from .economics import empty_economics
        changed['decision_support']['economics'] = empty_economics()
    validate_draft(changed, capss.sgg_code.astype(str).unique().tolist(), [])
    return changed
