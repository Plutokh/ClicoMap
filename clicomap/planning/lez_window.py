"""Compare exposure windows and conditional avoided crossings on one road."""

from functools import lru_cache
import json
from math import isclose, isfinite
from pathlib import Path


CLASSES = {'car':'승용','van':'승합','truck':'화물','special':'특수'}
ARMS = {'base':'기준안','peak':'출퇴근안'}
REGISTER = '수원시 2026년 10월 등록 구성을 통행 구성으로 가정'
OFFICIAL = '수원시 계절관리제 06~21시를 기준안 시간으로 적용'
RULE = dict(title='수원시 · 5등급 계절관리제 시행 시간', url='https://www.suwon.go.kr/sw-www/deptHome/dep_env/env_02/env_02_07/env_02_05_08.jsp')
SPECS = {
    'base_count':('기준안 시간대 관측 통행량','대',1e8),
    'peak_count':('출퇴근안 시간대 관측 통행량','대',1e8),
    'eligible':('규제 대상 통행 비중','%',100),
    'avoid':('대상 중 해당 구간 순미통과율','%',100),
    'biz':('해당 구간을 피할 통행 중 사업용 비중','%',100),
    'length':('같은 제한 구간 길이','km',1e4),
    'factor':('규제 대상 평균 NOx 계수','g/km',1e5),
    **{key+'_share':(label+' 통행 비중','%',100) for key,label in CLASSES.items()},
}


@lru_cache(maxsize=1)
def source_data():
    path = Path(__file__).resolve().parents[1]/'data/static/suwon_intersection_traffic.json'
    source = json.loads(path.read_text('utf-8'))
    if source['version']!=1 or set(source['fleet'])!=set(CLASSES):
        raise ValueError('수원 교차로 자료의 형식이 다릅니다.')
    for row in source['sites'].values():
        values = row['hourly']
        if (len(values)!=24 or sum(values)!=row['total'] or any(type(n) is not int or n<0 for n in values)
                or not all(values[h]==n for h,n in row['peak_check'])):
            raise ValueError('수원 교차로 자료의 시간대·주야간 수치가 일치하지 않습니다.')
    for row in source['fleet'].values():
        if type(row['total']) is not int or type(row['commercial']) is not int or not 0<=row['commercial']<=row['total']:
            raise ValueError('수원 등록자료의 용도별 합계가 일치하지 않습니다.')
    return source


def hour_set(windows):
    hours = set()
    for first,last in windows:
        if not (type(first) is type(last) is int and 0<=first<last<=24):
            raise ValueError('시간 범위를 0~24시의 정각으로 입력해 주세요.')
        active = set(range(first,last))
        if hours&active:
            raise ValueError('규제 시간대가 겹칩니다. 겹치지 않는 시간 범위를 알려주세요.')
        hours.update(active)
    return sorted(hours)


def city_match(place):
    name = (place or {}).get('name','')
    return bool(name.endswith('수원시') or (place or {}).get('code') in ('41110','41111','41113','41115','41117'))


def survey_scope(place):
    return city_match(place) and place.get('name','').endswith('수원시')


def assess(fields):
    for key,(label,unit,maximum) in SPECS.items():
        if key in fields:
            value = fields[key]
            if (type(value) not in (int,float) or not isfinite(value) or not 0<=value<=maximum or unit=='대' and value%1):
                raise ValueError(f'{label}은 0~{maximum:g} {unit} 범위의 값으로 알려주세요.')
    base,peak = (hour_set(fields.get(key,[])) for key in ('base','peak'))
    if base and peak and not set(peak)<=set(base):
        raise ValueError('시간 축소 비교에서 출퇴근안의 시간은 기준안 시간 안에 들어가야 합니다.')
    source = source_data()
    site = fields.get('site')
    if site and not city_match(fields.get('place')):
        raise ValueError('선택한 공개 교차로는 수원시에 있습니다. 대상 지역 또는 직접 관측값을 확인해 주세요.')
    if fields.get('official') and not city_match(fields.get('place')):
        raise ValueError('연결한 계절관리제 시간은 수원시 시행 안내입니다. 대상 지역에 맞는 시간을 알려주세요.')
    proxy = fields.get('register') is True
    if proxy and not city_match(fields.get('place')):
        raise ValueError('연결한 등록자료는 수원시 자료입니다. 다른 지역의 구성은 직접 입력해 주세요.')
    fleet = source['fleet']
    total_fleet = sum(values['total'] for values in fleet.values())
    business = sum(values['commercial'] for values in fleet.values())
    manual_share = {key:fields[key+'_share']/100 for key in CLASSES if key+'_share' in fields}
    complete_share = len(manual_share)==4
    if sum(manual_share.values())>1+1e-9 or complete_share and not isclose(sum(manual_share.values()),1,abs_tol=1e-9):
        raise ValueError('승용·승합·화물·특수 통행 비중의 합을 100%로 맞춰 주세요.')
    shares = manual_share if complete_share else {
        key:values['total']/total_fleet for key,values in fleet.items()} if proxy and not manual_share else {}
    biz = fields['biz']/100 if 'biz' in fields else business/total_fleet if proxy else None
    work = dict(hours=dict(base=base,peak=peak),source=None,counts={},estimates={},classes={},biz=biz,
                share_basis='직접 입력 통행 비중' if complete_share else '등록 비중을 통행 비중으로 가정' if shares else None,
                fleet_total=total_fleet,fleet_business=business,share=shares,day_total=None,
                survey_conflict=site in source['excluded'])
    direct = {'base_count','peak_count'}&fields.keys()
    if site in source['sites'] and not survey_scope(fields.get('place')) and not direct:
        raise ValueError('공개 표본은 수원시 범위에 연결돼 있습니다. 구를 지정하면 같은 지점의 두 시간대 관측을 알려주세요.')
    if not (base and peak):
        return work
    if direct=={'base_count','peak_count'}:
        work.update(source='direct',counts=dict(base=fields['base_count'],peak=fields['peak_count']),
                    day_total=fields['base_count'] if len(base)==24 else None)
    elif site in source['sites'] and not direct:
        sample = source['sites'][site]['hourly']
        work.update(source='survey',counts={key:sum(sample[h] for h in hours) for key,hours in work['hours'].items()},
                    day_total=sum(sample))
    if not work['counts']:
        return work
    a,b = (work['counts'][key] for key in ARMS)
    if b>a:
        raise ValueError('출퇴근안의 부분 시간 합계는 같은 자료의 기준안 합계보다 클 수 없습니다.')
    for key,count in work['counts'].items():
        work['classes'][key] = {name:count*share for name,share in shares.items()}
    if not {'eligible','avoid'}<=fields.keys():
        return work
    share,avoid = fields['eligible']/100,fields['avoid']/100
    for key,count in work['counts'].items():
        targeted = count*share
        removed = targeted*avoid
        item = dict(targeted=targeted,removed=removed,after=count-removed)
        if fields.get('exception') and biz is not None:
            item.update(business_loss=removed*biz,after_exception=removed*(1-biz),traffic_with_exception=count-removed*(1-biz))
        applied_known = not fields.get('exception') or 'after_exception' in item
        if work['day_total'] is not None and applied_known:
            item['road_after'] = work['day_total']-item.get('after_exception',removed)
        if {'length','factor'}<=fields.keys() and applied_known:
            factor = fields['length']*fields['factor']/1000
            item['nox'] = removed*factor
            if 'after_exception' in item:
                item['nox_exception'] = item['after_exception']*factor
        work['estimates'][key] = item
    return work
