"""Direct diesel emissions and outage energy accounting for building backup power."""

from math import fsum, isfinite


FUELS = {'PM10':(0.31,0.0573),'NOx':(4.41,3.2),'CO':(0.95,0.85)}
DIESEL_HHV_MJ_L = 37.8
DIESEL_LHV_MJ_L = 35.3
EEA_G_GJ = {'PM10':30, 'PM2.5':30, 'NOx':942, 'CO':130, 'NMVOC':50}
KR_DIESEL_SULFUR_PPM = 10
KR_DIESEL_DENSITY_KG_L = 0.835
LB_MMBTU_TO_G_MJ = 453.59237/1055.05585262
EPSILON = 1e-9

# label, unit, inclusive lower bound, inclusive upper bound
NUMBERS = {
    'test_before':('기준 연간 시험운전 연료','L/년',0,1e8),
    'test_after':('대안 연간 시험운전 연료','L/년',0,1e8),
    'hours':('정전 목표시간','시간',0.01,168),
    'load':('필수 부하','kW',0.001,1e5),
    'pv':('정전 중 태양광 출력','kW',0,1e5),
    'capacity':('배터리 용량','kWh',0,1e7),
    'inverter':('배터리 최대 방전 출력','kW',0,1e5),
    'initial':('정전 시작 충전율','%',0,100),
    'floor':('최저 충전율','%',0,100),
    'eta':('방전 효율','%',0.01,100),
    'charge_kw':('배터리 최대 충전 출력','kW',0,1e5),
    'charge_eta':('충전 효율','%',0.01,100),
    'generator':('경유 발전기 전기 출력','kW',0,1e5),
    'fuel':('정전 중 사용 가능한 경유','L',0,1e7),
    'burn':('발전 전력당 경유 사용량','L/kWh',0.0001,50),
    'engine_hp':('경유 엔진 정격 축출력','hp',0.01,1e6),
    'thermal_kw':('엔진 정격 열입력','kW열',0.01,1e6),
    'sulfur_ppm':('경유 황함량','ppm',0,1e6),
    'density':('경유 밀도','kg/L',0.5,1.2),
    'nox_factor':('NOx 배출계수','g/L',0,1e4),
    'pm10_factor':('PM10 배출계수','g/L',0,1e4),
    'pm25_factor':('PM2.5 배출계수','g/L',0,1e4),
    'sox_factor':('SOx 배출계수','g/L',0,1e4),
    'co_factor':('CO 배출계수','g/L',0,1e4),
    'nmvoc_factor':('NMVOC 배출계수','g/L',0,1e4),
}
FACTORS = {'PM10':'pm10_factor','NOx':'nox_factor','PM2.5':'pm25_factor','SOx':'sox_factor','CO':'co_factor',
           'NMVOC':'nmvoc_factor'}


def _check(value,label,low,high):
    if type(value) not in (int,float) or not isfinite(value) or not low<=value<=high:
        raise ValueError(f'{label} 값의 범위와 단위를 확인해 주세요.')


def validate(fields):
    for key in ('island','diesel','uncontrolled','ap42','eea','kr_diesel','site_only'):
        if key in fields and type(fields[key]) is not bool:
            raise ValueError('독립운전 여부와 배출계수 적용 조건을 확인해 주세요.')
    if fields.get('ap42') and fields.get('eea'):
        raise ValueError('미국 AP-42와 EMEP/EEA 중 적용할 계수 자료 하나를 선택해 주세요.')
    for key,(label,_,low,high) in NUMBERS.items():
        if key in fields:
            _check(fields[key],label,low,high)
    if 'initial' in fields and 'floor' in fields and fields['floor']>fields['initial']:
        raise ValueError('최저 충전율이 정전 시작 충전율보다 높습니다. 두 충전율을 확인해 주세요.')
    profile = fields.get('profile',[])
    if len(profile)>48:
        raise ValueError('한 정전에서 순서대로 최대 48개 구간을 비교합니다.')
    for row in profile:
        if set(row)-{'segment','hours','load','pv'} or type(row.get('segment')) is not int or not 1<=row['segment']<=48:
            raise ValueError('정전 구간 번호를 1~48번으로 지정해 주세요.')
        for field in ('hours','load','pv'):
            if field in row:
                label,_,low,high = NUMBERS[field]
                _check(row[field],label,0 if field=='load' else low,high)
    if 'pollutant' in fields and fields['pollutant'] not in FACTORS:
        raise ValueError('배출계수와 감축량에 사용할 같은 물질을 지정해 주세요.')
    if 'co_pollutants' in fields:
        names = [fields.get('pollutant'), *fields['co_pollutants']]
        if len(set(names))!=len(names) or any(name not in FACTORS for name in names):
            raise ValueError('공동 배출 물질의 종류를 확인해 주세요.')
    if 'hourly' in fields:
        windows = sorted(fields['hourly'],key=lambda row:row['start'])
        end = 0
        for row in windows:
            if not end <= row['start'] < row['end'] <= 1440:
                raise ValueError('같은 하루 안에서 겹치지 않는 시간대를 입력해 주세요. 자정을 넘으면 구간을 나눠 주세요.')
            end = row['end']
            for key in ('before','after'):
                _check(row[key],'시간대별 경유량(L)',0,1e7)


