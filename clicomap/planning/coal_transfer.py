"""Fixed-boundary material accounting, dated outages, and direct emissions."""

from calendar import monthrange
from datetime import date, timedelta
from math import fsum, isfinite

from .earthwork_support import AP42, K, drop_factor
from .quarry_transport import KICT, KICT_TAILPIPE


SPECS = {
    'mass': ('기준 처리량','톤',0,1e10), 'after_mass': ('대안 계획 처리량','톤',0,1e10),
    'truck_before': ('기준 운반차 비중','%',0,100), 'truck_after': ('대안 정상 운반차 비중','%',0,100),
    'payload': ('운반차 적재 중량','톤/회',.01,500), 'trip': ('운반차 왕복 거리','km',.001,1000),
    'tail': ('운반차 배기관 계수','g/km',0,1e6), 'road': ('도로 재비산 계수','g/km',0,1e6),
    'truck_drop': ('운반차 상하차 계수','g/톤',0,1e6), 'belt_drop': ('컨베이어 잔여 낙하 배출계수','g/톤',0,1e6),
    'wind': ('개방 낙하점 평균 풍속','m/s',0,150), 'moisture': ('인수탄 수분','%',0,100),
    'silt': ('인수탄 미사 함량','%',0,100), 'capture': ('컨베이어 낙하 포집률','%',0,100),
    'days': ('평가 기간','일',1,3660), 'stop_days': ('고장 1회당 중단','일',1,3660),
    'every_months': ('고장 반복 간격','개월',1,120), 'fallback': ('고장일 전체 운반차 한도','톤/일',0,1e8),
}
INTEGER = {'days','stop_days','every_months'}
MASS_BASIS = {'인수식':'수분을 포함한 입고 상태 기준','건식':'수분을 제외한 건조 질량 기준'}
SAME_MASS = '전후 같은 물량으로 비교'
ONE_LOT = '앞뒤 공정에 같은 석탄이 한 번씩 통과하는 직렬 경로'
UNIFORM = '매일 계획 처리량이 같다는 시나리오'
COAL_REF = 'EPA 석탄화력 인수탄 수분·미사 참고값 적용'
OPEN_DROP = '개방 석탄 낙하에 AP-42 적용'
MATCHED_DROP = '포집률은 같은 조건의 개방 낙하를 기준으로 적용'
KICT_CHOICE = '국내 건설현장 25톤급 경유 덤프트럭 계수 적용'
MATCHED_PUBLIC = {'receipts_t':'공개 입고량 전체가 선택한 이송 구간을 한 번 통과',
                  'issues_t':'공개 출고량 전체가 선택한 이송 구간을 한 번 통과'}


