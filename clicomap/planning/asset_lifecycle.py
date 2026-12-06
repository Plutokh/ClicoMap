"""Schedule equipment cashflows on a common service horizon."""

from math import fsum, isfinite

from .lifecycle_references import DISCOUNT, PPS_ASSETS
from .policy_workspace import cashflow


INPUTS = {
    'horizon': ('평가 기간', '년'), 'price_year': ('불변가격 기준연도', '년'), 'discount': ('실질 할인율', '%'),
    'life': ('장비 수명', '년'), 'initial': ('초기 설치비', '원'), 'replacement': ('장비 교체비', '원'),
    'replacement_year': ('계획된 교체 시점', '년 말'), 'annual_om': ('연간 운영비 합계', '원/년'),
    'annual_savings': ('연간 지출 절감액', '원/년'),
    'annual_other_om': ('필터 제외 연간 운영비', '원/년'), 'annual_filter': ('연간 필터비', '원/년'),
    'filter_cost': ('필터 1회 교체비', '원/회'), 'filter_interval': ('필터 교체 주기', '년'),
    'demolition': ('종료 시 철거비', '원'), 'residual': ('종료 시 회수액', '원'),
    'demolition_year': ('철거 비용 적용 시점', '년 말'),
    'book': ('회계 장부가 참고', '원'), 'annual_effect': ('가동 중 연간 감축량', 'kg/년'),
}
VARIANT_FIELDS = {'life','initial','replacement','replacement_year','annual_om','annual_other_om','annual_filter',
                  'filter_cost','filter_interval','demolition','demolition_year','residual','annual_effect','annual_savings','operation','replacement_same',
                  'life_reference','annual_cash_basis'}
FLAGS = {'demolition_requested','residual_requested','effect_requested','filter_evidence','asset_evidence',
         'fixed_cashflow','constant_prices'}
PERSPECTIVES = {'equipment':'입력한 설비 비용', 'private':'민간 사업', 'public':'공공 예산', 'city':'시비'}
DOMAINS = {'cooking':'조리매연 저감 장치', 'heating':'난방 설비', 'equipment':'장비·시설'}


def field_spec(key):
    name = key[2:] if key.startswith(('a_','b_')) else key
    title,unit = INPUTS.get(name, (name,''))
    if key.startswith(('a_','b_')):
        title = key[0].upper()+'안 '+title
    return title,unit


def receipt_label(fields):
    return '운영 수입' if fields.get('annual_cash_basis')=='revenue' else '지출 절감'


def update_inputs(previous,changes):
    """Apply a selected cost basis without carrying the mutually exclusive basis forward."""
    combined={**previous,**changes}
    if 'discount' in changes:
        combined.pop('discount_reference',None)
    elif 'discount_reference' in changes:
        combined.pop('discount',None)
    for prefix in ('','a_','b_'):
        if prefix+'annual_savings' in changes and prefix+'annual_cash_basis' not in changes:
            combined.pop(prefix+'annual_cash_basis',None)
        if prefix+'life' in changes:
            combined.pop(prefix+'life_reference',None)
        elif prefix+'life_reference' in changes:
            combined.pop(prefix+'life',None)
        full=prefix+'annual_om'
        parts={prefix+key for key in ('annual_other_om','annual_filter','filter_cost','filter_interval')}
        explicit=parts.intersection(changes)
        if full in changes and not explicit:
            for key in parts:
                combined.pop(key,None)
        elif explicit and full not in changes:
            combined.pop(full,None)
            aggregate=prefix+'annual_filter'
            discrete={prefix+'filter_cost',prefix+'filter_interval'}
            if aggregate in changes and not discrete.intersection(changes):
                for key in discrete:
                    combined.pop(key,None)
            elif discrete.intersection(changes) and aggregate not in changes:
                combined.pop(aggregate,None)
        direct,same=prefix+'replacement',prefix+'replacement_same'
        if direct in changes and same not in changes:
            combined.pop(same,None)
        if same in changes and direct not in changes:
            combined.pop(direct,None)
    return combined


