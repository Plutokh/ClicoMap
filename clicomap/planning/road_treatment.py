"""Compare road treatment work and coverage without assigning a measured effect."""
from collections import Counter
from math import fsum, isfinite

from .road_treatment_cost import applied_material, material_inputs


MAX_DAY = 365
MAX_APPLICATIONS = 60
SPECIES = ('PM10', 'PM2.5')


def _number(value, label, minimum, maximum):
    if type(value) not in (int, float) or not isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f'{label}은 {minimum:,}~{maximum:,} 범위의 수치로 알려주세요.')
    return value


def _whole(value, label, maximum):
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f'{label}은 1~{maximum}의 정수로 알려주세요.')
    return value


def _mass(bounds, rates):
    return {species: [value * rate for value in bounds] for species, rate in rates.items()} if bounds is not None else {}


def _schedule(option):
    count = _whole(option['visits'], '살포 횟수', MAX_APPLICATIONS)
    dates = option.get('days')
    if rule := option.get('schedule_rule'):
        if dates is not None or set(rule) != {'start_day', 'interval_days'}:
            raise ValueError('직접 지정한 날짜와 반복 살포 간격 중 한 방식을 선택해 주세요.')
        first = _whole(rule['start_day'], '첫 살포 일차', MAX_DAY)
        interval = _whole(rule['interval_days'], '반복 살포 간격(일)', MAX_DAY)
        dates = [first + interval * index for index in range(count)]
    if dates is not None:
        if not isinstance(dates, list) or len(dates) != count:
            raise ValueError('살포 횟수만큼 시행일을 알려주세요. 같은 날 두 번이면 날짜를 두 번 적어주세요.')
        for day in dates:
            _whole(day, '시행 일차', MAX_DAY)
    return dates


def _compare_option(option, dates, last_day, total_km, duration, per_km, per_visit, rates, material):
    length = _number(option['km'], '회당 처리 거리(km)', 0.001, total_km)
    count = option['visits']
    relation = option.get('segment_relation')
    area = option.get('area_m2_per_visit')
    if area is not None:
        _number(area, '회당 실제 살포 면적(m²)', 0.001, length * 1000 * 1000)
    if relation not in (None, 'same', 'disjoint'):
        raise ValueError('같은 구간 반복 또는 겹치지 않는 구간인지 확인해 주세요.')
    if relation == 'disjoint' and length * count > total_km + 1e-9:
        raise ValueError('겹치지 않는 구간의 길이 합이 대상 도로 전체 길이보다 큽니다.')
    rows = []
    coverage = None
    if duration is not None and dates is None:
        upper = length * duration * count
        if relation == 'same':
            upper = length * (duration + min(MAX_DAY-1, (count-1)*duration))
        coverage = [upper if relation == 'disjoint' else length * duration, upper]
    if dates is not None:
        arrivals = Counter(dates)
        # Expiration is the first day outside the assumed treatment window.
        expires = Counter(day + duration for day in dates) if duration else Counter()
        active = 0
        for day in range(1, (last_day or max(dates)) + (duration or 1)):
            visits = arrivals[day]
            active += visits - expires[day]
            bounds = None
            if duration is not None:
                upper = length * bool(active) if relation == 'same' else min(length * active, total_km)
                lower = upper if relation == 'disjoint' else length * bool(active)
                bounds = [lower, upper]
            rows.append(dict(day=day, visits=visits, applied_km=visits * length, coverage_km=bounds,
                             mass_kg=_mass(bounds, rates), distance_cost_krw=None if per_km is None else visits * length * per_km,
                             dispatch_cost_krw=None if per_visit is None else visits * per_visit,
                             **applied_material(visits * length, visits, material, area)))
        if duration is not None:
            coverage = [fsum(row['coverage_km'][i] for row in rows) for i in (0, 1)]
    applied_km = length * count
    return dict(applied_km=applied_km, visits=count, coverage_km_days=coverage, mass_kg=_mass(coverage, rates),
                distance_cost_krw=None if per_km is None else applied_km * per_km,
                dispatch_cost_krw=None if per_visit is None else count * per_visit, daily=rows,
                **applied_material(applied_km, count, material, area))


def compare(fields):
    total = _number(fields['total_km'], '대상 도로 길이(km)', 0.001, 10_000)
    duration = fields.get('duration')
    if fields.get('observed_only') and (duration is not None or any(
            species+suffix in fields for species in SPECIES for suffix in ('_baseline', '_reduction'))):
        raise ValueError('실측만 요청한 경우 유효 기간·배출 가정은 적용할 수 없습니다.')
    if duration is not None:
        _whole(duration, '살포 1회 유효 일수', MAX_DAY)
    distance_rate = fields.get('per_km_krw')
    dispatch_rate = fields.get('per_visit_krw')
    for value, label in ((distance_rate, 'km당 살포비(원)'), (dispatch_rate, '회당 별도 출동비(원)')):
        if value is not None:
            _number(value, label, 0, 1e12)
    rates = {}
    for species in SPECIES:
        baseline = fields.get(species+'_baseline')
        removal = fields.get(species+'_reduction')
        if baseline is not None:
            _number(baseline, species+' 기준 배출량(kg/km/일)', 0, 1e9)
        if removal is not None:
            _number(removal, species+' 배출 저감률(%)', 0, 100)
        if baseline is not None and removal is not None:
            rates[species] = baseline * (removal / 100)
    schedules = {name: _schedule(fields[name]) for name in ('A', 'B')}
    last = max(max(schedules['A']), max(schedules['B'])) if all(schedules.values()) else None
    material = material_inputs(fields)
    return {name: _compare_option(fields[name], dates, last, total, duration, distance_rate, dispatch_rate, rates, material)
            for name, dates in schedules.items()}
