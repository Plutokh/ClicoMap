"""Evaluate matched-calendar shuttle schedules and separate validation observations."""

from calendar import monthrange
from datetime import date
from math import isfinite


KIND = 'tourist_shuttle'
ARMS = {'free':'주말 무료', 'paid':'매일 유료', 'pause':'성수기 유료'}
PARKING = {'target_before':'대상 주차장 시행 전 입차','target_after':'대상 주차장 시행 후 입차',
           'control_before':'대조 주차장 시행 전 입차','control_after':'대조 주차장 시행 후 입차'}
FIELDS = {
    'place':('대상 지역',''), 'year':('평가연도','년'), 'peak':('성수기 월 범위',''),
    'seats':('실제 승객 정원','명'), 'runs':('하루 편도 운행','회'),
    'free_peak':('무료안 성수기 하루 수요','인통행'), 'paid_peak':('유료안 성수기 하루 수요','인통행'),
    'off':('비수기 수요 비율','%'), 'car_share':('탑승 중 승용차 대체 비중','%'),
    'occupancy':('승용차 평균 탑승','명/대'), 'car_km':('대체 차량통행당 회피 거리','km'),
    'species':('직접 배기관 물질',''), 'factor':('승용차 직접 배기관 배출계수','g/km'),
    'run_km':('셔틀 편도 운행거리','km'), 'bus_factor':('셔틀 직접 배기관 배출계수','g/km'),
    'free_fixed':('무료안 연 고정비','원'), 'paid_fixed':('유료안 연 고정비','원'),
    'free_day':('무료안 운행일당 변동비','원'), 'paid_day':('유료안 운행일당 변동비','원'),
    'fare':('유료안 실수취 평균 운임','원'), 'budget':('예산 한도','원'),
    'survey_total':('유효 탑승 조사','인통행'), 'survey_car':('조사 중 승용차 대체','인통행'),
    **{key:(name,'대') for key,name in PARKING.items()},
}
INTEGER = {'year','seats','runs','survey_total','survey_car',*PARKING}


def validate(key,value):
    lower,upper={'year':(2000,2199),'seats':(1,150),'runs':(1,500),'off':(0,100),
                 'car_share':(0,100),'occupancy':(1,15),'survey_total':(1,10**8)}.get(key,(0,10**12))
    if (type(value) not in (int,float) or not isfinite(value) or not lower<=value<=upper
            or key in INTEGER and value!=int(value)):
        raise ValueError(FIELDS[key][0]+'의 값과 단위를 확인해 주세요.')


def monthly_schedule(year, peak_months=(), reference_days=()):
    """Count eligible dates from the calendar, never from observed visitor counts."""
    reference = set(reference_days)
    months = []
    for month in range(1,13):
        counts = dict(peak_weekends=0,other_weekends=0,peak_days=0,other_days=0)
        for day in range(1,monthrange(year,month)[1]+1):
            current=date(year,month,day)
            peak = current in reference if reference else month in peak_months
            prefix = 'peak' if peak else 'other'
            counts[prefix+'_days']+=1
            counts[prefix+'_weekends']+=int(current.weekday()>=5)
        months.append(dict(month=f'{year}-{month:02}',**counts))
    return months


