"""Assess transport inside a private quarry at a common operating boundary."""

from math import isclose, isfinite

from .paved_road_reference import checked_paved_factors


UNPAVED = dict(title='미국 EPA AP-42 13.2.2 · 산업 비포장도로 식 1a·표 1~3',
               url='https://www.epa.gov/sites/default/files/2020-10/documents/13.2.2_unpaved_roads.pdf')
PAVED = dict(title='미국 EPA AP-42 13.2.1 · 포장도로 재비산 식 1·표 1',
             url='https://www.epa.gov/sites/default/files/2020-10/documents/13.2.1_paved_roads.pdf')
KICT = dict(title='한국건설기술연구원 · 건설현장 미세먼지 예측·관리 표 2-13·15',
            url='https://www.codil.or.kr/filebank/original/RK/OTKCRK220141/OTKCRK220141.pdf')
CITY = dict(title='경주시 · 2025년 육상골재 채취 사업장 11곳 현장 점검',
            url='https://search.gyeongju.go.kr/news/page.do?mnu_uid=1335&pageNo=51&pageOrder=0&pagePrvNxt=1&pageRef=0&parm_bod_uid=298408&parm_mnu_uid=0&srchBgpUid=-1&srchColumn=&srchEDate=&srchEnable=1&srchKeyword=&srchSDate=&srchVoteType=-1&step=258')
OBSERVATION = dict(title='서효재 외(2024) · 채석단지 인근 운반로 농도 관측',url='https://doi.org/10.7851/ksrp.2024.30.3.001')

DISTANCE = {'oneway':'사유지 구간 거리는 편도 길이', 'round':'사유지 구간 거리는 왕복 전체 길이'}
PASS_COUNT = {'traverse':'양방향의 편도 통과를 합한 횟수', 'round':'왕복 운송 횟수'}
CLOSED_LOOP = '왕복은 같은 구간을 양방향으로 운행'
DRY = '같은 건조 운행일의 산업 운반로 AP-42 참고식 적용'
DUST_FIXED = '중량 변경안의 비포장 표면 조건은 기존과 동일'
SAME_TRAVEL = '같은 운송량과 주행거리로 비교'
FULL_EV = '경유차를 완전 배터리 전기 덤프트럭으로 전량 교체'
TAILPIPE_REFERENCE = '국내 건설현장 25톤급 덤프트럭 배기관 참고계수 적용'
SILT_CHOICES = {
    'haul':('EPA 채석장 채굴장 왕복 운반로 미사 참고값 적용', (5,8.3,15), UNPAVED),
    'plant':('EPA 채석장 처리시설 내부 도로 미사 참고값 적용', (2.4,10,16), UNPAVED),
    'domestic':('국내 건설 이동로 미사 14.1% 참고값 적용',(14.1,14.1,14.1),KICT),
}
KICT_TAILPIPE = {'PM10':.43,'PM2.5':.396,'NOx':19.6,'SOx':.385,'VOC':.746}
UNPAVED_K = {'PM10':(1.5,.9),'PM2.5':(.15,.9),'TSP':(4.9,.7)}
SPECIES = tuple(dict.fromkeys((*UNPAVED_K,*KICT_TAILPIPE,'CO','NH3','BC','CO2')))
PAVED_SPECIES = {'PM10':'PM10','PM2.5':'PM25'}
KG_PER_SHORT_TON = 907.18474
LB_PER_VMT_TO_G_PER_VKT = 281.9
SPECS = {
    'length':('사유지 구간 거리','km',2_000), 'passes':('하루 사유지 통과 횟수','회/일',10_000_000),
    'days':('공통 운행일','일',366),'site_vkt':('기존 사유지 GPS 주행량','대·km',10**10),
    'after_vkt':('전기안 사유지 GPS 주행량','대·km',10**10),
    'public_passes':('공공도로 하루 교통량','대/일',10_000_000),
    'weight':('기존 전체 운행 평균중량','톤',300), 'after_weight':('변경 전체 운행 평균중량','톤',300),
    'speed':('공통 평균 차속','km/h',150), 'silt':('비포장 노면 미사 함량','%',100),
    'paved_silt':('포장 후 노면 실트부하','g/m²',10_000), 'paved_factor':('포장 후 현장 재비산 계수','g/km',100_000),
    'pave_pct':('같은 작업 범위의 포장 재비산 저감률','%',100),
    'diesel_l':('사유지 기존 경유 사용량','L',10**10),'diesel_g_l':('경유 배기관 배출계수','g/L',1_000_000),
    'diesel_g_km':('기존 경유 배기관 거리계수','g/km',100_000),
    'meter':('전기안 충전기 실측 전력량','kWh',10**11),'charge_rate':('충전기 기준 전력 원단위','kWh/km',100),
    'grid':('충전 소비단 배출계수','g/kWh',100_000),
}