def fuel_factor(fields):
    pollutant = fields.get('pollutant')
    if pollutant and FACTORS[pollutant] in fields:
        return dict(pollutant=pollutant,g_per_l=fields[FACTORS[pollutant]],reference=False)
    if fields.get('site_only') or not fields.get('uncontrolled') or not fields.get('diesel'):
        return None
    if pollutant=='SOx':
        cap = fields.get('kr_diesel',False)
        ppm = fields.get('sulfur_ppm',KR_DIESEL_SULFUR_PPM if cap else None)
        density = fields.get('density',KR_DIESEL_DENSITY_KG_L if cap else None)
        if ppm is not None and density is not None:
            return dict(pollutant=pollutant,g_per_l=ppm*density*2/1000,reference=True,basis='sulfur',
                        ppm=ppm,density=density,ppm_cap=cap and 'sulfur_ppm' not in fields,
                        density_cap=cap and 'density' not in fields)
    if fields.get('eea') and 50<=fields.get('thermal_kw',0)<=50_000 and pollutant in EEA_G_GJ:
        published = EEA_G_GJ[pollutant]
        # The guide derives energy-based factors on a net calorific-value basis.
        return dict(pollutant=pollutant,g_per_l=published*DIESEL_LHV_MJ_L/1000,
                    reference=True,basis='eea',g_gj=published)
    if fields.get('ap42') and fields.get('engine_hp') and pollutant in FUELS:
        small = fields['engine_hp']<=600
        published = FUELS[pollutant][0 if small else 1]
        return dict(pollutant=pollutant,g_per_l=published*LB_MMBTU_TO_G_MJ*DIESEL_HHV_MJ_L,
                    reference=True,small=small,lb_mmbtu=published,
                    grade='D' if small else {'PM10':'E','NOx':'B','CO':'C'}[pollutant])
    return None


def _profile(fields):
    if segments:=fields.get('profile'):
        indexed = sorted(segments,key=lambda row:row['segment'])
        needed = {'hours','load','pv'} if fields.get('island') else {'hours','load'}
        if [row['segment'] for row in indexed]!=list(range(1,len(indexed)+1)) or any(not needed<=row.keys() for row in indexed):
            return None
        hours = fsum(row['hours'] for row in indexed)
        if hours>168 or not any(row['load']>0 for row in indexed):
            raise ValueError('정전의 필수 부하가 있는 구간을 포함하고 전체 기간은 168시간 이내로 입력해 주세요.')
        if 'hours' in fields and abs(fields['hours']-hours)>EPSILON:
            return None
        return indexed
    if {'hours','load'}<=fields.keys() and ('pv' in fields or fields.get('island') is False):
        return [dict(segment=1,hours=fields['hours'],load=fields['load'],pv=fields.get('pv',0))]
    return None


