"""Calendar evidence and explicitly conditional speed-bin transfer to vehicle EFs."""
from copy import deepcopy
from datetime import date, timedelta
import hashlib
import json
import math
import re

LIMITATIONS = [
    '선택한 단일 링크·방향의 공개 시간대 집계 속도입니다. 시군구 전체·개별 차량군의 실측 속도 분포가 아닙니다.',
    '24개 공개 속도의 산술평균을 직접 계산합니다. 공식 일평균·주행거리 가중평균과 구분하며 결측·0은 채우지 않습니다.',
    '2024년01시~24시와2025년~01시~24시의 원문 열을 보존했습니다. 교통량 시간 열과의 일치·검지기-링크 결합은 미검증입니다.',
    '같은 링크 ID라도 시종점·방향·거리·차선·원문 권역이 바뀌면 같은 비교 대상으로 합치지 않습니다.',
    '택시 GPS·검지기 기반이라는 서울시 연간 방법 설명은 확보했지만 월별 링크의 표본수·보간·차종별 대표성은 미확보입니다.',
    '요일·휴일·기상·동시정책을 보정하지 않은 기술적 비교입니다. 인과효과·규제 준수율·VKT·건강편익·비용을 산출하지 않습니다.',
]
FLAGS = ('hourly_alignment_verified', 'point_detector_link_join_verified',
         'fleet_vkt_distribution_observed', 'distance_unit_verified')


def _day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError('속도 자료의 달력 날짜를 확인하세요.')
    return date.fromisoformat(value)


