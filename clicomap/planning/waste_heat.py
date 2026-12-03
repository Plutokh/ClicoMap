"""Match upstream waste heat to demand and value only the gas it can replace."""

from datetime import date, timedelta
from math import fsum, isfinite

from .field_costs import capital_recovery_factor


KIND = 'waste_heat'
WEEK = ('월요일','화요일','수요일','목요일','금요일','토요일','일요일')
BAEMI = '배미수영장 공개 정기휴관 일정 적용'
OPEN = '평가기간에 정기휴관 없음'
USABLE = '수요 시간과 온도 조건을 충족하는 열만 입력'
SURPLUS = '기존 발전·판매를 줄이지 않는 잉여열'
ANNUAL = '매년 같은 기간을 운영하고 나머지 기간의 편익은 0으로 가정'
INPUTS = {
    'daily_supply':('하루 공급 가능 폐열','MWh/일',0,1e6),
    'open_demand':('개관일 하루 열수요','MWh/일',0,1e6),
    'closed_demand':('휴관일 하루 유지 열수요','MWh/일',0,1e6),
    'loss':('기준 배관 열손실률','%',0,100),
    'alt_loss':('비교 배관 열손실률','%',0,100),
    'efficiency':('기존 LNG 보일러 열효율','%',0.01,100),
    'gas_price':('LNG 연료 사용단가','원/MWh',0,1e8),
    'heat_price':('수요처 인도열 판매단가','원/MWh',0,1e8),
    'fixed_cost':('평가기간 연계 고정운영비','원',0,1e12),
    'variable_cost':('인도열당 변동운영비','원/MWh',0,1e8),
    'opportunity_cost':('열원 송출당 기회비용','원/MWh',0,1e8),
    'capital':('폐열 연계 초기투자비','원',0,1e13),
    'life':('설비 평가수명','년',1,100),
    'discount':('실질 할인율','%',0,100),
    'nox':('기존 LNG NOx 배출계수','kg/MWh',0,1e5),
    'sox':('기존 LNG SOx 배출계수','kg/MWh',0,1e5),
    'pm25':('기존 LNG PM2.5 배출계수','kg/MWh',0,1e5),
    'co2':('기존 LNG CO2 배출계수','kg/MWh',0,1e5),
}
POLLUTANTS = dict(nox='NOx',sox='SOx',pm25='PM2.5',co2='CO2')
DATES = ('start','end')
PAIR = ('supply','demand')


def parse_day(value):
    try:
        return date.fromisoformat(value)
    except (ValueError,TypeError):
        raise ValueError('날짜를 실제 달력의 YYYY-MM-DD로 알려주세요.') from None


def _checked(value,lo,hi):
    return type(value) in (int,float) and isfinite(value) and lo<=value<=hi


def _dated_inputs(fields):
    start,end = (parse_day(fields[key]) if key in fields else None for key in DATES)
    if start and end and not 0<=(end-start).days<366:
        raise ValueError('같은 평가에서 시작일과 종료일의 순서를 확인하고 366일 이내 기간을 알려주세요.')
    observed = fields.get('observations',{})
    if observed:
        days = [(parse_day(day),values) for day,values in observed.items()]
        if not all(type(values) is dict and values and values.keys()<=set(PAIR) and
                   all(_checked(value,0,1e6) for value in values.values()) for _,values in days):
            raise ValueError('날짜별 열원 가용량과 수영장 열수요를 각각 MWh로 확인해 주세요.')
        if start and end:
            recorded = dict(days)
            calendar = (start+timedelta(days=offset) for offset in range((end-start).days+1))
            days = [(day,recorded.get(day,{})) for day in calendar]
        return 'metered',[(day,dict(values,status='사용자 제공 기록' if values else '계량값 미제공')) for day,values in sorted(days)
                          if (start is None or day>=start) and (end is None or day<=end)]
    if not (start and end and 'closed_weekdays' in fields):
        return 'schedule',[]
    closed = fields['closed_weekdays']
    if not isinstance(closed,list) or len(set(closed))!=len(closed) or any(type(day) is not int or not 0<=day<=6 for day in closed):
        raise ValueError('정기휴관 요일을 확인해 주세요.')
    dates_off = {parse_day(day) for day in fields.get('dates_off',[])}
    days = []
    for offset in range((end-start).days+1):
        day = start+timedelta(days=offset)
        inactive = day.weekday() in closed or day in dates_off
        demand_key = 'closed_demand' if inactive else 'open_demand'
        days.append((day,dict(status='휴관' if inactive else '개관',supply=fields.get('daily_supply'),demand=fields.get(demand_key))))
    return 'schedule',days


