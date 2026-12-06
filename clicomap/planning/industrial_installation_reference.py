"""Apply a published historical benchmark without treating it as a site-specific effect."""
from math import isfinite


def benchmark(case, facility, installation_krw, hours_per_year, requested_years):
    """Scale the published lifetime benchmark using a constant reduction per operating hour."""
    if facility not in case['facilities']:
        raise ValueError('원문에서 확인한 시설 유형을 선택해 주세요.')
    for value, maximum in ((installation_krw, 10**15), (hours_per_year, 8760), (requested_years, 100)):
        if type(value) not in (int, float) or not 0 < value <= maximum or not isfinite(value):
            raise ValueError('총 설치비, 연간 가동시간, 평가기간의 범위를 확인해 주세요.')
    reference_hours = case['assumed_days_per_year'] * case['assumed_hours_per_day']
    lifetime = facility['lifetime_years']
    years_used = min(lifetime, requested_years)
    scale = (installation_krw / 1_000_000_000) * (hours_per_year / reference_hours) * (years_used / lifetime)
    return {
        'years_used': years_used,
        'reference_hours': reference_hours,
        'tonnes': {pollutant: rate * scale for pollutant, rate in facility['tonnes_per_billion'].items()},
    }