def ready_for_dispatch(fields):
    if 'island' not in fields:
        return ('island',),'정전 중 태양광·배터리가 독립운전을 할 수 있나요? 가능 여부나 평가 가정을 알려주세요.'
    segments = _profile(fields)
    if not segments:
        options = ('hours','load','pv') if fields['island'] else ('hours','load')
        needed = tuple(key for key in options if key not in fields)
        if fields.get('profile'):
            labels = '시간·필수 부하·태양광 출력' if fields['island'] else '시간과 필수 부하'
            return ('profile',),f'1번부터 연속된 정전 구간의 {labels}을 알려주세요. 시간 합은 목표시간에 맞춰 주세요.'
        return needed,', '.join(NUMBERS[key][0]+'('+NUMBERS[key][1]+')' for key in needed)+'을 알려주세요.'
    if not fields['island']:
        return (),''
    if fields.get('capacity')==0:
        return (), ''
    battery = tuple(key for key in ('capacity','inverter','initial','floor','eta') if key not in fields)
    if battery:
        return battery,'배터리 용량(kWh), 최대 방전 출력(kW), 시작·최저 충전율(%), 방전 효율(%) 중 비어 있는 조건을 알려주세요.'
    if fields['capacity']>0 and any(row['pv']>row['load'] for row in segments):
        charging = tuple(key for key in ('charge_kw','charge_eta') if key not in fields and (key!='charge_eta' or fields.get('charge_kw')!=0))
        if charging:
            return charging,'잉여 태양광으로 충전하려면 최대 충전 출력과 충전 효율을 알려주세요. 충전하지 않는 경우 최대 충전 출력은 0kW입니다.'
    return (),''


def dispatch(fields,*,hybrid=False):
    """Use PV first, then battery, then the retained diesel set. Resolve within-block depletion."""
    profile = _profile(fields)
    active = fields['island']
    capacity = fields['capacity'] if active else 0
    e = capacity*fields.get('initial',0)/100
    reserve = capacity*fields.get('floor',0)/100
    eff = fields.get('eta',100)/100
    fuel = fields['fuel'] if hybrid else 0
    burn = fields['burn'] if hybrid else 1
    generator = fields['generator'] if hybrid else 0
    elapsed = 0.0
    failed_at = None
    first_gap = None
    trace = []
    for segment in profile:
        h,load = segment['hours'],segment['load']
        solar = segment['pv'] if active else 0
        pv_load = min(solar,load)
        deficit = load-pv_load
        charge_eff = fields.get('charge_eta',100)/100
        charge = min(max(0,solar-load)*h,fields.get('charge_kw',0)*h,max(0,capacity-e)/charge_eff)
        start_energy = e
        e += charge*charge_eff
        battery_kw = min(deficit,fields['inverter'] if capacity else 0)
        available = max(0,e-reserve)*eff
        use_time = min(h,available/battery_kw) if battery_kw else 0
        delivered = battery_kw*use_time
        e = max(reserve,e-delivered/eff)
        diesel_used,unserved = 0.0,0.0
        for offset,span,need in ((0,use_time,deficit-battery_kw),(use_time,h-use_time,deficit)):
            if span<=EPSILON or need<=EPSILON:
                continue
            generator_kw = min(generator,need)
            generated = min(generator_kw*span,fuel/burn)
            fuel = max(0,fuel-generated*burn)
            diesel_used += generated
            gap = need*span-generated
            unserved += gap
            if gap>EPSILON and failed_at is None:
                until_fuel = generated/need if abs(generator_kw-need)<EPSILON else 0
                failed_at = elapsed+offset+until_fuel
                first_gap = dict(start=elapsed,offset=offset,until_fuel=until_fuel,available=available,battery_kw=battery_kw,
                                 required_kw=need,fuel_generation_kwh=generated)
        elapsed += h
        trace.append(dict(segment=segment['segment'],hours=h,demand=load*h,solar=pv_load*h,
                          charge=charge,curtailed=max(0,(solar-pv_load)*h-charge),start_storage=start_energy,
                          storage=e,battery=delivered,diesel=diesel_used,unserved=unserved))
    return dict(hours=elapsed,continuous=elapsed if failed_at is None else failed_at,first_shortage=failed_at,
                first_gap=first_gap,
                demand=fsum(row['demand'] for row in trace),battery=fsum(row['battery'] for row in trace),
                solar=fsum(row['solar'] for row in trace),unserved=fsum(row['unserved'] for row in trace),
                diesel=fsum(row['diesel'] for row in trace),fuel=fields['fuel']-fuel if hybrid else 0,rows=trace)