def _validate(fields):
    for key,(label,unit,limit) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        if (type(value) not in (int,float) or not isfinite(value) or not 0<=value<=limit
                or unit in ('일','회/일','대/일') and value%1 or key in ('length','weight','after_weight','charge_rate') and value==0):
            raise ValueError(f'{label}의 범위와 단위를 확인해 주세요.')
    if {'pave_pct','paved_factor'}<=fields.keys():
        raise ValueError('포장 후 재비산은 현장 계수와 저감률 중 하나를 선택해 주세요.')
    if fields.get('silt_ref') not in (None,*SILT_CHOICES) or fields.get('length_basis') not in (None,*DISTANCE) or fields.get('count_basis') not in (None,*PASS_COUNT):
        raise ValueError('거리·통과·노면의 기준을 확인해 주세요.')
    if fields.get('species') not in (None,*SPECIES):
        raise ValueError('대상 배출 물질을 확인해 주세요.')


def _travel(fields):
    if 'site_vkt' in fields:
        return fields['site_vkt'],None,None
    length,count,days = (fields.get(key) for key in ('length','passes','days'))
    lb,cb = fields.get('length_basis'),fields.get('count_basis')
    if None in (length,count,days,lb,cb):
        return None,None,None
    copies = 1
    divisor = 1
    if lb=='oneway' and cb=='round':
        if not fields.get('closed_loop'):
            return None,None,'편도 길이와 왕복 횟수를 곱하려면 같은 구간을 돌아오는지 확인해 주세요.'
        copies = 2
    if lb=='round' and cb=='traverse':
        if not fields.get('closed_loop'):
            return None,None,'왕복 길이에 편도 통과를 쓰려면 양방향이 같은 구간인지 확인해 주세요.'
        divisor = 2
    return length*count*days*copies/divisor,dict(length=length,count=count,days=days,copies=copies,divisor=divisor),None


def _silt(fields):
    if 'silt' in fields:
        v = fields['silt']
        return (v,v,v),None
    if key:=fields.get('silt_ref'):
        return SILT_CHOICES[key][1],SILT_CHOICES[key][2]
    return None,None