def validate(fields):
    for key,value in fields.items():
        variant = key[:2] in ('a_','b_')
        name = key[2:] if variant else key
        choices = {'operation':('replace','stop'), 'perspective':PERSPECTIVES, 'domain':DOMAINS,
                   'city_flows':('confirmed','costs','unconfirmed'),
                   'annual_cash_basis':('revenue',),
                   'pollutant':('PM2.5','PM10','NOx','SOx','VOC'), 'life_reference':PPS_ASSETS,
                   'discount_reference':('pimac-2026-05-29',)}
        if variant and name not in VARIANT_FIELDS:
            raise ValueError('A/B안에서 바꿀 장비 조건을 확인해 주세요.')
        if name in ('region','region_name') or name in choices:
            if not isinstance(value,str) or not value or name in choices and value not in choices[name]:
                raise ValueError('사업 지역 또는 운영 방식의 범위를 확인해 주세요.')
        elif name in FLAGS or name=='replacement_same':
            if value is not True:
                raise ValueError('사용할 운영·비용 조건을 확인해 주세요.')
        elif name in INPUTS:
            limits = {'horizon':(1,50), 'life':(1,50), 'replacement_year':(1,49), 'demolition_year':(1,50), 'filter_interval':(1,50),
                      'price_year':(1900,2200), 'discount':(0,100)}
            lower,upper=limits.get(name,(0,1e13))
            if type(value) not in (int,float) or not isfinite(value) or not lower <= value <= upper:
                raise ValueError(field_spec(key)[0]+'의 범위와 단위를 확인해 주세요.')
            if name in limits and name != 'discount' and int(value) != value:
                raise ValueError(field_spec(key)[0]+'을 정수로 입력해 주세요.')
        else:
            raise ValueError('지원되는 장비 비용 항목을 확인해 주세요.')


def _variants(fields):
    common={key:value for key,value in fields.items() if not key.startswith(('a_','b_'))}
    first=update_inputs(common,{key[2:]:value for key,value in fields.items() if key.startswith('a_')})
    variants={'A안' if any(key.startswith('b_') for key in fields) else '기준안':first}
    if any(key.startswith('b_') for key in fields):
        variants['B안']=update_inputs(common,{key[2:]:value for key,value in fields.items() if key.startswith('b_')})
    return variants


def _readiness(fields):
    fixed = fields.get('fixed_cashflow') and not {'operation','replacement','replacement_year','replacement_same'} & fields.keys()
    basics=('horizon','price_year','discount','initial') if fixed else ('horizon','price_year','discount','life','initial')
    missing=[INPUTS[key][0] for key in basics if key not in fields]
    city_scopes = ('confirmed',) if 'annual_savings' in fields else ('confirmed','costs')
    if fields.get('perspective') == 'city' and fields.get('city_flows') not in city_scopes:
        items = '설치비·운영비'
        if 'annual_savings' in fields:
            items += '·운영 수입' if fields.get('annual_cash_basis')=='revenue' else '·절감액'
        missing.append(items+'이 모두 시비에 해당하는지 여부')
    if 'annual_om' in fields and any(key in fields for key in ('annual_other_om','annual_filter','filter_cost','filter_interval')):
        raise ValueError('운영비 합계와 필터·기타 운영비의 세부 방식 중 하나를 골라 주세요.')
    if 'annual_filter' in fields and ('filter_cost' in fields or 'filter_interval' in fields):
        raise ValueError('연간 필터비와 교체 1회 비용 방식 중 하나를 골라 주세요.')
    if 'annual_om' not in fields and not any(key in fields for key in ('annual_other_om','annual_filter','filter_cost')):
        missing.append('연간 운영비 또는 필터·기타 운영비')
    if ('filter_cost' in fields) != ('filter_interval' in fields):
        missing.append('필터 1회 비용과 교체 주기')
    if fields.get('demolition_requested') and 'demolition' not in fields:
        missing.append('종료 시 철거비(없으면 철거비 없음)')
    if fields.get('residual_requested') and 'residual' not in fields:
        missing.append('종료 시 순매각·회수액(없으면 잔존가치 없음)')
    if fields.get('replacement_same') and 'replacement' in fields:
        raise ValueError('교체비는 초기와 같은 금액 또는 직접 입력 중 하나로 알려주세요.')
    horizon, life, early = (fields.get(key) for key in ('horizon','life','replacement_year'))
    if horizon is not None and early is not None and early>=horizon:
        raise ValueError('계획된 교체는 분석 종료 전 연도 말이어야 합니다. 종료 시 비용은 철거비로 입력해 주세요.')
    if horizon is not None and fields.get('demolition_year',horizon)!=horizon:
        raise ValueError('종료 철거비는 평가 마지막 해에 놓습니다. 중간 철거가 교체비에 포함되면 해당 교체비로 알려주세요.')
    if None not in (horizon,life):
        first_slot=early or 0
        need_tail = life < (horizon-first_slot)
        need_before = early is not None and life < early
        if (need_tail or need_before) and 'operation' not in fields:
            missing.append('수명 만료 시 계속 교체할지 운영을 끝낼지')
        if (early or (need_tail or need_before) and fields.get('operation')=='replace') and not (
                'replacement' in fields or fields.get('replacement_same')):
            missing.append('교체 당시 비용')
    return missing


