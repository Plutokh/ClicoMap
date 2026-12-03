"""Distinguish planned, hauled, accepted, and treated municipal waste."""

from decimal import Decimal, ROUND_CEILING
from math import isfinite


KIND = 'waste_diversion'
PLAN_ALL = '계획량을 전량 인수·처리하는 시나리오'
MATCHED = '반출·반입·처리 기록은 같은 반출 건과 기간'
SAME_SERVICE = '관내 기준안은 같은 물량을 소각'
COST_SCOPE = {'외부 처리비와 운반비 별도':'separate', '외부 위탁단가에 운반비 포함':'bundled'}
BILLING = {'외부 위탁비 정산은 반입 계근량 기준':'received_t',
           '외부 위탁비 정산은 최종 처리량 기준':'treated_t',
           '외부 위탁비 정산은 발송지 반출량 기준':'dispatched_t'}
SPECIES = ('NOx','SO2','PM2.5','PM10','CO','CO2','총먼지')
INPUTS = {
    'days':('외부 반출 기간','일',1,3660),
    'daily_plan':('일일 계획 반출량','톤/일',0,1e6),
    'total_plan':('기간 계획 반출량','톤',0,1e9),
    'contract_t':('계약 예정량','톤',0,1e9),
    'dispatched_t':('반출 계근 순중량','톤',0,1e9),
    'received_t':('처리장 반입 계근 순중량','톤',0,1e9),
    'treated_t':('외부 시설 실제 처리량','톤',0,1e9),
    'payload':('차량 실적재 한도','톤/회',0.01,100),
    'trips':('기간 실제 왕복 횟수','회',0,1e8),
    'previous_round':('기존 회당 왕복 거리','km',0,1e5),
    'round':('회당 왕복 거리','km',0,1e5),
    'loaded':('회당 적재 편도 거리','km',0,1e5),
    'empty':('회당 공차 복귀 거리','km',0,1e5),
    'inside':('회당 관내 왕복 거리','km',0,1e5),
    'inside_loaded':('회당 관내 적재 거리','km',0,1e5),
    'inside_empty':('회당 관내 공차 거리','km',0,1e5),
    'local_avoid':('관내 회피 가능 운전단가','원/톤',0,1e10),
    'treatment':('외부 처리 계약단가','원/톤',0,1e10),
    'km_rate':('운반 계약 거리단가','원/km',0,1e9),
    'trip_rate':('왕복 1회 운반단가','원/회',0,1e10),
    'ton_rate':('톤당 운반단가','원/톤',0,1e10),
    'local_ef':('관내 소각 배출계수','kg/톤',0,1e5),
    'foreign_ef':('외부 처리 배출계수','kg/톤',0,1e5),
    'combined_ef':('왕복 공통 차량 배출계수','g/km',0,1e6),
    'loaded_ef':('적재 운행 배출계수','g/km',0,1e6),
    'empty_ef':('공차 운행 배출계수','g/km',0,1e6),
}
MASS_FIELDS = ('contract_t','dispatched_t','received_t','treated_t')
GEOGRAPHY = ('inside','inside_loaded','inside_empty')
RATES = ('km_rate','trip_rate','ton_rate')
EFF = ('local_ef','foreign_ef','combined_ef','loaded_ef','empty_ef')


def _rounded_up(mass,payload):
    return int((Decimal(str(mass))/Decimal(str(payload))).to_integral_value(rounding=ROUND_CEILING))


def _amounts(fields):
    work = {}
    daily,days = fields.get('daily_plan'),fields.get('days')
    plan = daily*days if None not in (daily,days) else fields.get('total_plan')
    if plan is not None:
        work['plan'] = plan
    # Logged ledger quantities and scenario amounts have separate provenance.
    actual = any(key in fields for key in MASS_FIELDS[1:])
    if actual:
        for key in MASS_FIELDS[1:]:
            if key in fields:
                work[key] = fields[key]
        if fields.get('matched'):
            if {'dispatched_t','received_t'}<=fields.keys():
                work['route_gap'] = fields['received_t']-fields['dispatched_t']
            if {'received_t','treated_t'}<=fields.keys():
                work['receipt_gap'] = fields['received_t']-fields['treated_t']
        return work
    if plan is not None and fields.get('plan_all'):
        work.update(dispatched_t=plan,received_t=plan,treated_t=plan)
    return work


def _road(fields,work):
    loaded,empty = fields.get('loaded'),fields.get('empty')
    distance = loaded+empty if None not in (loaded,empty) else fields.get('round')
    if distance is not None:
        work['round'] = distance
    if 'trips' in fields:
        work.update(trips=int(fields['trips']), trip_basis='사용자 입력 실제 왕복 횟수')
    elif 'payload' in fields and 'plan' in work and not any(key in fields for key in MASS_FIELDS[1:]):
        if {'daily_plan','days'}<=fields.keys():
            daily = _rounded_up(fields['daily_plan'],fields['payload'])
            work.update(trips=daily*int(fields['days']),daily_trips=daily,trip_basis='일별 계획 물량을 올림한 배차')
        else:
            work['minimum_trips'] = _rounded_up(work['plan'],fields['payload'])
    if 'trips' not in work:
        return
    trips = work['trips']
    if distance is not None:
        work['distance'] = trips*distance
        if 'previous_round' in fields:
            work['previous_distance'] = trips*fields['previous_round']
    if loaded is not None:
        work['loaded_distance'] = trips*loaded
    if empty is not None:
        work['empty_distance'] = trips*empty


