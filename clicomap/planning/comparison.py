"""Existing comparison arithmetic, extracted unchanged from the cached UI adapter."""
import json
import numpy as np
import pandas as pd
from clicomap.scenarios.assessment import _PreparedAssessment, ReferencePathway, simulate_paired, simulate_period
from clicomap.scenarios.regional import PolicyScenario
from clicomap.scenarios.project_assessment import _ProjectSummary, _simulate_projects
from .contracts import PlanningRequest, PlanningInputs
from .drafts import active_reference, evaluation_window

EMISSION_CONDITIONS = [
    'CAPSS 재고에 이미 반영된 과거 정책은 추가 감축으로 등록하지 않습니다.',
    '기준과 A/B는 같은 재고·활동량 경로·기상·외부 조건을 공유합니다.',
    '배출률(t/년 상당)을 날짜별로 계산한 뒤 평가기간 평균을 표시합니다. 실제 감축 실적이 아닙니다.',
    '날짜별 바람 자료가 없으면 거리 가중치를 사용합니다. 국외 유입량은 정량 추정하지 않습니다.',
    '주변 영향지표는 다른 지역의 배출 변화와의 연결 정도이며 이동 질량이나 PM2.5 농도가 아닙니다.',
    '물질·지역·기간에 맞는 농도 반응 모델이 없어 PM2.5 농도 변화는 미산출입니다.',
]

PROJECT_CONDITIONS = [EMISSION_CONDITIONS[0], EMISSION_CONDITIONS[1],
    '기간 감축량은 일별 배출 질량의 합계입니다. CAPSS 연간 배출량을 365/366일로 균등 배분한 가정입니다.',
    '차량 2부제는 대상·제외·제한 비중·준수율·주행 감소·운영 시간대 활동 비중을 각각 적용합니다.',
    '공휴일 자동 판단은 하지 않습니다. 선택한 실제 시행일만 적용하며 운영시간 비중도 입력 가정입니다.',
    *EMISSION_CONDITIONS[3:]]


def calculate_project(d: PlanningRequest, inputs: PlanningInputs, progress=None):
    capss, edges, weather, codes = inputs.capss, inputs.edges, inputs.weather, inputs.codes
    annual_weights = None
    if 'road_comparison' in d:
        from .road_comparison import road_inventory, activity_weights
        capss, annual_weights = road_inventory(d, capss), activity_weights(d)
    start, end = evaluation_window(d)
    reference = [PolicyScenario(**s) for s in active_reference(d)]
    records, series = [], []
    plans = ('A', 'B') if d['b_enabled'] else ('A',)
    packages = [[PolicyScenario(**s) for s in d['plans'][plan]] for plan in plans]
    summaries = [_ProjectSummary('annual' if d['project_kind'] == 'long_term' else 'daily', d['region']) for _ in plans]
    for chunks in _simulate_projects(capss, edges, codes, packages,
            start, end, d['base_year'], d['pollutant'], reference, ReferencePathway(d['activity'], d['factor']),
            weather, d['max_km'], d['decay_km'], d['spill'], d['background'],
            annual_weights=annual_weights, progress=progress):
        for summary, chunk in zip(summaries, chunks):
            summary.add(chunk)
    for plan, summary in zip(plans, summaries):
        totals, detail = summary.finish()
        totals = totals.rename(columns={'sgg_code': 'region'}).assign(plan=plan, delta_pm25=np.nan,
            concentration_status='이 지역·정책·기간의 농도 반응 모델 미지원', result_status='assumption_only',
            policy_effect_validated=False)
        detail = detail.rename(columns={'sgg_code': 'region'}).assign(plan=plan)
        records.extend(json.loads(totals.to_json(orient='records', double_precision=15)))
        series.extend(json.loads(detail.to_json(orient='records', double_precision=15)))
    return records, series