def _arm(fields,schedule,key):
    base='free' if key=='free' else 'paid'
    suffix='weekends' if key=='free' else 'days'
    seats,runs,peak,off=(fields.get(name) for name in ('seats','runs',base+'_peak','off'))
    switch,occupancy,car_km,factor=(fields.get(name) for name in ('car_share','occupancy','car_km','factor'))
    fixed,variable=(fields.get(base+'_'+name) for name in ('fixed','day'))
    rate=0 if base=='free' else fields.get('fare')
    capacity=seats*runs if None not in (seats,runs) else None
    if fields.get('electric'):
        shuttle_g_per_day=0
    else:
        activity=(runs,fields.get('run_km'),fields.get('bus_factor'))
        shuttle_g_per_day=activity[0]*activity[1]*activity[2] if None not in activity else None
    rows=[]
    for window in schedule:
        peak_days=window['peak_'+suffix]
        off_days=0 if key=='pause' else window['other_'+suffix]
        days=peak_days+off_days
        def riders(count,demand):
            if not count:
                return 0
            return min(demand,capacity)*count if None not in (demand,capacity) else None

        high=riders(peak_days,peak)
        low=riders(off_days,peak*off/100 if None not in (peak,off) else None)
        boarding=high+low if None not in (high,low) else None
        displaced=boarding*switch/100/occupancy*car_km if None not in (boarding,switch,occupancy,car_km) else None
        saved=(displaced*factor-days*shuttle_g_per_day)/1000 if (
            fields.get('species') and None not in (displaced,factor,shuttle_g_per_day)) else None
        if not days:
            displaced=saved=0 if fields.get('species') else None
        rows.append(dict(month=window['month'],days=days,peak_days=peak_days,off_days=off_days,
                         boarding=boarding,car_vkt=displaced,saved=saved))
    totals={name:sum(r[name] for r in rows) if all(r[name] is not None for r in rows) else None
            for name in ('days','peak_days','off_days','boarding','car_vkt','saved')}
    days,board=totals['days'],totals['boarding']
    gross=fixed+days*variable if None not in (fixed,variable) else None
    revenue=0 if rate==0 else round(board*rate) if None not in (board,rate) else None
    net=gross-revenue if None not in (gross,revenue) else None
    return dict(**totals, capacity=capacity, gross=gross,revenue=revenue,net=net,rows=rows,
                gross_fixed=fixed,day_cost=variable,peak_demand=peak,off_pct=off,rate=rate,
                shuttle_g_per_day=shuttle_g_per_day)


def evaluate(fields, schedule=()):
    """Return independent partial calculations and the missing input groups."""
    for key in fields.keys() & FIELDS.keys() - {'place','species','peak'}:
        validate(key,fields[key])
    if not fields.get('place'):
        return {}, ('place',)
    if not fields.get('year') or not schedule:
        return {}, tuple(key for key, absent in (('year',not fields.get('year')),('peak',not schedule)) if absent)
    if fields.get('electric') and fields.get('bus_factor',0)>0:
        raise ValueError('순수 전기 셔틀의 배기관은 0입니다. 입력한 양의 계수가 발전·비배기관인지 확인해 주세요.')
    required=['seats','runs','free_peak','paid_peak']
    if any(row['other_days'] for row in schedule):
        required.append('off')
    required.extend(('car_share','occupancy','car_km','species','factor'))
    if not fields.get('electric'):
        required.extend(('run_km','bus_factor'))
    required.extend(('free_fixed','free_day','paid_fixed','paid_day','fare'))
    arms={key:_arm(fields,schedule,key) for key in ARMS if key!='pause' or fields.get('pause')}
    return arms,tuple(key for key in required if key not in fields)


def survey(fields):
    for key in ('survey_total','survey_car',*PARKING):
        if key in fields:
            validate(key,fields[key])
    total,car=(fields.get(key) for key in ('survey_total','survey_car'))
    share=None
    if None not in (total,car):
        if car>total:
            raise ValueError('승용차 대체 조사 건수는 유효 조사 건수 이하여야 합니다.')
        share=100*car/total
    counts=[fields.get(key) for key in PARKING]
    parking=None
    if fields.get('matched') and None not in counts:
        before,after,control_before,control_after=counts
        parking=(before-after)-(control_before-control_after)
    missing=[key for key in ('survey_total','survey_car') if key not in fields]
    if any(key in fields for key in PARKING):
        missing.extend(key for key in PARKING if key not in fields)
        if not fields.get('matched'):
            missing.append('matched')
    return share,parking,tuple(missing)
