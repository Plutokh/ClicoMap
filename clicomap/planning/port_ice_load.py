"""Compare supply alternatives on the same physical ice and handling load."""

from math import isfinite


PLANS = {'equipment':'장비 교체안', 'grid':'전력 보강안'}
ICE_RANGES = {'flake':(50,60), 'tube':(40,50), 'block':(40,50)}
PEAK_SOURCES = {'meter':'성수기 월 계량값으로 계산','components':'성수기 제빙량과 원단위로 계산'}
PEAK_COMPONENTS = ('ice_tonnes','other_energy','ice_rate')
SPECS = {
    'peak_energy':('성수기 월 공통 전력량','kWh/월'),
    'quiet_energy':('비수기 월 공통 전력량','kWh/월'),
    'ice_tonnes':('성수기 월 얼음 생산량','톤/월'),
    'other_energy':('성수기 월 제빙 외 전력량','kWh/월'),
    'ice_rate':('제빙 단일 원단위','kWh/톤'),
    'demand':('공통 동시 최대 부하','kW'),
    'peak_price':('성수기 전력량 단가','원/kWh'),
    'quiet_price':('비수기 전력량 단가','원/kWh'),
    'fuel_rate':('발전 경유 사용 원단위','L/kWh'),
    'fuel_price':('경유 단가','원/L'),
    'years':('평가기간','년'),
    'project_capital':('대상 투자비','원'),
    'user_share':('항만 사용자 분담률','%'),
    'city_share':('지자체 분담률','%'),
    'grant_share':('국비 분담률','%'),
}
PLAN_FIELDS = {
    'share':('계통 공급 비중','%'),
    'grid_demand':('계통 동시 최대 부하','kW'),
    'capacity':('계통 가용전력','kW'),
    'diesel_capacity':('디젤 가용전력','kW'),
    'monthly_base':('월 기본료','원/월'),
    'idle_om':('비수기 월 유지비','원/월'),
    'annual_om':('기타 연간 운영비','원/년'),
    'capital':('투자비','원'),
}
SPECS.update({f'{plan}_{key}':(f'{label} {name}',unit) for plan,label in PLANS.items()
              for key,(name,unit) in PLAN_FIELDS.items()})


def _month_window(start, end):
    if any(month is not None and month not in range(1,13) for month in (start,end)):
        raise ValueError('성수기 시작·종료 월은 1~12월입니다.')
    if start is None or end is None:
        return []
    return [(start + i - 1) % 12 + 1 for i in range((end-start) % 12 + 1)]


def peak_source(fields):
    return fields.get('peak_basis','meter' if 'peak_energy' in fields else 'components')


