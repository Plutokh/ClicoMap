"""Match weekend furnace trials to Korean civil time and separate emission scopes."""

from datetime import date, datetime, timedelta
from math import fsum, isfinite


KIND = 'furnace_trial'
WEEKDAYS = {'토요일만 시험': [5], '일요일만 시험': [6], '토·일 모두 시험': [5,6]}
EXCLUSIONS = {'두 안 모두 제외': 'both', '전기로 시험만 제외': 'electric'}
OFF_DAYS = {'시험하지 않는 날은 기존 연료로 가동': 'fuel',
            '시험하지 않는 날은 전기로 안에서 미가동': 'idle',
            '전기로 시험일만 두 안의 공통 비교일로 사용': 'shared'}
GRID_MODES = {'시간대 대표 계수 입력': 'hour_profile', '날짜·시간별 계수 입력': 'dated',
              '기간 공통 계수로 비교': 'uniform'}
SPECIES = ('NOx','SO2','PM2.5','PM10','CO','CO2')
INPUTS = {
    'year':('평가연도','년',1900,2100),
    'load_kw':('시험 중 평균 추가 소비전력','kW',0,1e7),
    'energy_day':('전기로 가동일당 추가 전력량','kWh/일',0,1e9),
    'fuel_direct':('기존 연료안 일당 굴뚝 배출량','kg/일',0,1e9),
    'electric_direct':('전기로 일당 굴뚝 배출량','kg/일',0,1e9),
    'uniform_factor':('기간 공통 소비단 전력 배출계수','g/kWh',0,1e6),
}


def calendar(fields):
    if not {'year','weekdays','interval'}<=fields.keys():
        return {}
    interval = fields['interval']
    if interval==2 and 'anchor' not in fields:
        return {}
    exclusions = fields.get('excluded_months',())
    scope,off = fields.get('exclusion_scope'),fields.get('off_action')
    if exclusions and not scope:
        return {}
    if (interval==2 or exclusions and scope=='electric') and not off:
        return {}
    year,weekdays = int(fields['year']),fields['weekdays']
    first,last = date(year,1,1),date(year,12,31)
    anchor = date.fromisoformat(fields['anchor']) if interval==2 else None
    if anchor:
        anchor -= timedelta(days=anchor.weekday()-5)
    months = {f'{month:02d}':dict(fuel_dates=[],electric_dates=[],fallback_dates=[]) for month in range(1,13)}
    for elapsed in range((last-first).days+1):
        day = first+timedelta(days=elapsed)
        if day.weekday() not in weekdays or day.month in exclusions and scope=='both':
            continue
        week = day-timedelta(days=day.weekday()-5)
        started = not fields.get('anchor_start') or interval!=2 or day.isoformat()>=fields['anchor']
        trial = (anchor is None or (week-anchor).days % 14==0) and started and day.month not in exclusions
        row = months[f'{day.month:02d}']
        if trial or off!='shared':
            row['fuel_dates'].append(day.isoformat())
        if trial:
            row['electric_dates'].append(day.isoformat())
        elif off=='fuel':
            row['fallback_dates'].append(day.isoformat())
    return months


