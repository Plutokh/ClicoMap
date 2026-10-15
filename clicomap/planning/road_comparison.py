"""Bounded road-NOx daily allocation and deterministic policy sensitivity."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from datetime import date
import math

import numpy as np
import pandas as pd

from clicomap.scenarios.assessment import ReferencePathway
from clicomap.scenarios.regional import PolicyScenario
from .drafts import active_reference, evaluation_window

VERSION = 'road_nox_ab_v1'
SECTOR = '도로이동오염원'
CONDITIONS = [
    '한 시군구 도로이동 NOx만 비교합니다. 다른 배출부문은 이 결과의 재고·감축량에서 제외됩니다.',
    '기준/A/B는 같은 전체 연도 정규화 활동 프로필을 공유합니다. 부분 평가기간만 다시 정규화하지 않습니다.',
    '활동 패턴과 준수율 범위는 입력 가정입니다. 실측 정책효과 또는 예측 신뢰구간이 아닙니다.',
    '입력한 공휴일은 활동 비중만 변경합니다. 정책 시행 여부는 등록한 실제 시행일을 따릅니다.',
    '준수율 전환점은 A안 기준 준수율 고정, B안 준수율 0~100% 변화에서 기간 NOx 감축량이 같은 조건입니다.',
]


def defaults(draft):
    def rates(plan):
        policies = draft['plans'][plan]
        base = policies[0].get('compliance_fraction', 1.) if policies else 1.
        return [min(.5, base), base, max(.95, base)]
    return dict(version=VERSION, profile=dict(mode='uniform', weekday=1., weekend=.8,
        holiday=.6, months=[1.] * 12, holidays=[],
        source='사용자 입력 상대 활동 가정 · 실측 자료 미연결'),
        compliance={p: rates(p) for p in ('A', 'B')})


def _number(value, label, low=0., high=100.):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{label}: {low:g}~{high:g} 범위의 유한한 숫자가 필요합니다.')


def validate_road_comparison(draft):
    spec = draft['road_comparison']
    if (not isinstance(spec, dict) or set(spec) != {'version', 'profile', 'compliance'}
            or spec['version'] != VERSION):
        raise ValueError('도로이동 A/B 분석의 입력 버전을 확인하세요.')
    if (draft.get('project_kind') != 'short_term' or draft['workflow'] != 'emissions'
            or draft['pollutant'] != 'NOx' or not draft['b_enabled']):
        raise ValueError('도로이동 분석은 단기 실행·NOx·A/B 비교에서 사용하세요.')
    packages = {'A': draft['plans']['A'], 'B': draft['plans']['B'], 'reference': active_reference(draft)}
    for plan, records in packages.items():
        if len(records) != 1 and (plan != 'reference' or records):
            raise ValueError('도로이동 분석에는 A/B 각각 차량 운행제한 1개, 기준은 최대 1개를 등록하세요.')
        for record in records:
            if (record['policy_type'] != 'vehicle_restriction'
                    or list(record['targets']) != [draft['region']]
                    or record.get('input_basis', 'detailed') not in ('detailed', 'policy_action_v1')
                    or (record.get('pollutants') is not None and 'NOx' not in record['pollutants'])):
                raise ValueError('활성 기준/A/B 모두 선택 시군구의 NOx 차량 운행제한을 사용하세요.')
    profile = spec['profile']
    fields = {'mode', 'weekday', 'weekend', 'holiday', 'months', 'holidays', 'source'}
    if not isinstance(profile, dict) or set(profile) != fields or profile['mode'] not in ('uniform', 'calendar'):
        raise ValueError('일별 활동 프로필 형식을 확인하세요.')
    for field in ('weekday', 'weekend', 'holiday'):
        _number(profile[field], '상대 활동량')
    if not isinstance(profile['months'], list) or len(profile['months']) != 12:
        raise ValueError('1~12월의 상대 활동량 12개가 필요합니다.')
    for value in profile['months']:
        _number(value, '월별 상대 활동량')
    if not isinstance(profile['source'], str) or not 1 <= len(profile['source'].strip()) <= 2000:
        raise ValueError('활동량 패턴의 출처 또는 가정을 1~2,000자로 입력하세요.')
    holidays = profile['holidays']
    if not isinstance(holidays, list) or len(holidays) > 732:
        raise ValueError('공휴일은 날짜 목록으로 입력하세요.')
    first, last = map(date.fromisoformat, evaluation_window(draft))
    for value in holidays:
        try:
            day = date.fromisoformat(value)
            if day.isoformat() != value or not first.year <= day.year <= last.year:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError('공휴일은 평가기간이 속한 연도의 YYYY-MM-DD 날짜로 입력하세요.') from None
    if len(set(holidays)) != len(holidays):
        raise ValueError('공휴일 날짜를 중복 입력하지 마세요.')
    compliance = spec['compliance']
    if not isinstance(compliance, dict) or set(compliance) != {'A', 'B'}:
        raise ValueError('A/B 준수율 범위가 모두 필요합니다.')
    for plan, values in compliance.items():
        if not isinstance(values, list) or len(values) != 3:
            raise ValueError('준수율은 낮음·기준·높음 세 값이 필요합니다.')
        for value in values:
            _number(value, '준수율', high=1.)
        if values != sorted(values) or values[1] != packages[plan][0].get('compliance_fraction', 1.):
            raise ValueError('준수율은 낮음 ≤ 등록 정책 기준 ≤ 높음으로 입력하세요.')
    activity_weights(draft)  # Validate a positive annual denominator, including partial-year evaluations.


def activity_weights(draft):
    """Normalize each complete calendar year; never normalize the requested window."""
    start, end = map(date.fromisoformat, evaluation_window(draft))
    profile = draft['road_comparison']['profile']
    blocks = []
    for year in range(start.year, end.year + 1):
        days = pd.date_range(f'{year}-01-01', f'{year}-12-31')
        raw = np.ones(len(days))
        if profile['mode'] == 'calendar':
            raw = np.where(days.dayofweek < 5, profile['weekday'], profile['weekend']).astype(float)
            raw[days.isin(pd.to_datetime(profile['holidays']))] = profile['holiday']
            raw *= np.asarray(profile['months'])[days.month - 1]
        denominator = math.fsum(raw)
        if denominator <= 0:
            raise ValueError(f'{year}년 전체 상대 활동량의 합계가 0입니다.')
        blocks.append(pd.Series(raw / denominator, index=days))
    return pd.concat(blocks)


def road_inventory(draft, capss):
    """One source sector only; source frames stay immutable."""
    required = {'sector', 'sgg_code', 'year', 'nox_tpy'}
    if not required <= set(capss):
        raise ValueError('도로이동 NOx 재고의 지역·부문·연도·배출량이 필요합니다.')
    road = capss.loc[capss.sector.eq(SECTOR)].copy()
    selected = road.loc[road.sgg_code.eq(draft['region']) & road.year.eq(draft['base_year']), 'nox_tpy']
    if selected.empty or selected.isna().any() or not np.isfinite(selected).all() or selected.lt(0).any():
        raise ValueError('선택 지역·기준연도의 완전한 도로이동 NOx 배출자료가 필요합니다.')
    return road


def _preferred(a, b):
    if math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-10):
        return 'tie'
    return 'B' if b > a else 'A'


def _analysis(draft, inventory_tpy, capacities, reference_reduction):
    spec = draft['road_comparison']
    compliance = spec['compliance']
    cases = []
    for i, case in enumerate(('low', 'base', 'high')):
        a = capacities['A'] * compliance['A'][i] - reference_reduction
        b = capacities['B'] * compliance['B'][i] - reference_reduction
        cases.append(dict(case=case, a_compliance=compliance['A'][i], b_compliance=compliance['B'][i],
            a_reduction_tonnes=a, b_reduction_tonnes=b, difference_b_minus_a=b-a, preferred=_preferred(a, b)))
    fixed_a = capacities['A'] * compliance['A'][1]
    threshold = fixed_a / capacities['B'] if capacities['B'] > 0 else None
    if capacities['B'] == 0:
        status = 'all_tied' if fixed_a == 0 else 'no_crossing'
    else:
        status = 'crossing' if threshold <= 1 + 1e-10 else 'outside_range'
    crossing = min(1., threshold) if status == 'crossing' else None
    grid = sorted(set([i / 20 for i in range(21)] + [compliance['B'][1]]
                      + ([crossing] if crossing is not None else [])))
    chart = [dict(b_compliance=value, plan=plan,
                  reduction_tonnes=(fixed_a if plan == 'A' else capacities['B'] * value) - reference_reduction)
             for value in grid for plan in ('A', 'B')]
    weights = activity_weights(draft)
    start, end = evaluation_window(draft)
    daily_weights = [dict(date=day.date().isoformat(), annual_fraction=float(weight))
                    for day, weight in weights.loc[start:end].items()]
    checks = [dict(year=int(year), annual_weight_sum=float(values.sum()),
                   projected_road_inventory_tpy=inventory_tpy * ReferencePathway(draft['activity'], draft['factor']).multiplier(draft['base_year'], year))
              for year, values in weights.groupby(weights.index.year)]
    return dict(version=VERSION, region=draft['region'], pollutant='NOx', sector=SECTOR,
        start=start, end=end, profile=deepcopy(spec['profile']), annual_checks=checks,
        inventory_tpy=inventory_tpy, full_compliance_reduction_tonnes=capacities,
        reference_reduction_tonnes=reference_reduction, daily_weights=daily_weights,
        cases=cases, ranking_changes={'A', 'B'} <= {row['preferred'] for row in cases},
        chart=chart, break_even=dict(status=status, b_compliance=crossing,
                                    required_b_compliance=threshold, fixed_a_compliance=compliance['A'][1]),
        interpretation='assumption_sensitivity_not_probability_interval', policy_effect_validated=False)


def analyze_road_comparison(draft, capss):
    """Local mass sensitivity is independent of the uncalibrated spatial indicator."""
    road = road_inventory(draft, capss)
    inventory_tpy = float(road.loc[road.sgg_code.eq(draft['region']) & road.year.eq(draft['base_year']), 'nox_tpy'].sum())
    weights = activity_weights(draft).loc[slice(*evaluation_window(draft))]
    pathway = ReferencePathway(draft['activity'], draft['factor'])
    def reduction(policy):
        return math.fsum(inventory_tpy * pathway.multiplier(draft['base_year'], day.year)
                         * float(weight) * policy.fraction(day) for day, weight in weights.items())
    capacities = {plan: reduction(replace(PolicyScenario(**draft['plans'][plan][0]), compliance_fraction=1.))
                  for plan in ('A', 'B')}
    reference = math.fsum(reduction(PolicyScenario(**record)) for record in active_reference(draft))
    return _analysis(draft, inventory_tpy, capacities, reference)


def validate_saved_analysis(calculation):
    """Check the hash, scope, deterministic rows, and agreement with saved base results."""
    from .documents import fingerprint
    draft = calculation['input']
    if 'road_comparison' not in draft:
        if 'road_analysis' in calculation or 'road_analysis_hash' in calculation:
            raise ValueError('도로이동 분석 결과에 대응하는 입력이 없습니다.')
        return
    analysis = calculation.get('road_analysis')
    if not isinstance(analysis, dict) or calculation.get('road_analysis_hash') != fingerprint(analysis):
        raise ValueError('도로이동 분석 결과와 저장된 기록이 일치하지 않습니다.')
    inventory = analysis.get('inventory_tpy')
    reference = analysis.get('reference_reduction_tonnes')
    capacities = analysis.get('full_compliance_reduction_tonnes')
    if not isinstance(capacities, dict) or set(capacities) != {'A', 'B'}:
        raise ValueError('도로이동 분석의 대안 배출량 형식을 확인하세요.')
    for value in (inventory, reference, *capacities.values()):
        _number(value, '도로이동 분석 배출량', high=1e15)
    if analysis != _analysis(draft, inventory, capacities, reference):
        raise ValueError('도로이동 분석의 범위·활동량·가정별 결과가 입력과 다릅니다.')
    for row in analysis['cases']:
        if row['case'] != 'base':
            continue
        for plan, field in (('A', 'a_reduction_tonnes'), ('B', 'b_reduction_tonnes')):
            saved = next(r for r in calculation['records'] if r['plan'] == plan and r['region'] == draft['region'])
            if saved.get('reduction_tonnes') is None or not math.isclose(saved['reduction_tonnes'], row[field], rel_tol=1e-9, abs_tol=1e-9):
                raise ValueError('준수율 기준 결과와 저장된 기간 감축량이 다릅니다.')