def _outage(fields,plan_mass):
    wanted = fields['mode']=='outages' or any(key in fields for key in ('first_stop','stop_days','every_months'))
    if not wanted:
        return None
    keys = ('start','days','first_stop','stop_days','every_months','fallback','uniform')
    absent = [key for key in keys if fields.get(key) is None or key=='uniform' and not fields[key]]
    if all(key in fields for key in ('start','days','first_stop')):
        start,first = (date.fromisoformat(fields[key]) for key in ('start','first_stop'))
        end = start+timedelta(days=int(fields['days']))
        if not start <= first < end:
            raise ValueError('첫 고장일은 평가 기간 안의 날짜로 알려주세요.')
    if absent:
        return dict(missing=absent,events=[],rows=[])

    start,first = (date.fromisoformat(fields[key]) for key in ('start','first_stop'))
    end = start+timedelta(days=int(fields['days']))
    disabled = set()
    events = []
    months = first.year*12+first.month-1
    for step in range(int(fields['days'])//28+2):
        year,month_index = divmod(months+step*int(fields['every_months']),12)
        month = month_index+1
        when = date(year,month,min(first.day,monthrange(year,month)[1]))
        if when>=end:
            break
        days = min((end-when).days,int(fields['stop_days']))
        events.append(dict(first=when.isoformat(),days=days))
        disabled.update(when+timedelta(days=i) for i in range(days))
    if plan_mass is None or 'truck_after' not in fields:
        return dict(missing=[],events=events,count=len(disabled),rows=[])
    daily = plan_mass/fields['days']
    normal_truck = daily*fields['truck_after']/100
    fallback_truck = min(daily,fields['fallback'])
    months_work = {}
    for offset in range(int(fields['days'])):
        day = start+timedelta(days=offset)
        row = months_work.setdefault(day.isoformat()[:7],dict(days=0,outage=0,truck=0.,belt=0.,deferred=0.))
        down = day in disabled
        row['days'] += 1
        row['outage'] += int(down)
        row['truck'] += fallback_truck if down else normal_truck
        row['belt'] += 0 if down else daily-normal_truck
        row['deferred'] += (daily-fallback_truck) if down else 0
    # Calculate totals from exact day counts. Monthly detail is a display of the same dispatch.
    normal_days = fields['days']-len(disabled)
    truck_mass = normal_days*normal_truck+len(disabled)*fallback_truck
    belt_mass = normal_days*(daily-normal_truck)
    return dict(missing=[],events=events,count=len(disabled),daily=daily,normal_truck=normal_truck,
                fallback_truck=fallback_truck,truck=truck_mass,belt=belt_mass,
                deferred=len(disabled)*(daily-fallback_truck),rows=[dict(month=key,**row) for key,row in months_work.items()])


def _factors(fields):
    species = fields.get('species')
    measured = fields.get('tail')
    tail = KICT_TAILPIPE.get(species) if measured is None and fields.get('kict') else measured
    truck_drop = fields.get('truck_drop')
    ap42,moisture,silt = None,fields.get('moisture'),fields.get('silt')
    applying_ap42 = truck_drop is None and fields.get('ap42') and species in K
    if fields.get('public_basis')=='건식' and (fields.get('coal_ref') or applying_ap42):
        raise ValueError('인수탄 낙하식의 처리량은 수분을 포함한 인수식으로 맞춰 주세요. 건식은 같은 건식 기준의 직접 계수를 사용합니다.')
    if fields.get('coal_ref'):
        moisture = 4.5 if moisture is None else moisture
        silt = 2.2 if silt is None else silt
    if applying_ap42:
        wind = fields.get('wind')
        for value,low,high,name in ((wind,.6,6.7,'wind'),(moisture,.25,4.8,'moisture'),(silt,.44,19,'silt')):
            if value is not None and not low<=value<=high:
                raise ValueError(f'{SPECS[name][0]}은 AP-42 검증 범위 {low:g}~{high:g}{SPECS[name][1]}로 알려주세요.')
        if None not in (wind,moisture,silt):
            ap42 = dict(k=K[species],wind=wind,moisture=moisture,silt=silt,
                        ref_moisture=fields.get('coal_ref',False) and 'moisture' not in fields,
                        ref_silt=fields.get('coal_ref',False) and 'silt' not in fields)
            truck_drop = 1000*drop_factor(K[species],wind,moisture)
    belt_drop = fields.get('belt_drop')
    captured = False
    if belt_drop is None and truck_drop is not None and fields.get('matched_drop') and 'capture' in fields:
        belt_drop = truck_drop*(1-fields['capture']/100)
        captured = True
    return dict(tail=tail,tail_reference=measured is None and tail is not None,road=fields.get('road'),
                truck_drop=truck_drop,belt_drop=belt_drop,ap42=ap42,captured=captured)


def _after(mass,fields,outage):
    if mass is None or fields.get('truck_after') is None:
        return None
    if outage is not None:
        if 'truck' not in outage:
            return None
        return dict(truck=outage['truck'],belt=outage['belt'])
    truck = mass*fields['truck_after']/100
    return dict(truck=truck,belt=mass-truck)


def _emission(routes,fields,factors):
    if routes is None:
        return None
    truck,belt = routes['truck'],routes['belt']
    distance = truck/fields['payload']*fields['trip'] if {'payload','trip'}<=fields.keys() else None
    if truck==0:
        distance = 0

    def mass(activity,factor):
        return 0 if activity==0 else activity*factor/1000 if activity is not None and factor is not None else None

    layers = {'tail':mass(distance,factors['tail'])}
    if fields.get('species') in K:
        layers.update(road=mass(distance,factors['road']),
                      truck_drop=mass(truck,factors['truck_drop']),belt_drop=mass(belt,factors['belt_drop']))
    return dict(**routes,distance=distance,total_t=truck+belt,layers=layers,
                total_kg=fsum(layers.values()) if None not in layers.values() else None)


def assess(fields,public=None):
    for key,(label,unit,low,high) in SPECS.items():
        value = fields.get(key)
        if key in fields and (type(value) not in (int,float) or not isfinite(value) or not low<=value<=high
                              or key in INTEGER and value!=int(value)):
            raise ValueError(f'{label}의 값과 단위({unit})를 확인해 주세요.')
    for key in ('start','first_stop'):
        if key in fields and not 1900<=date.fromisoformat(fields[key]).year<=2190:
            raise ValueError('날짜를 연월일로 알려주세요.')
    mass = fields.get('mass',public[fields['matched_public']] if public and fields.get('matched_public') else None)
    plan_mass = fields.get('after_mass',mass if fields.get('same_mass') else None)
    if fields.get('same_mass') and mass is not None and plan_mass is not None and mass!=plan_mass:
        raise ValueError('전후 같은 물량 비교에는 동일한 처리량을 입력해 주세요.')
    outage = _outage(fields,plan_mass)
    before = None
    if mass is not None and 'truck_before' in fields:
        truck = mass*fields['truck_before']/100
        before = dict(truck=truck,belt=mass-truck)
    factors = _factors(fields)
    left = _emission(before,fields,factors)
    right = _emission(_after(plan_mass,fields,outage),fields,factors)
    decomposition = None
    if left and right and left['total_t']>0 and right['total_t']>0 and None not in (left['total_kg'],right['total_kg']):
        t0,t1 = left['total_t'],right['total_t']
        i0,i1 = left['total_kg']/t0,right['total_kg']/t1
        decomposition = dict(t0=t0,t1=t1,i0=i0,i1=i1,quantity=(t0-t1)*(i0+i1)/2,
                             intensity=(i0-i1)*(t0+t1)/2,net=left['total_kg']-right['total_kg'])
    return dict(mass=mass,plan_mass=plan_mass, public_applied=public is not None and mass is not None and
                'mass' not in fields and bool(fields.get('matched_public')),
                outage=outage,before=left,after=right,factors=factors,
                decomposition=decomposition,
                unique=mass if fields.get('serial') and fields['mode']=='identity' else None)