def _thermal(fields,rows,loss):
    retention = 1-loss/100
    pairs = {day:dict(raw,available=raw['supply']*retention,
                      usable=min(raw['supply']*retention,raw['demand'])) for day,raw in rows.items()}
    totals = dict(supply=fsum(row['supply'] for row in pairs.values()), demand=fsum(row['demand'] for row in pairs.values()),
                  available=fsum(row['available'] for row in pairs.values()), potential=fsum(row['usable'] for row in pairs.values()))
    totals['limited_days'] = sum(row['demand']<row['available'] for row in pairs.values())
    if fields.get('usable'):
        totals['delivery'] = totals['potential']
        totals['gas_heat'] = totals['demand']-totals['delivery']
        totals['sent'] = totals['delivery']/retention if retention else 0
        if 'efficiency' in fields:
            efficiency = fields['efficiency']/100
            totals.update(fuel_before=totals['demand']/efficiency,fuel_after=totals['gas_heat']/efficiency,
                          fuel_saved=totals['delivery']/efficiency)
    return pairs,totals


def _costs(fields,totals,complete_period):
    if 'delivery' not in totals:
        return
    if 'fuel_saved' in totals and 'gas_price' in fields:
        totals['gas_saving'] = totals['fuel_saved']*fields['gas_price']
    if 'heat_price' in fields:
        totals['sales'] = totals['delivery']*fields['heat_price']
    if {'sales','gas_saving'}<=totals.keys():
        totals['buyer_delta'] = totals['gas_saving']-totals['sales']
    if not complete_period:
        return
    if {'fixed_cost','variable_cost'}<=fields.keys() and ('opportunity_cost' in fields or fields.get('surplus')):
        totals['opex'] = fields['fixed_cost']+fields['variable_cost']*totals['delivery']+fields.get('opportunity_cost',0)*totals['sent']
        if 'gas_saving' in totals:
            totals['resource_saving'] = totals['gas_saving']-totals['opex']
        if 'sales' in totals:
            totals['supplier_delta'] = totals['sales']-totals['opex']
    if fields.get('repeat_annual') and 'resource_saving' in totals and {'capital','life','discount'}<=fields.keys():
        factor = capital_recovery_factor(fields['life'],fields['discount']/100)
        totals['annual_charge'] = fields['capital']*factor
        totals['annual_net'] = totals['resource_saving']-totals['annual_charge']