def grid_month(dates,fields):
    """Return attributable grid mass only when every used hour has a factor."""
    if not dates:
        return dict(kg=0,energy=0,matched=0,total=0,missing=[],first_slots=[])
    window = fields.get('window')
    power = fields.get('load_kw')
    day_energy = fields.get('energy_day')
    if power is not None and window:
        day_energy = power*(window[1]-window[0])/60
    energy = day_energy*len(dates) if day_energy is not None else None
    mode = fields.get('grid_mode')
    work = dict(energy=energy)
    if window:
        first,last = window
        hours = list(range(first//60,(last-1)//60+1))
        stamps = [(day,hour) for day in dates for hour in hours]
        work['first_slots'] = [f'{day} {hour:02d}:00' for day,hour in stamps[:3]]
        work['total'] = len(stamps)
    if energy==0:
        return dict(work,kg=0)
    if mode=='uniform' and 'uniform_factor' in fields and energy is not None:
        return dict(work,kg=energy*fields['uniform_factor']/1000)
    if mode not in ('hour_profile','dated') or not window:
        return work
    factors = fields.get(mode,{})
    if not fields.get('uniform_load') or day_energy is None:
        return work
    if power is None:
        power = day_energy*60/(last-first)
    masses = []
    missing = []
    for day,hour in stamps:
        stamp = f'{day} {hour:02d}:00'
        key = stamp if mode=='dated' else str(hour)
        if key not in factors:
            missing.append(stamp)
            continue
        fraction = (min(last,(hour+1)*60)-max(first,hour*60))/60
        kwh = power*fraction
        if 'sample' not in work:
            work['sample'] = dict(stamp=stamp,kwh=kwh,factor=factors[key])
        masses.append(kwh*factors[key]/1000)
    work.update(matched=len(masses),missing=missing[:3])
    if not missing:
        work['kg'] = fsum(masses)
    return work


def assess(fields):
    for key,(label,_,low,high) in INPUTS.items():
        if key not in fields:
            continue
        value = fields[key]
        if type(value) not in (int,float) or not isfinite(value) or not low<=value<=high or key=='year' and int(value)!=value:
            raise ValueError(f'{label}의 값과 단위를 확인해 주세요.')
    if fields.get('weekdays') not in (None,*WEEKDAYS.values()) or fields.get('interval') not in (None,1,2):
        raise ValueError('시험 요일과 반복 주기를 확인해 주세요.')
    if (anchor:=fields.get('anchor')) and date.fromisoformat(anchor).weekday()<5:
        raise ValueError('격주 기준 시험일은 실제 선택한 주말의 토요일이나 일요일 날짜로 알려주세요.')
    if (window:=fields.get('window')) and not 0<=window[0]<window[1]<=1440:
        raise ValueError('시험 시작·종료 시각은 같은 날의 한국시간으로 알려주세요.')
    if any(type(month) is not int or not 1<=month<=12 for month in fields.get('excluded_months',())):
        raise ValueError('제외할 달은 1~12월입니다.')
    if fields.get('species') not in (None,*SPECIES):
        raise ValueError('굴뚝과 전력 계수에 같은 대상 물질을 지정해 주세요.')
    for mode in ('hour_profile','dated'):
        for key,value in fields.get(mode,{}).items():
            if mode=='hour_profile' and (not key.isdigit() or not 0<=int(key)<24):
                raise ValueError('시간대는 한국시간 00~23시로 알려주세요.')
            if mode=='dated':
                stamp = datetime.fromisoformat(key)
                if stamp.minute or stamp.second or stamp.microsecond or stamp.tzinfo:
                    raise ValueError('날짜별 계수는 한국시간 정시 단위로 알려주세요.')
            if type(value) not in (int,float) or not isfinite(value) or not 0<=value<=1e6:
                raise ValueError('소비단 전력 배출계수의 값을 확인해 주세요.')
    months = calendar(fields)
    pollutants = bool(fields.get('species'))
    fuel_rate = fields.get('fuel_direct') if pollutants else None
    electric_rate = fields.get('electric_direct') if pollutants else None
    for month,row in months.items():
        n,m,f = map(len,(row['fuel_dates'],row['electric_dates'],row['fallback_dates']))
        row.update(grid=grid_month(row['electric_dates'],fields),baseline=n,trials=m,fallback=f)
        if not n or fuel_rate is not None:
            row['baseline_direct'] = n*(fuel_rate or 0)
        if (not f or fuel_rate is not None) and (not m or electric_rate is not None):
            row['alternative_direct'] = f*(fuel_rate or 0)+m*(electric_rate or 0)
        if pollutants and row.get('grid',{}).get('kg') is not None and 'alternative_direct' in row:
            row['alternative_total'] = row['alternative_direct']+row['grid']['kg']
        if 'baseline_direct' in row and 'alternative_total' in row:
            row['difference'] = row['alternative_total']-row['baseline_direct']
    return {'months':months}


def missing(fields,work):
    if fields.get('guide_only') and not fields.get('year'):
        return [],None,[]
    for key,prompt,choices in (
            ('year','몇 년의 토·일 달력으로 비교할까요?',()),
            ('weekdays','주말 중 토요일, 일요일, 두 날 모두 중 언제 시험하나요?',WEEKDAYS),
            ('interval','매주 시험하나요, 격주 시험하나요?',('매주 시험','격주 시험'))):
        if key not in fields:
            return [key],prompt,list(choices)
    if fields['interval']==2 and not fields.get('anchor'):
        return ['anchor'],'격주 날짜를 정할 기준 시험 주말 하나를 알려주세요. 토요일이나 일요일의 실제 날짜가 필요합니다.',[]
    if fields.get('excluded_months') and not fields.get('exclusion_scope'):
        return ['exclusion_scope'],'해당 달에는 연료안과 전기로안 모두 쉬나요, 전기로 시험만 빼나요?',list(EXCLUSIONS)
    if (fields['interval']==2 or fields.get('excluded_months') and fields.get('exclusion_scope')=='electric') and not fields.get('off_action'):
        return ['off_action'],'전기로 시험이 없는 날은 기존 연료로 이어서 가동하나요? 두 안의 비교일을 같게 맞출 수도 있습니다.',list(OFF_DAYS)
    if fields.get('guide_only'):
        return [],None,[]
    trials = any(row['trials'] for row in work['months'].values())
    baseline = any(row['baseline'] for row in work['months'].values())
    if not (trials or baseline):
        return [],None,[]
    keys = [key for key,needed in (('species',True),('fuel_direct',baseline),('electric_direct',trials))
            if needed and key not in fields]
    if not trials:
        return keys,'가동일의 계산에 필요한 물질과 기존 연료안 일당 굴뚝 배출량(kg/일)을 확인해 주세요.' if keys else None,[]
    if 'energy_day' not in fields and 'load_kw' not in fields:
        keys.append('energy_day')
    if not fields.get('window') and ('load_kw' in fields or fields.get('grid_mode') in ('hour_profile','dated')):
        keys.append('window')
    if not fields.get('grid_mode'):
        keys.append('grid_mode')
    if fields.get('grid_mode')=='uniform' and 'uniform_factor' not in fields:
        keys.append('uniform_factor')
    if fields.get('grid_mode') in ('hour_profile','dated'):
        if ('energy_day' in fields or 'load_kw' in fields) and fields.get('window') and not fields.get('uniform_load'):
            return ['uniform_load',*keys],'시간대별 계수를 쓰려면 전력량의 시각 분포가 필요합니다. 시험시간 동안 평균 전력이 일정하다고 가정할까요?', ['일 전력량을 시험시간에 균등 배분']
        if any(row['grid'].get('missing') for row in work['months'].values()):
            keys.append(fields['grid_mode'])
    if not keys:
        return [],None,[]
    labels = {'species':'배출물질','window':'시험 시작·종료 시각(KST)','grid_mode':'계수의 기간·시간 범위',
              'hour_profile':'누락된 시간대 계수','dated':'누락된 날짜·시간 계수'}
    names = ', '.join(labels[key] if key in labels else INPUTS[key][0]+' ('+INPUTS[key][1]+')' for key in keys)
    return keys,'배출 비교에 필요한 입력은 '+names+'입니다.',list(GRID_MODES) if 'grid_mode' in keys else []
