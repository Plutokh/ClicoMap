"""Descriptive route-label history; no inferred VKT, fuel allocation, cost or causality."""
from copy import deepcopy
from datetime import date, timedelta
import math

LIMITATIONS = [
    '서울 버스 노선명별 전체 운행 범위의 행정 정산 자료입니다. 선택 시군구 안의 운행량·도로 교통량·대당 주행거리와 다릅니다.',
    '운행건수는 단말기 조작과 시 심사로 확정한 수치이며 소수도 원문대로 보존합니다. 승객수·차량수·정수 운행횟수로 바꾸지 않습니다.',
    '거리 원문 헤더는 m이나 단위와 수치 규모의 정합성이 미검증입니다. 임의로 km로 고치거나 배출·비용 계산에 자동 입력하지 않습니다.',
    '같은 노선명을 비교합니다. 노선ID·경로·인가거리·운수회사·연료·차량·연식의 날짜별 일치는 미확인입니다.',
    '회사별2024-10-04 연료 차량대수는 보유량입니다. 노선별·일별 연료 주행량에 비례 배분하지 않습니다. 공란은0이 아닙니다.',
    '2024 표준정산 단가와2023 지침 원본을 확보했으나 실제 지급·연료 사용·전력 청구·전체 운영비 원장은 미확보입니다.',
    '기간 차이는 요일·휴일·노선개편·수요·동시정책을 보정하지 않은 기술통계입니다. 실제 정책 집행·감축·건강·투자수익을 검증하지 않습니다.',
]


def _number(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value >= 0


def compare(material, windows, region, route, event_date=None):
    if (material.get('version') != 1 or material.get('route') != route or not isinstance(route, str) or
            not route.strip() or not isinstance(region, str) or not region.startswith('11') or
            material.get('distance_unit_status') != 'unverified_published_header_m'):
        raise ValueError('선택 서울 노선명·관측 범위·거리 단위 검토를 확인하세요.')
    rows = deepcopy(material['rows'])
    seen = set()
    for row in rows:
        day = date.fromisoformat(row['date'])
        if (day.isoformat() != row['date'] or row['route'] != route or row['date'] in seen or
                not _number(row['trips']) or not _number(row['distance_as_published']) or
                type(row['source_row']) is not int or row['source_row'] < 2):
            raise ValueError('버스 원문 날짜·노선·정산 수치·행번호를 확인하세요.')
        seen.add(row['date'])
    rows.sort(key=lambda r:r['date'])
    by_date = {row['date']:row for row in rows}
    used = set()

    def period(start, end, key):
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        if last < first or (last-first).days > 366:
            raise ValueError('버스 비교 기간을 확인하세요.')
        days = [(first+timedelta(days=i)).isoformat() for i in range((last-first).days+1)]
        used.update(days)
        selected = [by_date[d] for d in days if d in by_date]
        total = sum(r['trips'] for r in selected) if selected else None
        mean = total/len(selected) if selected else None
        return dict(id=key,start=start,end=end,expected_days=len(days),source_days=len(selected),
            missing_days=[d for d in days if d not in by_date],
            zero_trip_days=sum(r['trips']==0 for r in selected),
            fractional_trip_days=sum(r['trips']%1!=0 for r in selected),
            partial_trip_sum=total,partial_trip_mean=mean,
            full_trip_sum=total if len(selected)==len(days) else None,
            full_trip_mean=mean if len(selected)==len(days) else None)

    periods = [period(w['start'],w['end'],w['id']) for w in windows]
    if not periods:
        raise ValueError('버스 비교 창을 확인하세요.')
    current = periods[0]['full_trip_mean']
    for p in periods:
        baseline = p['full_trip_mean']
        p['requested_minus_prior_full_trip_mean'] = None if current is None or baseline is None else current-baseline
    case = None
    if event_date is not None:
        event = date.fromisoformat(event_date)
        case_periods = [period((event+timedelta(days=a)).isoformat(),(event+timedelta(days=b)).isoformat(),key)
                        for a,b,key in [(-3,-1,'before'),(0,0,'event'),(1,3,'after'),(-7,-7,'prior_week')]]
        before, day0, after, week = [p['full_trip_mean'] for p in case_periods]
        case = dict(event_date=event_date,periods=case_periods,
            after_minus_before_full_trip_mean=None if before is None or after is None else after-before,
            event_minus_prior_week_full_trip_mean=None if day0 is None or week is None else day0-week)
    source_rows = [r for r in rows if r['date'] in used]
    return dict(version=1,route=route,comparison_region=region,scope='whole_route_label_not_district_vkt',
        windows=periods,case_comparison=case,source_rows=source_rows,
        source_version=deepcopy(material['source_version']),
        supporting_evidence=deepcopy(material['supporting_evidence']),
        distance_header='운행거리(m)',distance_unit_status='unverified_published_header_m',
        actual_vkt_km=None,fuel_age_vkt_km=None,actual_operating_cost_krw=None,
        automatic_numeric_policy_input=False,causal_policy_effect=None,limitations=deepcopy(LIMITATIONS))


def checked_context(context, windows, region, route, event_date=None):
    material = dict(version=1,route=route,rows=context['source_rows'],
        distance_unit_status=context['distance_unit_status'],source_version=context['source_version'],
        supporting_evidence=context['supporting_evidence'])
    if compare(material, windows, region, route, event_date) != context:
        raise ValueError('버스 정산 비교의 원문·완결성·단위·해석 범위가 다릅니다.')
    return context
