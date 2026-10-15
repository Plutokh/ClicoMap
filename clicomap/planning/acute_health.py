"""Illustrative acute mortality valuation, separate from chronic annual impact."""
from copy import deepcopy
from datetime import date, timedelta
from calendar import isleap
import math

RISK_SOURCE = 'https://doi.org/10.4178/epih.e2022052'
BASELINE_SOURCE = 'https://mods.go.kr/board.es?act=view&bid=218&list_no=438787&mid=a10301060100'
VSL_SOURCE = 'https://doi.org/10.5620/eht.e2017020'
NOTE = ('국내 7개 도시 단기 연구의 전 연령 비사고 사망(A00–R99), 당일·전일 평균 노출 계수를 적용한 참고값입니다. '
        '배출→PM2.5 환산은 검증되지 않은 선형 대표 가정입니다. 계수 범위는 정책효과 신뢰구간이 아닙니다. '
        '사망 시점 지연을 포함할 수 있어 영구적인 생명 구제·수명 증가로 해석하지 않습니다. 장기 건강편익과 합산하지 않습니다.')


def default_profile(population=100000.0):
    return dict(version=1, population=float(population), annual_deaths_per_100k=644.3,
                rr_per_10=1.0033, rr_low=1.0016, rr_high=1.0050,
                pm25_per_1000_tpy=1.0, vsl_million_krw=700 * 114.18 / 94.861,
                price_year=2024,
                note='대표 가정: 배출 감축 1,000 t/년 상당마다 PM2.5 1 µg/m³ 감소. 실제 정책 반응 계수 아님.')


def validate_profile(profile):
    expected = set(default_profile())
    if not isinstance(profile, dict) or set(profile) != expected or type(profile['version']) is not int or profile['version'] != 1:
        raise ValueError('단기 건강편익 가정의 형식을 확인해 주세요.')
    bounds = dict(population=(0, 1e8), annual_deaths_per_100k=(0, 100000),
                  rr_per_10=(1, 2), rr_low=(1, 2), rr_high=(1, 2),
                  pm25_per_1000_tpy=(0, 100), vsl_million_krw=(0, 1e6))
    for key, (low, high) in bounds.items():
        value = profile[key]
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f'단기 건강편익 {key}: {low}~{high} 범위의 유한한 숫자가 필요합니다.')
    if not profile['rr_low'] <= profile['rr_per_10'] <= profile['rr_high']:
        raise ValueError('단기 위험 계수는 낮음 ≤ 기준 ≤ 높음 순서여야 합니다.')
    if type(profile['price_year']) is not int or not 2000 <= profile['price_year'] <= 2100:
        raise ValueError('단기 편익 가격 기준연도를 확인해 주세요.')
    if not isinstance(profile['note'], str) or not profile['note'].strip() or len(profile['note']) > 4000:
        raise ValueError('단기 편익의 대표 가정 또는 직접 입력 근거를 남겨 주세요.')
    return deepcopy(profile)


def evaluate(dates, pm25_reductions, profile):
    """Zero pre-window change; include one post-window day for lag 0–1.

    Reductions are 24-hour average µg/m³, positive = lower exposure. Baseline
    deaths describe the reference exposure, not deaths at zero pollution.
    """
    p = validate_profile(profile)
    days = [date.fromisoformat(d) for d in dates]
    if not 1 <= len(days) <= 30 or any(b - a != timedelta(days=1) for a, b in zip(days, days[1:])):
        raise ValueError('단기 건강편익은 연속된 1~30일의 일평균 농도 변화가 필요합니다.')
    if not isinstance(pm25_reductions, dict) or set(pm25_reductions) not in ({'A'}, {'A', 'B'}):
        raise ValueError('단기 건강편익의 A/B 대안을 확인해 주세요.')
    followup = days[-1] + timedelta(days=1)
    result = dict(version=1, profile=p, reference_period=[dates[0], dates[-1]],
                  followup_end=followup.isoformat(), lag='mean_same_and_previous_day',
                  uncertainty='epidemiological_coefficient_only', policy_effect_validated=False,
                  outcome='all_age_non_accidental_mortality_expected',
                  baseline_note=(f'적용 기준 사망률 {p["annual_deaths_per_100k"]:g}/10만명/년. '
                      '기본 참고값은 2024 전국 외인 제외 조사망률 근사값 702.6−58.3=644.3입니다. '
                      'A00–R99와의 코드 차이·지역·계절 차이는 자동 보정하지 않습니다.'),
                  note=NOTE, sources=[RISK_SOURCE, BASELINE_SOURCE, VSL_SOURCE], plans=[])
    for plan, changes in pm25_reductions.items():
        if not isinstance(changes, list) or len(changes) != len(days):
            raise ValueError('단기 농도 변화의 날짜별 수가 맞지 않습니다.')
        if any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 500 for v in changes if v is not None):
            raise ValueError('단기 일평균 농도 변화는 ±500 µg/m³ 이내의 유한한 값이어야 합니다.')
        if any(v is None for v in changes):
            result['plans'].append(dict(plan=plan, status='missing', reason='선택 지역의 일별 배출 감축 자료가 부족합니다.'))
            continue
        daily = []
        totals = dict(low=0., central=0., high=0.)
        for index, day in enumerate([*days, followup]):
            current = changes[index] if index < len(changes) else 0.
            previous = changes[index - 1] if index else 0.
            exposure = (current + previous) / 2
            baseline = p['population'] / 100000 * p['annual_deaths_per_100k'] / (366 if isleap(day.year) else 365)
            cases = {case: baseline * -math.expm1(-math.log(p[key]) / 10 * exposure)
                     for case, key in [('low', 'rr_low'), ('central', 'rr_per_10'), ('high', 'rr_high')]}
            for case, value in cases.items():
                totals[case] += value
            daily.append(dict(date=day.isoformat(), followup=index == len(changes),
                              pm25_reduction=current, lagged_reduction=exposure,
                              reference_expected_deaths=baseline, avoided_cases=cases))
        result['plans'].append(dict(plan=plan, status='complete', daily=daily,
            mean_pm25_reduction=sum(changes) / len(changes), avoided_cases=totals,
            benefit_million_krw={case: value * p['vsl_million_krw'] for case, value in totals.items()}))
    return result


def from_calculation(calculation):
    d = calculation['input']
    profile = d['acute_health']
    rows = [r for r in calculation['series'] if r['region'] == d['region']]
    start, end = map(date.fromisoformat, (d['start'], d['end']))
    dates = [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]
    changes = {}
    for plan in ('A', 'B') if d['b_enabled'] else ('A',):
        mapped = {r['period']: r.get('delta_emission_tonnes') for r in rows if r['plan'] == plan}
        changes[plan] = [None if mapped.get(day) is None else
                        -mapped[day] * (366 if isleap(date.fromisoformat(day).year) else 365)
                        / 1000 * profile['pm25_per_1000_tpy'] for day in dates]
    return evaluate(dates, changes, profile)


def validate_saved(calculation):
    from .documents import fingerprint
    expected = 'acute_health' in calculation['input']
    present = 'acute_health_result' in calculation or 'acute_health_hash' in calculation
    if expected != present:
        raise ValueError('단기 건강편익 입력과 저장 결과가 일치하지 않습니다.')
    if expected:
        result = from_calculation(calculation)
        if calculation.get('acute_health_result') != result or calculation.get('acute_health_hash') != fingerprint(result):
            raise ValueError('저장된 단기 건강편익이 입력·일별 배출·가정과 일치하지 않습니다.')