def _cost(fields,work):
    scope = fields.get('cost_scope')
    actual = any(key in fields for key in MASS_FIELDS[1:])
    if 'treated_t' in work and 'local_avoid' in fields and fields.get('same_service') and (not actual or fields.get('matched')):
        work['avoided_cost'] = work['treated_t']*fields['local_avoid']
    billing = fields.get('billing_basis')
    if billing is None and not actual:
        # The confirmed planning scenario has identical dispatched/received/treated mass.
        billing = 'received_t'
    if scope and billing in work and 'treatment' in fields:
        work['billable_amount'] = work[billing]
        work['treatment_cost'] = work['billable_amount']*fields['treatment']
    if scope=='separate':
        for rate,key in zip(RATES,('distance','trips','dispatched_t'),strict=True):
            if rate in fields and key in work:
                work['haul_cost'] = work[key]*fields[rate]
                if rate=='km_rate' and 'previous_distance' in work:
                    work['haul_cost_change'] = (work['distance']-work['previous_distance'])*fields[rate]
                if rate!='km_rate' and 'previous_distance' in work:
                    work['haul_cost_change'] = 0
    if 'treatment_cost' in work and (scope=='bundled' or 'haul_cost' in work):
        work['alternative_cost'] = work['treatment_cost']+work.get('haul_cost',0)
        if 'avoided_cost' in work and (not actual or fields.get('matched')):
            work['net_cost'] = work['alternative_cost']-work['avoided_cost']


def _emissions(fields,work):
    if not fields.get('species'):
        return
    actual = any(key in fields for key in MASS_FIELDS[1:])
    if 'treated_t' in work and fields.get('same_service') and 'local_ef' in fields and (not actual or fields.get('matched')):
        work['avoided_emissions'] = work['treated_t']*fields['local_ef']
    if 'treated_t' in work and 'foreign_ef' in fields:
        work['destination_emissions'] = work['treated_t']*fields['foreign_ef']
    if 'combined_ef' in fields and 'distance' in work:
        work['road_emissions'] = work['distance']*fields['combined_ef']/1000
        if 'previous_distance' in work:
            work['road_emissions_change'] = (work['distance']-work['previous_distance'])*fields['combined_ef']/1000
        inside = fields.get('inside')
        if inside is None and {'inside_loaded','inside_empty'}<=fields.keys():
            inside = fields['inside_loaded']+fields['inside_empty']
        if inside is not None:
            work['inside_road'] = work['trips']*inside*fields['combined_ef']/1000
    elif {'loaded_ef','empty_ef'}<=fields.keys() and {'loaded_distance','empty_distance'}<=work.keys():
        work['road_emissions'] = (work['loaded_distance']*fields['loaded_ef']+work['empty_distance']*fields['empty_ef'])/1000
        if {'inside_loaded','inside_empty'}<=fields.keys():
            work['inside_road'] = work['trips']*(fields['inside_loaded']*fields['loaded_ef']+fields['inside_empty']*fields['empty_ef'])/1000
    if 'inside_road' in work:
        work['outside_road'] = work['road_emissions']-work['inside_road']
    if {'avoided_emissions','destination_emissions','road_emissions'}<=work.keys():
        work['system_emissions'] = work['destination_emissions']+work['road_emissions']-work['avoided_emissions']
        if fields.get('destination_outside') and 'inside_road' in work:
            work['local_net'] = work['inside_road']-work['avoided_emissions']
            work['outside_net'] = work['destination_emissions']+work['outside_road']


