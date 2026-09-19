"""Cached period comparison over the policy engine; no widget or session state."""
import json
import numpy as np
import pandas as pd
import streamlit as st
from clicomap.pipeline.spatial import weight_matrix
from clicomap.scenarios.assessment import ReferencePathway, simulate_paired, simulate_period
from clicomap.scenarios.regional import PolicyScenario
from .plan_document import active_reference, evaluation_window
from clicomap.scenarios.project_assessment import simulate_project, summarize_project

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


@st.cache_data(show_spinner=False, max_entries=4)
def calculate_project(draft_json, versions_json, _capss, _edges, _weather, codes, _progress=None):
    d = json.loads(draft_json)
    start, end = evaluation_window(d)
    reference = [PolicyScenario(**s) for s in active_reference(d)]
    records, series = [], []
    for plan in ('A', 'B') if d['b_enabled'] else ('A',):
        chunks = simulate_project(_capss, _edges, codes, [PolicyScenario(**s) for s in d['plans'][plan]],
            start, end, d['base_year'], d['pollutant'], reference, ReferencePathway(d['activity'], d['factor']),
            _weather, d['max_km'], d['decay_km'], d['spill'], d['background'], progress=_progress)
        totals, detail = summarize_project(chunks, resolution='annual' if d['project_kind'] == 'long_term' else 'daily',
                                          region=d['region'])
        totals = totals.rename(columns={'sgg_code': 'region'}).assign(plan=plan, delta_pm25=np.nan,
            concentration_status='이 지역·정책·기간의 농도 반응 모델 미지원', result_status='assumption_only',
            policy_effect_validated=False)
        detail = detail.rename(columns={'sgg_code': 'region'}).assign(plan=plan)
        records.extend(json.loads(totals.to_json(orient='records', double_precision=15)))
        series.extend(json.loads(detail.to_json(orient='records', double_precision=15)))
    return records, series


@st.cache_data(max_entries=2, show_spinner=False)
def period_results(*args):
    return simulate_period(*args)


@st.cache_data(show_spinner=False, max_entries=8)
def calculate_emissions(draft_json, versions_json, _capss, _edges, _weather, codes):
    d = json.loads(draft_json)
    start, end = evaluation_window(d)
    references = [PolicyScenario(**s) for s in active_reference(d)]
    pathway = ReferencePathway(d['activity'], d['factor'])
    has_weather = _weather is not None and pd.to_datetime(_weather.date).between(start, end).any()
    # All dates and both plans share the same distance-only transport when wind is absent.
    transport = None if has_weather else weight_matrix(_edges, codes, None, d['max_km'], d['decay_km'])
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
                block = simulate_paired(_capss, _edges, codes, policies, day, d['base_year'],
                    d['pollutant'], references, pathway, None, None, d['spill'], d['max_km'],
                    d['decay_km'], d['background'], transport=transport)
                blocks.append(block.assign(evaluated_days=days))
            daily = pd.concat(blocks, ignore_index=True)
        else:
            daily, _ = period_results(_capss, _edges, codes, policies, start, end, d['base_year'],
                d['pollutant'], references, pathway, _weather,
                None, d['spill'], d['max_km'], d['decay_km'], d['background'])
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