def _dust(fields,travel,after_travel,paved_factors):
    species = fields.get('species')
    silts,source = _silt(fields)
    old_weight,new_weight = fields.get('weight'),fields.get('after_weight')
    speed = fields.get('speed')
    dry = fields.get('dry')
    old,new = None,None
    k,exponent = UNPAVED_K.get(species,(None,None))
    reasons = {}
    if dry and None not in (k,silts,speed):
        if not (8<=speed<=69 and 1.8<=min(silts)<=max(silts)<=25.2):
            reasons['unpaved'] = '비포장 식의 시험 범위는 미사 1.8~25.2%, 평균 차속 8~69km/h입니다.'
        else:
            for arm,weight,distance in (('base',old_weight,travel),('electric',new_weight,after_travel)):
                if arm=='electric' and not fields.get('same_silt'):
                    continue
                if None in (weight,distance):
                    continue
                short_tons = weight*1000/KG_PER_SHORT_TON
                if not 2<=short_tons<=290:
                    reasons[arm] = '비포장 식의 평균중량은 2~290 short ton의 시험 범위를 적용합니다.'
                    continue
                rates = [LB_PER_VMT_TO_G_PER_VKT*k*(s/12)**exponent*(short_tons/3)**.45 for s in silts]
                part = dict(rate=rates[1],mass=rates[1]*distance/1000,range=[r*distance/1000 for r in rates],weight=short_tons)
                if arm=='base':
                    old = part
                else:
                    new = part
    paved = None
    if fields.get('dry') and k is not None and travel is not None:
        factor = fields.get('paved_factor')
        loading = fields.get('paved_silt')
        if factor is not None:
            paved = dict(mass=factor*travel/1000,rate=factor,basis='field')
        elif 'pave_pct' in fields and old is not None:
            fraction = 1-fields['pave_pct']/100
            paved = dict(mass=old['mass']*fraction,range=[v*fraction for v in old['range']],basis='percentage')
        elif species in PAVED_SPECIES and None not in (old_weight,loading,speed):
            ref = checked_paved_factors(paved_factors)
            short_tons = old_weight*1000/ref['kg_per_short_ton']
            valid = all(ref[key][0]<=value<=ref[key][1] for key,value in (
                ('silt_g_m2_range',loading),('weight_short_ton_range',short_tons),('speed_kph_range',speed)))
            if valid:
                k_paved = ref['k_g_vkt'][PAVED_SPECIES[species]]
                grade = k_paved*loading**ref['silt_exponent']*short_tons**ref['weight_exponent']
                paved = dict(mass=grade*travel/1000,rate=grade,basis='ap42',k=k_paved,weight=short_tons,
                             s_exp=ref['silt_exponent'],w_exp=ref['weight_exponent'])
            else:
                reasons['paved'] = '포장 식의 시험 범위는 실트부하 0.03~400g/m², 2~42 short ton, 1~88km/h입니다. 포장 후 현장 계수 또는 같은 범위의 감축률을 입력할 수 있습니다.'
    return dict(silts=list(silts) if silts is not None else None,silt_source=source,k=k,s_exp=exponent,base=old,electric=new,paved=paved,reasons=reasons)


def assess(fields, *, paved_factors=None):
    _validate(fields)
    private,components,scope_issue = _travel(fields)
    ev_distance = fields.get('after_vkt',private if fields.get('same_travel') else None)
    if fields.get('same_travel') and None not in (private,ev_distance) and not isclose(private,ev_distance):
        raise ValueError('같은 주행거리로 비교 중입니다. 두 주행량이 다르면 변경 주행량을 사용하는 조건으로 바꿔 주세요.')
    species = fields.get('species')
    factor = fields.get('diesel_g_km')
    reference = factor is None and fields.get('kict_tailpipe') and species in KICT_TAILPIPE
    if reference:
        factor = KICT_TAILPIPE[species]
    fuel = fields.get('diesel_l')
    fuel_factor = fields.get('diesel_g_l')
    direct = None
    direct_basis = None
    if species and None not in (fuel,fuel_factor):
        direct,direct_basis = fuel*fuel_factor/1000,'fuel'
    elif species and None not in (private,factor):
        direct,direct_basis = private*factor/1000,'distance'
    power = fields.get('meter')
    if power is None and None not in (ev_distance,fields.get('charge_rate')):
        power = ev_distance*fields['charge_rate']
    upstream = power*fields['grid']/1000 if species and power is not None and 'grid' in fields else None
    dust = _dust(fields,private,ev_distance,paved_factors)
    ratio = None
    if fields.get('dry') and fields.get('same_travel') and fields.get('same_silt') and species in UNPAVED_K and 'unpaved' not in dust['reasons'] and {'weight','after_weight','speed'}<=fields.keys():
        if all(2<=fields[k]*1000/KG_PER_SHORT_TON<=290 for k in ('weight','after_weight')) and 8<=fields['speed']<=69:
            ratio = (fields['after_weight']/fields['weight'])**.45
    return dict(private=private,distance_parts=components,scope_issue=scope_issue,ev_distance=ev_distance,
                direct=direct,direct_basis=direct_basis,tailpipe_factor=factor,tailpipe_reference=bool(reference),
                electric_direct=0 if fields.get('full_ev') and species else None,power=power,upstream=upstream,dust=dust,ratio=ratio)