def calculate_emissions(d: PlanningRequest, inputs: PlanningInputs):
    capss, edges, weather, codes = inputs.capss, inputs.edges, inputs.weather, inputs.codes
    start, end = evaluation_window(d)
    references = [PolicyScenario(**s) for s in active_reference(d)]
    pathway = ReferencePathway(d['activity'], d['factor'])
    has_weather = weather is not None and pd.to_datetime(weather.date).between(start, end).any()
    prepared = _PreparedAssessment(capss, edges, codes, d['base_year'], d['pollutant'], d['max_km'], d['decay_km'])
    # All dates and both plans share the same distance-only transport when wind is absent.
    transport = None if has_weather else prepared.distance
    records = []
    for plan in ('A', 'B') if d['b_enabled'] else ('A',):
        policies = [PolicyScenario(**s) for s in d['plans'][plan]]
        if not has_weather:
            # Exact grouping, not end-of-year sampling: with distance-only transport,
            # the existing engine depends only on year and every policy's daily fraction.
            # Enumerate ALL days so temporary policies, ramps and leap days are retained.
            groups = {}
            for day in pd.date_range(start, end):
                key = (day.year, *(p.fraction(day) for p in [*references, *policies]))
                if key not in groups:
                    groups[key] = [day, 0]
                groups[key][1] += 1
            blocks = []
            for day, days in groups.values():
                block = simulate_paired(capss, edges, codes, policies, day, d['base_year'],
                    d['pollutant'], references, pathway, None, None, d['spill'], d['max_km'],
                    d['decay_km'], d['background'], transport=transport, prepared=prepared)
                blocks.append(block.assign(evaluated_days=days))
            daily = pd.concat(blocks, ignore_index=True)
        else:
            daily, _ = simulate_period(capss, edges, codes, policies, start, end, d['base_year'],
                d['pollutant'], references, pathway, weather,
                None, d['spill'], d['max_km'], d['decay_km'], d['background'], prepared=prepared)
            daily['evaluated_days'] = 1
        columns = ['reference_emission_tpy', 'scenario_emission_tpy', 'delta_emission_tpy', 'neighbor_emission_exposure_tpy']
        totals = daily.groupby('sgg_code').evaluated_days.sum()
        weighted = daily[columns].mul(daily.evaluated_days, axis=0)
        summary = weighted.groupby(daily.sgg_code).sum(min_count=1).div(totals, axis=0)
        # Never hide missing daily baselines inside a partial period average.
        counts = daily.groupby('sgg_code')[columns].count()
        summary = summary.where(counts.eq(daily.groupby('sgg_code').size(), axis=0))
        summary['weather_fallback_fraction'] = (daily.weather_fallback * daily.evaluated_days).groupby(daily.sgg_code).sum() / totals
        summary['targeted'] = daily.groupby('sgg_code').targeted.max()
        summary['region'] = summary.index
        summary['plan'] = plan
        summary['delta_pm25'] = np.nan
        summary['concentration_status'] = '이 지역·정책·기간의 농도 반응 모델 미지원'
        summary['result_status'] = 'assumption_only'
        summary['policy_effect_validated'] = False
        records.extend(json.loads(summary.to_json(orient='records', double_precision=15)))
    return records


def research_comparisons(draft, curve):
    reference = draft['reductions']['reference'] if draft['reference_mode'] == 'planned' else 0.
    records = []
    for plan in ('A', 'B') if draft['b_enabled'] else ('A',):
        compared = curve.compare(reference / 100, draft['reductions'][plan] / 100)
        for row in compared['results']:
            records.append(dict(plan=plan, region=row['receptor_id'], delta_pm25=row['delta_ug_m3'],
                                guard=row['decision_difference_guard_ug_m3'],
                                interpolation_error=row['max_heldout_interpolation_error_ug_m3'],
                                delta_emission_tpy=None, emission_status='물질별 배출량 환산 미지원',
                                result_status='research_interpolation_checked',
                                policy_effect_validated=False))
    return records
