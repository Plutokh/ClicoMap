"""Result contract for annual/daily project series kept separately from summaries."""
from datetime import date
import math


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