def _number(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError('속도·VKT 비중의 유한한 숫자와 적용 범위를 확인하세요.')
    return value


def _validated(material, region, link_id):
    if (material.get('version') != 1 or material.get('region') != region or
            material.get('link_id') != link_id or not re.fullmatch(r'\d{10}', link_id) or
            not re.fullmatch(r'11\d{3}', region)):
        raise ValueError('속도 링크와 질문 지역이 다릅니다.')
    source = material['source_version']
    if (source.get('evidence_stage') != 'published_link_hourly_aggregates_not_fleet_speeds' or
            any(source.get(k) is not False for k in FLAGS)):
        raise ValueError('속도 원문의 관측 경계·미검증 결합 표시를 확인하세요.')
    sources = {s['id']: s for s in source['verified_sources'] if s.get('observation_month')}
    if not sources: raise ValueError('속도 원문의 관측 월이 없습니다.')
    for month, labels in source['hour_labels'].items():
        if labels not in ([f'{h:02}시' for h in range(1, 25)], [f'~{h:02}시' for h in range(1, 25)]):
            raise ValueError('속도 원문의 시간 열이 다릅니다.')
        _day(month+'-01')
    rows = {}; identities = ('link_id', 'road', 'start_node_name', 'end_node_name', 'direction',
                            'distance_raw', 'lanes_raw', 'road_function', 'area_class', 'district_raw')
    for original in material['rows']:
        row = deepcopy(original); day = _day(row['date']); s = sources.get(row['source_id'])
        if (row['region'] != region or row['link_id'] != link_id or row['date'] in rows or
                row['calendar_weekday'] != day.weekday() or not s or
                s['observation_month'] != row['date'][:7] or s['path'] != row['source_file'] or
                s['sha256'] != row['source_sha256'] or not re.fullmatch('[a-f0-9]{64}', row['source_sha256']) or
                row['date'][:7] not in source['hour_labels'] or type(row['source_row']) is not int or row['source_row'] < 2):
            raise ValueError('속도 원문 행의 날짜·고유키·지역·출처가 다릅니다.')
        identity = [row[k] for k in identities]
        # Original Excel integers retain their representation in the reviewed identity hash.
        if hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest() != row['link_key']:
            raise ValueError('속도 링크의 시종점·방향·거리·권역 식별이 다릅니다.')
        values = row['hourly_speeds']
        if not isinstance(values, list) or len(values) != 24:
            raise ValueError('속도 원문의24개 시간 열이 필요합니다.')
        for value in values:
            if value is not None: _number(value, 0, 1000)
        positive = [v for v in values if v is not None and v > 0]
        mean = sum(positive)/24 if len(positive) == 24 else None
        if (row['valid_hours'] != len(positive) or row['ef_supported_hours'] != sum(5 <= v <= 120 for v in positive) or
                row['zero_hours'] != sum(v == 0 for v in values) or row['negative_hours'] != 0 or
                (mean is None) != (row['complete_arithmetic_mean_kmh'] is None) or
                mean is not None and not math.isclose(mean, row['complete_arithmetic_mean_kmh'], abs_tol=1e-10)):
            raise ValueError('속도 원문의 결측·0·지원 시간수·산술평균이 다릅니다.')
        rows[row['date']] = row
    return rows


def compare(material, windows, region, link_id, event_date=None):
    rows = _validated(material, region, link_id); selected = {}; daily = []; summaries = []
    for w in windows:
        first, last = _day(w['start']), _day(w['end'])
        if (last-first).days+1 != w['expected_days'] or not 1 <= w['expected_days'] <= 366:
            raise ValueError('속도 비교 창의 달력 일수를 확인하세요.')
        for n in range(w['expected_days']):
            key = (first+timedelta(days=n)).isoformat()
            if key in rows: selected[key] = rows[key]
    anchor = None
    for w in windows:
        keys = {r['link_key'] for r in selected.values() if w['start'] <= r['date'] <= w['end']}
        if keys:
            if len(keys) == 1: anchor = next(iter(keys))
            break
    for w in windows:
        part = []
        for n in range(w['expected_days']):
            day = (_day(w['start'])+timedelta(days=n)).isoformat(); row = selected.get(day)
            identity_matches = row is not None and anchor is not None and row['link_key'] == anchor
            mean = row['complete_arithmetic_mean_kmh'] if identity_matches else None
            record = dict(window=w['id'], date=day, relative_day=n+1, calendar_weekday=_day(day).weekday(),
                reported_day_label=None if row is None else row['reported_day_label'],
                source_present=row is not None, identity_matches=identity_matches,
                valid_hours=0 if row is None else row['valid_hours'],
                ef_supported_hours=0 if row is None else row['ef_supported_hours'],
                arithmetic_mean_kmh=mean)
            daily.append(record); part.append(record)
        valid = [r['arithmetic_mean_kmh'] for r in part if r['arithmetic_mean_kmh'] is not None]
        summaries.append(dict(window=w['id'], start=w['start'], end=w['end'], expected_days=w['expected_days'],
            source_days=sum(r['source_present'] for r in part), identity_mismatch_days=sum(r['source_present'] and not r['identity_matches'] for r in part),
            valid_days=len(valid), partial_mean_kmh=math.fsum(valid)/len(valid) if valid else None,
            full_mean_kmh=math.fsum(valid)/len(valid) if len(valid) == w['expected_days'] else None))
    target=summaries[0]['full_mean_kmh']
    for w in summaries:
        w['requested_minus_prior_full_mean_kmh']=None if w['window']=='requested' or target is None or w['full_mean_kmh'] is None else target-w['full_mean_kmh']
    result = dict(version=1, region=region, link_id=link_id, anchor_link_key=anchor, windows=summaries, daily=daily,
        source_rows=[selected[d] for d in sorted(selected)], source_version=deepcopy(material['source_version']),
        automatic_numeric_policy_input=False, causal_policy_effect=None, limitations=LIMITATIONS.copy())
    if event_date is not None:
        event = _day(event_date); requested = {r['date']: r for r in daily if r['window'] == 'requested'}
        def full(offset, count):
            values = [requested.get((event+timedelta(days=offset+i)).isoformat(), {}).get('arithmetic_mean_kmh') for i in range(count)]
            return None if any(v is None for v in values) else math.fsum(values)/count
        before, current, after, prior = full(-3, 3), full(0, 1), full(1, 3), full(-7, 1)
        result['case_comparison'] = dict(event_date=event_date, before_3day_mean_kmh=before, event_mean_kmh=current,
            after_3day_mean_kmh=after, prior_week_mean_kmh=prior,
            after_minus_before=None if before is None or after is None else after-before,
            event_minus_prior_week=None if current is None or prior is None else current-prior)
    return result


def speed_reference(material, *, region, link_id, source_start, source_days, evaluation_start, evaluation_days,
                    weight_basis, weights=None, weights_confirmed=False, transfer_confirmed=False,
                    transfer_note='', policy_speed_delta=None):
    """Observed aggregate speeds plus explicitly supplied or assumed VKT weights."""
    rows = _validated(material, region, link_id)
    if type(source_days) is not int or not 1 <= source_days <= 4:
        raise ValueError('원문 속도는1~4일, 최대96개 시간 열을 선택하세요.')
    if type(evaluation_days) is not int or not 1 <= evaluation_days <= 1830:
        raise ValueError('평가 일수를 확인하세요.')
    first = _day(source_start); evaluation = _day(evaluation_start)
    if (evaluation+timedelta(days=evaluation_days-1)).year!=evaluation.year:
        raise ValueError('속도 전용 평가는 열화 연도를 구분해 연도별로 나누세요.')
    chosen = [rows.get((first+timedelta(days=i)).isoformat()) for i in range(source_days)]
    if any(r is None for r in chosen) or len({r['link_key'] for r in chosen}) != 1:
        raise ValueError('선택한 모든 날짜에 동일한 링크·방향·구간의 속도 원문이 필요합니다.')
    transfer = first != evaluation or source_days != evaluation_days
    if not isinstance(transfer_note, str) or not transfer_note.strip() or len(transfer_note) > 3000:
        raise ValueError('집계 속도를 해당 차량군에 전용하는 근거·가정을 입력하세요.')
    if transfer and transfer_confirmed is not True:
        raise ValueError('원문 기간과 평가 기간·일수가 다릅니다. 기간 전용 가정을 명시적으로 확인하세요.')
    count = 24*source_days
    if weight_basis == 'uniform_assumption':
        if weights_confirmed is not True or weights is not None:
            raise ValueError('동일 VKT 가중치 가정을 명시적으로 확인하세요.')
        shares = [1/count]*count
    elif weight_basis == 'user_supplied':
        if not isinstance(weights, list) or len(weights) != count:
            raise ValueError('선택한 날짜×24개 원문 시간 열 순서로 VKT 비중을 입력하세요.')
        shares = [_number(w, 0, 1) for w in weights]
        if not math.isclose(math.fsum(shares), 1, abs_tol=1e-9):
            raise ValueError('VKT 비중 합계는1이어야 합니다. 결측을 버리고 재정규화하지 않습니다.')
    else: raise ValueError('시간 열별 VKT 가중치의 입력 방식이 필요합니다.')
    if policy_speed_delta is not None: _number(policy_speed_delta, -115, 115)
    slots = []; reference = []; policy = []
    for i, row in enumerate(chosen):
        labels = material['source_version']['hour_labels'][row['date'][:7]]
        for hour, speed in enumerate(row['hourly_speeds']):
            share = shares[i*24+hour]; policy_speed = None
            if share > 0:
                if speed is None or not 5 <= speed <= 120:
                    raise ValueError(f"{row['date']} {labels[hour]}: 양의 VKT 비중에 필요한5~120km/h 속도가 미확보·미지원입니다. 임의 보정하지 않습니다.")
                reference.append(dict(speed_kmh=speed, vkt_share=share))
                if policy_speed_delta is not None:
                    policy_speed = _number(speed+policy_speed_delta, 5, 120)
                    policy.append(dict(speed_kmh=policy_speed, vkt_share=share))
            slots.append(dict(date=row['date'], source_hour=labels[hour], speed_kmh=speed, vkt_share=share, policy_speed_kmh=policy_speed))
    provenance = dict(version=1, status='conditional_transfer_of_published_link_aggregates',
        material=dict(version=1, region=region, link_id=link_id, rows=deepcopy(chosen), source_version=deepcopy(material['source_version'])),
        inputs=dict(region=region, link_id=link_id, source_start=source_start, source_days=source_days,
            evaluation_start=evaluation_start, evaluation_days=evaluation_days, weight_basis=weight_basis,
            weights=deepcopy(weights), weights_confirmed=weights_confirmed, transfer_confirmed=transfer_confirmed,
            transfer_note=transfer_note, policy_speed_delta=policy_speed_delta),
        slots=slots, period_transfer_assumed=transfer, fleet_vkt_distribution_observed=False,
        point_link_time_join_verified=False, total_vkt_from_speed=False)
    note = 'TOPIS 링크 집계 속도의 조건부 전용. VKT 비중: '+('시간 열마다 동일하다는 사용자 가정' if weight_basis == 'uniform_assumption' else '사용자 별도 입력·실측 여부는 근거에서 확인')
    return dict(reference_speed_bins=reference, policy_speed_bins=policy if policy_speed_delta is not None else None,
        provenance=provenance, assumption_note=note+' · '+transfer_note)


def validate_cohort_profile(cohort):
    p = cohort.get('speed_profile_provenance')
    if p is None: return
    expected = speed_reference(p['material'], **p['inputs'])
    if (p != expected['provenance'] or cohort['reference_speed_bins'] != expected['reference_speed_bins'] or
            expected['policy_speed_bins'] is not None and cohort['policy_speed_bins'] != expected['policy_speed_bins']):
        raise ValueError('원문 속도·VKT 비중·전용 가정과 차량군 속도 구간이 다릅니다.')


def aggregation_sensitivity(result, factors):
    """Same VKT/device/age: EF of weighted mean vs weighted EFs, never policy validation."""
    from .vehicle_cohorts import evaluate_cohorts
    rows = []
    for original in result['cohorts']:
        if not original.get('speed_profile_provenance'): continue
        cohort = deepcopy(original); cohort.pop('speed_profile_provenance')
        for key in ('reference_speed_bins', 'policy_speed_bins'):
            mean = math.fsum(b['speed_kmh']*b['vkt_share'] for b in cohort[key])
            cohort[key] = [dict(speed_kmh=mean, vkt_share=1.)]
        collapsed = evaluate_cohorts([cohort], factors, inventory_year=result['inventory_year'], assumptions_confirmed=True)
        for full in [r for r in result['rows'] if r['id'] == original['id']]:
            one = next(r for r in collapsed['rows'] if r['pollutant'] == full['pollutant'])
            rows.append(dict(id=full['id'], pollutant=full['pollutant'],
                reference_bins_kg=full['reference_kg'], reference_mean_speed_kg=one['reference_kg'],
                reference_aggregation_difference_kg=full['reference_kg']-one['reference_kg'],
                policy_bins_kg=full['policy_kg'], policy_mean_speed_kg=one['policy_kg'],mean_speed_factor_ids=one['factor_ids']))
    return rows