def assess(fields):
    for key,(label,unit,low,high) in INPUTS.items():
        if key not in fields:
            continue
        value = fields[key]
        if (type(value) not in (int,float) or not isfinite(value) or not low<=value<=high
                or unit in ('일','회') and int(value)!=value):
            raise ValueError(f'{label}의 값과 단위를 확인해 주세요.')
    if fields.get('species') not in (None,*SPECIES):
        raise ValueError('운송과 시설에 적용할 같은 배출물질을 알려주세요.')
    if fields.get('billing_basis') not in (None,*BILLING.values()) or fields.get('cost_scope') not in (None,*COST_SCOPE.values()):
        raise ValueError('외부 위탁비의 정산 물량과 운반비 포함 여부를 확인해 주세요.')
    if sum(rate in fields for rate in RATES)>1:
        raise ValueError('km, 운행 횟수, 톤 중 운반 계약에서 적용하는 한 가지 기준을 알려주세요.')
    if {'round','loaded','empty'}<=fields.keys() and abs(fields['round']-fields['loaded']-fields['empty'])>1e-8:
        raise ValueError('왕복 거리와 적재·공차 거리의 합이 다릅니다. 같은 노선을 확인해 주세요.')
    distance = fields.get('round')
    if {'loaded','empty'}<=fields.keys():
        distance = fields['loaded']+fields['empty']
    if distance is not None and fields.get('inside',0)>distance:
        raise ValueError('관내 왕복 구간은 전체 왕복거리 이내여야 합니다.')
    for leg in ('loaded','empty'):
        if 'inside_'+leg in fields and (leg not in fields or fields['inside_'+leg]>fields[leg]):
            raise ValueError('관내 적재·공차 구간은 각각 해당 방향의 전체 거리 이내여야 합니다.')
    if set(GEOGRAPHY)<=fields.keys() and abs(fields['inside']-fields['inside_loaded']-fields['inside_empty'])>1e-8:
        raise ValueError('관내 왕복 거리와 관내 적재·공차 거리의 합을 확인해 주세요.')
    if fields.get('matched') and {'received_t','treated_t'}<=fields.keys() and fields['treated_t']>fields['received_t']:
        raise ValueError('같은 반출 건이라면 실제 처리량이 계근 반입량을 넘을 수 없습니다. 재고·이월 처리 또는 다른 반출 건을 분리해 주세요.')
    work = _amounts(fields)
    _road(fields,work)
    _cost(fields,work)
    _emissions(fields,work)
    return work


def missing(fields,work):
    purpose = fields.get('focus','cost')
    if purpose=='evidence':
        return [],None,[]
    keys,choices = [],[]
    actual = any(key in fields for key in MASS_FIELDS[1:])
    if purpose!='distance' and not actual and 'plan' not in work:
        keys.extend(('days','daily_plan') if 'days' not in fields else ('daily_plan',))
    if purpose!='distance' and not actual and 'plan' in work and not fields.get('plan_all'):
        keys.append('plan_all')
        choices.append(PLAN_ALL)
    if purpose!='distance' and actual:
        keys.extend(key for key in ('received_t','treated_t') if key not in fields)
        if not fields.get('matched'):
            keys.append('matched')
            choices.append(MATCHED)
    if purpose!='distance' and 'treated_t' in work and not fields.get('same_service'):
        keys.append('same_service')
        choices.append(SAME_SERVICE)
    if purpose=='distance' and 'previous_round' not in fields and 'round' not in work:
        keys.append('round')
    if purpose in ('distance','emissions') or fields.get('cost_scope')=='separate' and (
            'km_rate' in fields or not any(rate in fields for rate in RATES)):
        if 'round' not in work and 'round' not in keys:
            keys.append('round')
        if 'trips' not in work:
            keys.append('payload' if not actual and {'daily_plan','days'}<=fields.keys() else 'trips')
    if purpose in ('distance','cost'):
        if purpose=='cost':
            keys.extend(key for key in ('local_avoid','treatment') if key not in fields)
            if actual and 'billing_basis' not in fields:
                keys.append('billing_basis')
                choices.extend(BILLING)
            elif actual and fields['billing_basis'] not in fields:
                keys.append(fields['billing_basis'])
        if 'cost_scope' not in fields:
            keys.append('cost_scope')
            choices.extend(COST_SCOPE)
        if fields.get('cost_scope')=='separate' and not any(key in fields for key in RATES):
            keys.append('km_rate')
        if fields.get('cost_scope')=='separate' and 'trip_rate' in fields and 'trips' not in work:
            keys.append('payload' if not actual and {'daily_plan','days'}<=fields.keys() else 'trips')
        if fields.get('cost_scope')=='separate' and 'ton_rate' in fields and actual and 'dispatched_t' not in work:
            keys.append('dispatched_t')
    if purpose=='emissions':
        keys.extend(key for key in ('species','local_ef','foreign_ef') if key not in fields)
        if 'combined_ef' not in fields and not {'loaded_ef','empty_ef'}<=fields.keys():
            keys.append('combined_ef')
        elif 'combined_ef' not in fields and not {'loaded','empty'}<=fields.keys():
            keys.extend(key for key in ('loaded','empty') if key not in fields)
        if 'road_emissions' in work and 'inside_road' not in work and fields.get('destination_outside'):
            keys.extend(('inside',) if 'combined_ef' in fields else
                        (key for key in ('inside_loaded','inside_empty') if key not in fields))
    if not keys:
        return [],None,[]
    keys = list(dict.fromkeys(keys))
    labels = {'plan_all':'전량 인수·처리 가정 또는 실제 계근량', 'same_service':'관내 기준안의 동일 처리량',
              'matched':'같은 반출 건·기간의 계근·처리 기록', 'cost_scope':'운반비 포함 여부',
              'billing_basis':'외부 위탁비 정산 물량 기준', 'species':'같은 배출물질'}
    prompt = '확인할 입력은 '+', '.join(labels[k] if k in labels else f'{INPUTS[k][0]} ({INPUTS[k][1]})' for k in keys)+'입니다.'
    if 'minimum_trips' in work and 'trips' in keys:
        prompt += ' 기간 합계의 최소 횟수는 계산했으며, 날짜별 배차 또는 실제 왕복 횟수를 알려주시면 운송비에 적용합니다.'
    return keys,prompt,choices
