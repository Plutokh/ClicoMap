"""Explicit transfer of a province/fuel mean, never a fuel×size×age road-VKT join."""
from copy import deepcopy
from datetime import date,timedelta
import math,re

PROVINCES={'11':'SEOUL','26':'BUSAN','27':'DAEGU','28':'INCHEON','29':'GWANGJU','30':'DAEJEON','31':'ULSAN',
    '36':'SEJONG','41':'GYEONGGI','42':'GANGWON','51':'GANGWON','43':'CHUNGBUK','44':'CHUNGNAM',
    '45':'JEONBUK','52':'JEONBUK','46':'JEONNAM','47':'GYEONGBUK','48':'GYEONGNAM','50':'JEJU'}


def selected_row(material,*,region,vehicle_type,fuel,use):
    if (material.get('version')!=1 or material.get('region')!=region or not isinstance(region,str) or not re.fullmatch(r'\d{5}',region) or
        material.get('province')!=PROVINCES.get(region[:2])):
        raise ValueError('측정치 요약의 지역·버전을 확인하세요.')
    source=material['source_version']
    if (source.get('evidence_stage')!='2025_published_measurement_summary' or source.get('method_break_year')!=2025 or
        any(source.get(k) is not False for k in ('annual_total_available','joint_age_fuel_size_vkt_available','district_road_vkt_observed','sample_counts_available'))):
        raise ValueError('측정치 요약의 산출방식·미확보 범위가 다릅니다.')
    vehicle='승용차' if vehicle_type in ('passenger_small','passenger_small_mpi','passenger_small_gdi') else '승합차' if vehicle_type in ('bus_large','bus_city') else None
    category={'gasoline':'휘발유','diesel':'경유','lpg':'LPG'}.get(fuel)
    if vehicle is None or category is None:raise ValueError('해당 차종·연료의 측정치 대용값이 미확보입니다. 기타연료를 CNG로 전용하지 않습니다.')
    rows=[r for r in material['rows'] if r['year']==2025 and r['region']==material['province'] and r['use']==use and
          r['dimension']=='fuel' and r['vehicle_type']==vehicle and r['category']==category and r['size']=='' and r['unit']=='km/vehicle/day']
    if len(rows)!=1:raise ValueError('해당 시도·용도·차종·연료의 고유한 주행거리 측정치 요약이 없습니다.')
    row=rows[0]
    src=next((s for s in source['verified_sources'] if s['id']==row['source_id']),None)
    if (not src or row['source_sha256']!=src['sha256'] or row['source_file']!=src['path'] or
        not re.fullmatch('[a-f0-9]{64}',row['source_sha256']) or type(row['source_row']) is not int or row['source_row']<=0 or row['aggregate_row'] is not False):
        raise ValueError('주행거리 측정치의 원문 행·집계 경계를 확인하세요.')
    return deepcopy(row)


def basis(row):
    return (f"2025년 {row['region_name']} {row['use']} {row['vehicle_type']} {row['category']} 공개 측정치 요약 {row['value']}km/대/일을 사용자 차량군에 전용하는 대용값. "
        '소형/대형·제작연월·대상 구·도로 현장 VKT는 미확보. 2024년까지의 가중 추정치와 산출방식이 다르며 연간 총량은 원문 미제공. 회고 자료이며 시행 당시 이용 가능한 예보가 아님.')


def reference(material,*,region,vehicle_type,fuel,use,count,evaluation_start,evaluation_days,confirmed):
    if confirmed is not True:raise ValueError('2025년 측정치 요약·방법 단절·시도 대용 전용을 명시적으로 확인하세요.')
    row=selected_row(material,region=region,vehicle_type=vehicle_type,fuel=fuel,use=use);value=row['value']
    if type(value) not in (int,float) or not math.isfinite(value) or value<=0:
        raise ValueError('원문0·결측은 적용 가능한 양의 주행거리 대용값이 아닙니다. 실제 무주행으로 해석하지 않습니다.')
    if type(count) is not int or not 1<=count<=10_000_000 or type(evaluation_days) is not int or not 1<=evaluation_days<=1830:
        raise ValueError('대수·평가 일수를 확인하세요.')
    first=date.fromisoformat(evaluation_start)
    if first.isoformat()!=evaluation_start or (first+timedelta(days=evaluation_days-1)).year!=first.year:
        raise ValueError('주행거리 전용은 달력 날짜와 열화 연도를 구분하세요.')
    inputs=dict(region=region,vehicle_type=vehicle_type,fuel=fuel,use=use,count=count,evaluation_start=evaluation_start,
        evaluation_days=evaluation_days,confirmed=confirmed)
    provenance=dict(version=1,status='conditional_2025_province_measurement_transfer',inputs=inputs,
        material=dict(version=1,region=region,province=material['province'],rows=[deepcopy(row)],source_version=deepcopy(material['source_version'])),
        population_vkt_observed=False,road_fleet_join_verified=False,annual_total_from_source=False,evaluation_period_vkt_observed=False)
    return dict(daily_km=value,reference_total_vkt_km=count*value*evaluation_days,basis=basis(row),provenance=provenance,
        source_file=row['source_file'],source_row=row['source_row'],status='measurement_summary_proxy',year=2025,region=material['province'])


def validate_reference(cohort,inventory_year):
    p=cohort.get('activity_reference_provenance')
    if p is None:return
    built=reference(p['material'],**p['inputs'])
    if (p!=built['provenance'] or cohort['reference_total_vkt_km']!=built['reference_total_vkt_km'] or
        (cohort['vehicle_type'],cohort['fuel'])!=(p['inputs']['vehicle_type'],p['inputs']['fuel']) or
        inventory_year!=int(p['inputs']['evaluation_start'][:4])):
        raise ValueError('주행거리 측정치 전용 가정과 차량군 기준 VKT·평가연도가 다릅니다.')