def assess(fields):
    for key,(label,unit) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        if not isfinite(value) or value<0 or unit=='%' and value>100:
            raise ValueError(f'{label}의 값을 확인해 주세요.')
    years = fields.get('years')
    if years is not None and (years < 1 or years != int(years)):
        raise ValueError('평가기간을 1년 이상의 정수 연도로 알려주세요.')
    months = _month_window(fields.get('start'),fields.get('end'))
    peak_months = len(months)
    quiet_months = 12-peak_months if months else None

    proxy = ICE_RANGES.get(fields.get('ice_type'))
    ice_t, non_ice, chosen_rate = (fields.get(key) for key in ('ice_tonnes','other_energy','ice_rate'))
    source = peak_source(fields)
    if source not in PEAK_SOURCES:
        raise ValueError('성수기 월 사용량을 계량값 또는 제빙량과 원단위 중 어느 조건으로 계산할지 알려주세요.')
    peak = fields.get('peak_energy') if source=='meter' else None
    using_components = source=='components' and ice_t is not None and non_ice is not None
    proxy_energy = [ice_t*rate+non_ice for rate in proxy] if proxy and using_components else None
    if using_components and (chosen_rate is not None or ice_t==0):
        peak = ice_t*(chosen_rate or 0)+non_ice
    quiet = fields.get('quiet_energy') if quiet_months != 0 else 0
    if months and peak is not None and quiet is not None:
        annual = peak * peak_months + quiet * quiet_months
    else:
        annual = None

    common_kw = fields.get('demand')
    biggest_month = max((value for value in (peak,quiet) if value is not None),default=0)
    hours_bound = 31*24
    if common_kw is not None and biggest_month>common_kw*hours_bound+1e-7:
        raise ValueError('월 공통 전력량이 최대부하로 31일 내내 가동할 때보다 큽니다. kWh와 kW를 확인해 주세요.')
    plans = {}
    for plan in PLANS:
        inputs = {key:fields.get(f'{plan}_{key}') for key in PLAN_FIELDS}
        share = inputs['share']/100 if inputs['share'] is not None else None
        level = inputs['grid_demand']
        if common_kw is not None and share in (0,1):
            implied = common_kw*share
            if level is not None and abs(level-implied)>1e-7:
                raise ValueError(f'{PLANS[plan]}의 최대부하와 0% 또는 100% 공급 비중을 확인해 주세요.')
            level = implied
        if common_kw is not None and level is not None and level > common_kw:
            raise ValueError(f'{PLANS[plan]}의 계통 최대부하가 공통 동시 최대부하보다 큽니다.')
        diesel_kw = common_kw-level if common_kw is not None and level is not None else None
        grid_margin = (inputs['capacity']-level if inputs['capacity'] is not None and level is not None else
                       0 if level==0 else None)
        diesel_margin = (inputs['diesel_capacity']-diesel_kw if inputs['diesel_capacity'] is not None and diesel_kw is not None else
                         0 if diesel_kw==0 else None)
        margins = (grid_margin,diesel_margin)
        capacity_ok = False if any(value is not None and value<0 for value in margins) else True if None not in margins else None
        annual_grid = annual*share if annual is not None and share is not None else None
        annual_diesel = annual*(1-share) if annual is not None and share is not None else None
        if share is not None and capacity_ok is not False:
            # A source may serve different hours, so check the energy bound separately.
            for key,fraction in (('capacity',share),('diesel_capacity',1-share)):
                if not biggest_month*fraction:
                    continue
                available = inputs[key]
                if available is None:
                    capacity_ok = None
                elif biggest_month*fraction>available*hours_bound+1e-7:
                    capacity_ok = False
                    break
        fuel = (0 if annual_diesel==0 else annual_diesel*fields['fuel_rate']
                if annual_diesel is not None and 'fuel_rate' in fields else None)
        fuel_cost = 0 if fuel==0 else fuel*fields['fuel_price'] if fuel is not None and 'fuel_price' in fields else None
        electricity = None
        if annual_grid is not None:
            peak_grid, quiet_grid = peak*peak_months*share,quiet*quiet_months*share
            if (peak_grid==0 or 'peak_price' in fields) and (quiet_grid==0 or 'quiet_price' in fields):
                electricity = peak_grid*fields.get('peak_price',0) + quiet_grid*fields.get('quiet_price',0)
        base = None if inputs['monthly_base'] is None else inputs['monthly_base']*12
        idle = (0 if quiet_months==0 else quiet_months*inputs['idle_om']
                if quiet_months is not None and inputs['idle_om'] is not None else None)
        quiet_fixed = (0 if quiet_months==0 else quiet_months*inputs['monthly_base']+idle
                       if base is not None and idle is not None else None)
        costs = (electricity,fuel_cost,base,idle,inputs['annual_om'])
        annual_cost = sum(costs) if None not in costs else None
        idle_pct = idle/(annual_cost-idle)*100 if annual_cost is not None and annual_cost>idle else None
        total = inputs['capital']+years*annual_cost if years and inputs['capital'] is not None and annual_cost is not None else None
        plans[plan] = dict(grid_kw=level,diesel_kw=diesel_kw,grid_margin=grid_margin,diesel_margin=diesel_margin,
                           capacity_ok=capacity_ok,grid_kwh=annual_grid,diesel_kwh=annual_diesel,fuel=fuel,
                           electricity=electricity,fuel_cost=fuel_cost,base=base,idle=idle,quiet_fixed=quiet_fixed,
                           annual_cost=annual_cost,idle_pct=idle_pct,total=total)

    shares = {key:fields[key] for key in ('user_share','city_share','grant_share') if key in fields}
    sum_share = sum(shares.values())
    if sum_share > 100+1e-7:
        raise ValueError('항만 사용자·지자체·국비 분담률의 합계가 100%를 넘습니다.')
    fund_plan = fields.get('fund_plan')
    capital = fields.get(f'{fund_plan}_capital') if fund_plan in PLANS else fields.get('project_capital')
    unassigned = None if not shares or capital is None else capital*max(0,100-sum_share)/100
    funding = dict(capital=capital,split={key:capital*value/100 for key,value in shares.items()} if capital is not None else {},
                   unassigned=unassigned)
    return dict(months=months,peak_months=peak_months,quiet_months=quiet_months,peak=peak,quiet=quiet,annual=annual,
                proxy_energy=proxy_energy,plans=plans,funding=funding)


