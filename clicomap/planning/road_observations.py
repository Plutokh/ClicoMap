"""Explicit, conditional bridge from a road observation window into cohort inputs."""
from copy import deepcopy
import math


def categories(row, vehicle_type):
    """Broad source taxonomy compatibility; no loading or fuel/age disaggregation."""
    labels = {'total':'원문 전체 통과량', 'passenger':'승용차', 'taxi':'택시', 'bus_large':'대형버스'}
    if row.get('class_scheme')=='daegu_combined_taxi':
        labels['passenger']='승용차·택시 합산'
    allowed = ('total','passenger','taxi') if vehicle_type.startswith('passenger_small') else ('total','bus_large')
    return {key:labels[key] for key in allowed if row.get(key) is not None}


def _number(value, label, lo, hi):
    if type(value) not in (int,float) or not math.isfinite(value) or not lo<=value<=hi:
        raise ValueError(label+'를 적용 범위의 유한한 숫자로 입력하세요.')
    return value


def road_reference(volume, speed, *, region, vehicle_type, category, distance_km,
                   fleet_fraction, repetitions, transfer_note, confirmed, distance_reference=None):
    if confirmed is not True:
        raise ValueError('관측 통과량과 차량군 VKT·속도 전용 가정의 차이를 확인하세요.')
    if not isinstance(volume,dict) or not isinstance(speed,dict):
        raise ValueError('교통량과 속도 원문 레코드를 각각 선택하세요.')
    if volume.get('region_code')!=str(region)[:2] or speed.get('region_code')!=str(region)[:2]:
        raise ValueError('선택 지역과 도로 관측 지역이 다릅니다.')
    if volume.get('observation_status')=='outside_or_unverified_survey_hours':
        raise ValueError('조사시간 밖이거나 관측시간 미확인 값입니다. 원문 0을 실제 무통행으로 사용할 수 없습니다.')
    if category not in categories(volume,vehicle_type):
        raise ValueError('선택한 관측 차종은 계산 차량군과 호환되지 않습니다.')
    count=_number(volume[category],'관측 통과대수',0,1e12)
    velocity=_number(speed.get('speed_kmh'),'관측 속도',5,120)
    if speed.get('quality_note'):
        raise ValueError('원문 속도 수치가 불명확해 계산에 적용할 수 없습니다.')
    if speed.get('speed_vehicle_scope')=='passenger' and not vehicle_type.startswith('passenger_small'):
        raise ValueError('승용차 관측 속도를 버스 속도로 자동 적용할 수 없습니다.')
    if speed.get('speed_vehicle_scope')=='bus' and vehicle_type.startswith('passenger_small'):
        raise ValueError('버스 관측 속도를 승용차 속도로 자동 적용할 수 없습니다.')
    distance=_number(distance_km,'대표 구간거리 (km)',.001,1000)
    if distance_reference is not None:
        d=distance_reference
        if (not isinstance(d,dict) or d.get('status')!='spatial_candidate'
                or d.get('region_code')!=volume['region_code'] or not d.get('volume_prefix')
                or not volume['id'].startswith(d['volume_prefix'])
                or not d.get('direction_candidate') or not d.get('source_sha256')
                or d.get('spatial_transfer_confirmed') is not True):
            raise ValueError('공식 링크 공간 후보의 지점·방향·전용 가정을 확인하세요.')
        length=_number(d.get('length_km'),'공식 링크 길이',.001,1000)
        if not math.isclose(distance,length,rel_tol=0,abs_tol=1e-9):
            raise ValueError('선택한 공식 링크 길이와 적용 거리가 다릅니다.')
    fraction=_number(fleet_fraction,'선택 연료·연식·규모 차량군 배분비',0,1)
    if type(repetitions) is not int or not 1<=repetitions<=1830:
        raise ValueError('관측 시간구간 반복횟수는 1~1830 정수여야 합니다.')
    if not isinstance(transfer_note,str) or not transfer_note.strip() or len(transfer_note)>3000:
        raise ValueError('지점·방향·시간·차량군 및 다른 시기로의 전용 근거 또는 가정을 적어 주세요.')
    for row in (volume,speed):
        if not row.get('id') or not row.get('source_sha256') or not row.get('source_file'):
            raise ValueError('관측 원문 식별자·파일·해시가 필요합니다.')
    total=count*distance*fraction*repetitions
    note=('도로 관측 기반 조건부 환산: 통과대수×대표 구간거리×차량군 배분비×관측 시간구간 반복횟수. '
          '구간거리·연료/제작연월/규모 배분·반복·집계속도의 차량군 대표성은 확인한 가정입니다. '
          '지점과 가로축의 공간·시간·차량군 결합은 검증되지 않았으며 시군구 전체 실측 VKT가 아닙니다.')
    result=dict(reference_total_vkt_km=total,reference_speed_bins=[dict(speed_kmh=velocity,vkt_share=1.)],
                activity_basis=note, assumption_note=transfer_note.strip(),
                provenance=dict(status='conditional_road_transfer', fleet_vkt_observed=False,
                    fuel_model_month_join_verified=False,point_link_time_join_verified=False,
                    speed_usage='관측 도로 집계속도를 차량군의 단일 속도 구간으로 전용한 대용값',
                    volume_observation=deepcopy(volume),speed_observation=deepcopy(speed),category=category,
                    distance_km=distance,fleet_fraction=fraction,repetitions=repetitions,
                    reference_total_vkt_km=total,transfer_note=transfer_note.strip(),
                    scope='선택한 관측 지점·방향·시간구간을 가정한 횟수만큼 반복; 시군구 전체나 24시간으로 확대하지 않음'))
    if distance_reference is not None:
        result['provenance']['distance_basis']='official_link_spatial_candidate'
        result['provenance']['distance_reference']=deepcopy(distance_reference)
        result['provenance']['distance_assumption']=('길이는 공식 도로 링크 원문값. 검지기-링크 공식 대응, 2024/2026 형상 동일성은 미검증. '
            '선택 차로의 관측 통과량이 링크 전 구간에서 일정하다고 가정. 차로수로 추가 곱하지 않음. '
            '선택한 속도 가로축·시간의 결합은 별도 전용 가정이며 실시간 지도 속도는 사용하지 않음.')
        result['activity_basis'] += ' '+result['provenance']['distance_assumption']
    return result