def schedule(fields):
    """Generate year-end entries before discounting and preserve each cost component."""
    T=int(fields['horizon'])
    life=int(fields.get('life',T))
    mode,forced=(fields.get(key) for key in ('operation','replacement_year'))
    replace_cost=fields['initial'] if fields.get('replacement_same') else fields.get('replacement',0)
    asset_start=last_filter=0
    output=[]
    for year in range(T+1):
        active = year>0 and year-asset_start<=life
        replace = year>0 and year<T and (year==forced or mode=='replace' and year-asset_start==life)
        if 'annual_om' in fields:
            fixed=fields['annual_om'] if active else 0
            filters=0
        else:
            fixed=fields.get('annual_other_om',0) if active else 0
            filters=fields.get('annual_filter',0) if active else 0
            next_active=year<T and year-asset_start<life and not replace
            if active and next_active and 'filter_cost' in fields and year-last_filter>=fields['filter_interval']:
                filters=fields['filter_cost']
                last_filter=year
        initial=fields['initial'] if year==0 else 0
        replacement=replace_cost if replace else 0
        demolition=fields.get('demolition',0) if year==T else 0
        residual=fields.get('residual',0) if year==T else 0
        if replace:
            asset_start=last_filter=year
        saving=fields.get('annual_savings',0) if active else 0
        row=dict(year=year, initial=initial, replacement=replacement, replaced=replace, operating=fixed,
                           filter=filters, demolition=demolition, residual=residual, active=active,
                           cost_krw=fsum((initial,replacement,fixed,filters,demolition)), receipts_krw=residual+saving,
                           evidence='가정',source='사용자가 지정한 비용·운영 조건')
        if 'annual_savings' in fields:
            row['savings']=saving
        output.append(row)
    return output


def evaluate(fields):
    validate(fields)
    ready,missing={},{}
    for name,scenario in _variants(fields).items():
        if 'life_reference' in scenario:
            scenario['life']=PPS_ASSETS[scenario['life_reference']][1]
        if 'discount_reference' in scenario:
            scenario['discount']=DISCOUNT['percent']
        if pending:=_readiness(scenario):
            missing[name]=pending
            continue
        rate=scenario['discount']/100
        perspective=scenario.get('perspective','equipment')
        rows=schedule(scenario)
        finance=cashflow(rows,rate,scenario['price_year'],'공공 예산' if perspective in ('public','city') else '민간 사업')
        rows=finance['rows']
        components={key:fsum(row[key]/(1+rate)**row['year'] for row in rows)
                    for key in ('initial','replacement','operating','filter','demolition','residual')}
        if 'annual_savings' in scenario:
            components['savings']=fsum(row['savings']/(1+rate)**row['year'] for row in rows)
        active=sum(row['active'] for row in rows)
        effect=scenario.get('annual_effect')
        ready[name]=dict(conditions=scenario, rows=rows, components=components,
                         pv_cost=finance['pv_cost_krw'], pv_net_cost=-finance['net_present_cashflow_krw'],
                         active_years=active, cumulative_effect=effect*active if effect is not None and scenario.get('pollutant') else None)
        if scenario.get('fixed_cashflow'):
            ready[name]['undiscounted_net_cost']=fsum(row['cost_krw']-row['receipts_krw'] for row in rows)
    return ready,missing