def missing(fields,work):
    mode = fields['mode']
    if mode in ('evidence','public'):
        return (), ''
    if mode=='funding':
        if work['funding']['capital'] is None:
            plan = fields.get('fund_plan')
            return ((f'{plan}_capital' if plan in PLANS else 'project_capital'),), '분담할 대상 투자비는 얼마인가요?'
        absent = tuple(key for key in ('user_share','city_share') if key not in fields)
        return (absent,'항만 사용자와 지자체의 분담률을 알려주세요.') if absent else ((), '')
    if not work['months']:
        absent = tuple(key for key in ('start','end') if key not in fields)
        if len(absent)==1:
            return absent, '성수기는 몇 월에 시작하나요?' if absent==('start',) else '성수기는 몇 월에 끝나나요?'
        return absent, '성수기가 몇 월부터 몇 월까지인가요?'
    if mode=='idle_cost':
        for plan,label in PLANS.items():
            items = tuple(f'{plan}_{key}' for key in ('monthly_base','idle_om') if f'{plan}_{key}' not in fields)
            if items and work['quiet_months']:
                return items,f'{label}에서 비수기에도 청구되는 월 기본료와 월 유지비를 각각 알려주세요.'
        return (), ''
    if work['peak'] is None:
        if fields.get('peak_basis')=='components':
            absent = tuple(key for key in PEAK_COMPONENTS if key not in fields and
                           (key!='ice_rate' or fields.get('ice_tonnes')!=0))
            needed = ' · '.join(SPECS[key][0] for key in absent)
            return absent, f'원단위로 계산할 때 필요한 값은 {needed}입니다. 아는 값부터 단위와 함께 알려주세요.'
        if work['proxy_energy']:
            return ('peak_energy','ice_rate'), '공통 부하의 성수기 월 계량값이나, 참고 범위 안에서 적용할 제빙 단일 원단위를 알려주세요.'
        return ('peak_energy',), '같은 얼음 생산량·하역·냉장에 필요한 성수기 월 공통 전력량은 몇 kWh인가요?'
    if work['quiet'] is None:
        return ('quiet_energy',), '비수기 월 공통 전력량은 몇 kWh인가요? 하역이 없어도 냉장 등 유지 부하를 확인해 주세요.'
    if 'demand' not in fields:
        return ('demand',), '같은 시간대에 작동할 때 공통 동시 최대 부하는 몇 kW인가요?'
    for plan,label in PLANS.items():
        calc = work['plans'][plan]
        if calc['capacity_ok'] is False:
            continue
        share = fields.get(f'{plan}_share')
        if share is None:
            return (f'{plan}_share',), f'{label}에서 공통 사용량의 몇 %를 계통으로 공급하나요?'
        if calc['grid_kw'] is None:
            return (f'{plan}_grid_demand',), f'{label}에서 공통 최대부하 시점에 계통이 담당하는 전력은 몇 kW인가요?'
        other = (
            ('diesel_capacity',calc['diesel_kw']>0 or share<100,'디젤 가용전력'),
            ('capacity',calc['grid_kw']>0 or share>0,'계통 가용전력'),
            ('monthly_base',True,'월 기본료'),('idle_om',bool(work['quiet_months']),'비수기 월 유지비'),
            ('annual_om',True,'비수기 유지비를 제외한 기타 연간 운영비'),('capital',True,'초기 투자비'),
        )
        for key,used,name in other:
            if used and f'{plan}_{key}' not in fields:
                return (f'{plan}_{key}',), f'{label}의 {name}를 알려주세요.'
        for key,value,name in (('peak_price',work['peak']*share,'성수기 전력량 단가'),
                               ('quiet_price',work['quiet']*share,'비수기 전력량 단가'),
                               ('fuel_rate',calc['diesel_kwh'],'발전 경유 사용 원단위'),('fuel_price',calc['fuel'],'경유 단가')):
            if value and key not in fields:
                return (key,), f'{name}를 알려주세요.'
    if not fields.get('years') and any(plan['capacity_ok'] for plan in work['plans'].values()):
        return ('years',), '초기비와 반복 운영비를 합산할 평가기간은 몇 년인가요?'
    return (), ''