def assess(fields):
    for key,(label,unit,lo,hi) in INPUTS.items():
        if key in fields and (not _checked(fields[key],lo,hi) or key=='life' and fields[key]!=int(fields[key])):
            raise ValueError(f'{label}의 값과 단위({unit})를 확인해 주세요.')
    if fields.get('surplus') and fields.get('opportunity_cost',0)>0:
        raise ValueError('잉여열의 기회비용이 0인지, 다른 발전·판매 포기 비용을 적용할지 확인해 주세요.')
    source,rows = _dated_inputs(fields)
    days = [dict(date=day.isoformat(),**values) for day,values in rows]
    paired = {row['date']:row for row in days if all(row.get(key) is not None for key in PAIR)}
    expected = len(days)
    if source=='metered' and all(key in fields for key in DATES):
        expected = (parse_day(fields['end'])-parse_day(fields['start'])).days+1
    complete = len(paired)==expected and expected>0 and all(key in fields for key in DATES)
    work = dict(source=source,days=days,expected=expected,paired=len(paired),complete=complete)
    if paired:
        work['paired_supply'] = fsum(row['supply'] for row in paired.values())
        work['paired_demand'] = fsum(row['demand'] for row in paired.values())
    if not paired or 'loss' not in fields:
        return work
    for row in days:
        if row['date'] in paired:
            row.update(used_in_comparison=True)
    for name,key in (('base','loss'),('alt','alt_loss')):
        if key not in fields:
            continue
        series,totals = _thermal(fields,paired,fields[key])
        _costs(fields,totals,work['complete'])
        if 'fuel_saved' in totals:
            totals['gas_emissions'] = {label:totals['fuel_saved']*fields[pollutant]
                                      for pollutant,label in POLLUTANTS.items() if pollutant in fields}
        for row in days:
            if match:=series.get(row['date']):
                row[name+'_potential'] = match['usable']
                if 'delivery' in totals:
                    row[name+'_delivery'] = match['usable']
        work[name] = totals
    if 'alt' in work:
        work['changes'] = {key:work['alt'][key]-work['base'][key] for key in ('potential','fuel_saved','sales','annual_net')
                           if key in work['base'] and key in work['alt']}
    return work


def missing(fields,work):
    focus = fields['focus']
    if focus=='ledger':
        return [],None,[]
    keys,choices = [],[]
    if not fields.get('observations'):
        keys.extend(key for key in (*DATES,'daily_supply','closed_weekdays') if key not in fields)
        statuses = {row['status'] for row in work['days']}
        if not statuses or '개관' in statuses:
            keys.extend(key for key in ('open_demand',) if key not in fields)
        if '휴관' in statuses and 'closed_demand' not in fields:
            keys.append('closed_demand')
        if 'closed_weekdays' not in fields:
            choices.append(OPEN)
            if fields.get('place',{}).get('name')=='충청남도 아산시':
                choices.append(BAEMI)
    else:
        if focus in ('operating','investment'):
            keys.extend(key for key in DATES if key not in fields)
        if not work['paired'] or (focus in ('operating','investment') and all(key in fields for key in DATES) and not work['complete']):
            keys.append('observations')
    if 'loss' not in fields:
        keys.append('loss')
    if 'usable' not in fields or not fields['usable']:
        keys.append('usable')
        choices.append(USABLE)
    if 'efficiency' not in fields:
        keys.append('efficiency')
    keys.extend(key for key in fields.get('requested_pollutants',[]) if key not in fields)
    if focus in ('finance','operating','investment'):
        keys.extend(key for key in ('gas_price','heat_price') if key not in fields and (key!='heat_price' or focus=='finance'))
    if focus in ('operating','investment'):
        keys.extend(key for key in ('fixed_cost','variable_cost') if key not in fields)
        if not fields.get('surplus') and 'opportunity_cost' not in fields:
            keys.append('opportunity_cost')
            choices.append(SURPLUS)
    if focus=='investment':
        keys.extend(key for key in ('capital','life','discount') if key not in fields)
        if not fields.get('repeat_annual'):
            keys.append('repeat_annual')
            choices.append(ANNUAL)
    labels = dict(start='평가 시작일',end='평가 종료일',closed_weekdays='정기휴관 요일',usable='열 공급 온도·시간 일치 여부',
                  observations='날짜와 같은 날의 공급 가능 폐열·수영장 열수요',repeat_annual='연간 반복 조건')
    if not keys:
        return [],None,[]
    detail = [labels[key] if key in labels else f'{INPUTS[key][0]} ({INPUTS[key][1]})' for key in keys]
    prompt = '확인할 입력은 '+', '.join(detail)+'입니다.'
    if 'closed_demand' in keys:
        prompt += ' 휴관일에도 수온 유지가 필요하면 그 열량을 알려주세요.'
    return keys,prompt,choices
