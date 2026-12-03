"""Explain a saved comparison using its original inventory and effect assumptions."""

from collections import Counter
from math import fsum

from clicomap.planning.integrated_policy import annual_day_fraction, operating_dates
from clicomap.scenarios.emission_inventory import SPECIES

from .worked_model import EquationValue, _matched, _n

FINANCIAL_ITEMS={
    'budget':'총지출 예산 한도',
    'investment':'초기 설치·준비비',
    'operating':'운영비',
    'savings':'운영 절감액',
    'gross':'총지출',
    'net':'순현재비용',
}


def supports(result):
    return bool(result and result['kind']=='comparison'
                and result['document']['kind']=='integrated_policy_comparison')


def metric_ids(scope, group, key):
    return scope.get(group+'_candidates',{}).get(key,scope['ids'])


def _valid_projection(scope,result):
    species, ids = scope.get('species'), scope.get('ids')
    financials=scope.get('financials',[])
    candidates = {item['id'] for item in result['document']['candidates']} - {'baseline'}
    if (not isinstance(species,list) or not isinstance(financials,list) or not (species or financials)
            or not all(isinstance(s,str) and s in SPECIES for s in species)
            or not all(isinstance(item,str) and item in FINANCIAL_ITEMS for item in financials)
            or len(set(financials))!=len(financials)
            or not isinstance(ids, list) or not ids or not all(isinstance(c,str) and c in candidates for c in ids)):
        return False
    for group,keys in (('species',species),('financials',financials)):
        scoped=scope.get(group+'_candidates',{})
        if not isinstance(scoped,dict) or any(
                key not in keys or key=='budget' or not isinstance(values,list) or not values
                or not all(value in ids for value in values) or len(set(values))!=len(values)
                for key,values in scoped.items()):
            return False
    return True


def scope_for(state, result):
    scope = (state or {}).get('emission_review')
    if not (supports(result) and isinstance(scope, dict) and scope.get('seal')==result['seal']
            and scope.get('endpoint') in ('direct', 'concentration', 'both') and _valid_projection(scope,result)):
        return None
    trace=scope.get('change_trace')
    if trace is not None and (not isinstance(trace,dict) or not _valid_projection(trace,result)):
        return None
    return scope


def changed_inputs(previous,result,view):
    """Keep policy inputs changed by the calculation visible beside separately requested outcomes."""
    if not supports(previous):
        return None
    before={row['id']:row for row in previous['document']['request']['candidates']}
    grouped={'species':{},'financials':{}}
    edited_policies=[]
    for row in result['document']['request']['candidates']:
        id_=row['id']
        if id_=='baseline' or id_ not in before:
            continue
        original=before[id_]
        effects=[key for key,effect in row['effects'].items() if effect.get('reduction_pct') is not None
                 and effect.get('reduction_pct')!=original['effects'].get(key,{}).get('reduction_pct')]
        costs=[key for key in ('operating','investment','savings') if row[key] is not None and row[key]!=original[key]]
        if effects or costs:
            edited_policies.append(id_)
        for group,keys in (('species',effects),('financials',costs)):
            for key in keys:
                if key not in view[group] or id_ not in metric_ids(view,group,key):
                    grouped[group].setdefault(key,[]).append(id_)
    budget_changed=(result['document']['request']['budget_million']!=previous['document']['request']['budget_million'])
    if edited_policies and budget_changed and 'budget' not in view['financials']:
        grouped['financials']['budget']=edited_policies
    ids=list(dict.fromkeys(id_ for items in grouped.values() for values in items.values() for id_ in values))
    if not ids:
        return None
    trace=dict(ids=ids)
    for group,items in grouped.items():
        trace[group]=list(items)
        if scoped:={key:values for key,values in items.items() if key!='budget' and values!=ids}:
            trace[group+'_candidates']=scoped
    return trace


def rows(result, scope):
    doc = result['document']
    request = doc['request']
    inputs = {row['id']: row for row in request['candidates']}
    ledger = {(row['candidate_id'], row['pollutant']): row for row in doc['species_ledger']}
    records = []
    for candidate in scope['ids']:
        original = inputs[candidate]
        dates = operating_dates(request, original)
        years = Counter((day.year, 366 if day.is_leap_year else 365) for day in dates)
        days = ' + '.join(f'{count}/{length}' for (_,length), count in years.items()) or '0일'
        share = annual_day_fraction(dates)
        for species in scope['species']:
            if candidate not in metric_ids(scope,'species',species):
                continue
            row = ledger[candidate,species]
            stock, outcome = row['inventory_tpy'], row['reduction_tonnes']
            effect = original['effects'].get(species,{})
            period = stock * share if stock is not None else None
            if outcome is not None:
                reason = row['basis']
            elif row['method']=='activity_factors':
                reason = '같은 기간의 기준·대안 활동량 또는 배출계수 필요'
            elif stock is None:
                reason = f"{request['base_year']}년 대상 부문의 공표 배출 소계 미확보"
                if row['method']=='unassessed':
                    reason += ' · 정책 효과계수도 미입력'
            else:
                reason = '이 정책의 물질별 직접 배출 순감축률 또는 활동·배출계수 필요'
            records.append(dict(row, period_tonnes=period, day_fraction=days, days=len(dates),
                                reason=reason, rate=effect.get('reduction_pct')))
    return records


def _money(value):
    return f'{_n(value*100,6)} 만원'


def financial_columns(result,scope):
    """Read stored costs, using the recorded calendar and price basis for substitutions."""
    doc=result['document']
    request=doc['request']
    items=scope.get('financials',[])
    specs={row['id']:row for row in request['candidates']}
    outcomes={row['id']:row for row in doc['candidates']}
    short=request['group']=='short'
    unit='일' if short else '년'
    price=f"가격 기준 {request['price_year']}년"
    inputs,equations,outputs=[],[],[]

    def append(label,values,formula,answer):
        inputs.append(EquationValue(label,values))
        equations.append(EquationValue(label,formula,answer))
        outputs.append(EquationValue(label,answer))

    if 'budget' in items:
        budget=request['budget_million']
        label=FINANCIAL_ITEMS['budget']
        answer=_money(budget) if budget is not None else '저장된 예산 한도 없음'
        append(label,f'{price} · 입력한 총지출 한도',answer if budget is not None else '대입 보류',answer)
    for candidate in scope['ids']:
        spec,saved=specs[candidate],outcomes[candidate]
        count=spec['active_days'] if short else request['years']
        cost_basis='설명용 비용 가정' if '설명용' in spec['source'] else '사용자 비용 입력'
        for key in (item for item in items if item!='budget'):
            if candidate not in metric_ids(scope,'financials',key):
                continue
            label=f"{spec['name']} · {FINANCIAL_ITEMS[key]}"
            period=f'{count}{unit}'
            if key in ('investment','operating','savings'):
                rate=spec[key]
                if rate is None:
                    append(label,price,'대입 보류','저장된 입력값 없음')
                elif key=='investment':
                    amount=_money(rate)
                    append(label,f'{price} · {cost_basis} · 최초 1회',amount,amount)
                else:
                    rate_text=f'{_money(rate)}/{unit}'
                    total_label='기간 합계' if short else '할인 전 기간 합계'
                    append(label,f'{price} · {cost_basis} · {rate_text} · {period}',f'{rate_text} × {period}',
                           f'{rate_text} · {total_label} {_money(rate*count)}')
                continue
            saved_cost=saved['gross_cost_million' if key=='gross' else 'net_present_cost_million']
            keys=('investment','operating') if key=='gross' else ('investment','operating','savings')
            names=[FINANCIAL_ITEMS[name] for name in keys]
            operands=[price,cost_basis,f'반복 기간 {period}']
            operands.extend(f'{name} {_money(spec[field]) if spec[field] is not None else "미입력"}'
                            for name,field in zip(names,keys,strict=True))
            if saved_cost is None:
                append(label,' · '.join(operands),'대입 보류',' · '.join(
                    name for name,field in zip(names,keys,strict=True) if spec[field] is None)+' 입력 필요')
            else:
                fixed,operating=spec['investment'],spec['operating']
                if key=='gross':
                    term=_money(operating)
                    computed=fixed+operating*count
                    scale=period
                else:
                    savings=spec['savings']
                    term=f'({_money(operating)} − {_money(savings)})'
                    if short:
                        factor=count
                        scale=period
                    else:
                        discount=request['discount_pct']
                        operands.append(f'연 할인율 {_n(discount,6)}%')
                        factor=fsum((1+discount/100)**(-year) for year in range(1,count+1))
                        scale='('+ ' + '.join(f'1/(1+{_n(discount,6)}%)^{year}' for year in range(1,count+1))+')'
                    computed=fixed+(operating-savings)*factor
                formula=f'{_money(fixed)} + {term}/{unit} × {scale}' if key=='gross' or short else f'{_money(fixed)} + {term}/{unit} × 1년 × {scale}'
                check=_matched(label,formula,computed*100,saved_cost*100,'만원',6)
                append(label,' · '.join(operands),check.expression,check.analysis_value)
    return inputs,equations,outputs


def columns(result, scope, *, show_candidate=False):
    request = result['document']['request']
    inputs, calculations, outputs = [], [], []
    basis=f"{request['region_name']} · CAPSS {request['base_year']}년"
    for row in () if scope['endpoint']=='concentration' else rows(result,scope):
        stock, period = row['inventory_tpy'], row['period_tonnes']
        method, value = row['method'], row['reduction_tonnes']
        label = (row['name']+' · ' if show_candidate or len(scope['ids'])>1 else '') + row['pollutant']
        operands=f"{basis} · 시행 {row['days']}일"
        equation,result_text='대입 보류',row['reason']
        if method=='activity_factors':
            operands += ' · 기준·대안의 활동량과 배출계수'
            if value is not None:
                baseline,alternative=row['reference_tonnes'],row['scenario_tonnes']
                check=_matched(label,f'{_n(baseline,6)} − {_n(alternative,6)}',baseline-alternative,value,'t',6)
                equation,result_text=check.expression+' ≈ '+check.analysis_value,check.analysis_value
        elif method=='unaffected':
            operands += ' · 배출 변화 0으로 지정'
            check=_matched(label,'명시한 배출 변화 0',0,value,'t',6)
            equation,result_text=check.expression,check.analysis_value
        elif stock is None:
            operands+=' · 공표 소계 미확보'
            if row['rate'] is not None:
                operands+=f" · 적용 {_n(row['rate'],6)}%"
        elif period is not None:
            operands+=f' · 연간 기준 {_n(stock,6)} t/년'
            if value is not None:
                rate=row['rate']
                operands+=f' · 적용 {_n(rate,6)}%'
                check=_matched(label,f"{_n(stock,6)} × ({row['day_fraction']}) × {_n(rate,6)} ÷ 100",period*rate/100,value,'t',6)
                equation,result_text=check.expression+' ≈ '+check.analysis_value,check.analysis_value
            else:
                equation=f"{_n(stock,6)} × ({row['day_fraction']}) ≈ {_n(period,6)} t · 순감축 대입 보류"
        inputs.append(EquationValue(label,operands))
        calculations.append(EquationValue(label,equation,result_text))
        outputs.append(EquationValue(label,result_text))
    if scope['endpoint']!='direct':
        label='지역 대기농도 변화'
        inputs.append(EquationValue(label,basis+' · 저장된 평가 범위'))
        calculations.append(EquationValue(label,'같은 배출 시나리오·지역·기간의 확산 및 대기화학 반응 자료 필요'))
        outputs.append(EquationValue(label,'농도 변화 대입 보류 · 대기 확산·대기화학 반응 자료 필요'))
    money=financial_columns(result,scope)
    inputs.extend(money[0])
    calculations.extend(money[1])
    outputs.extend(money[2])
    if trace:=scope.get('change_trace'):
        for column,extra in zip((inputs,calculations,outputs),columns(result,dict(trace,endpoint='direct'),show_candidate=True),strict=True):
            column.extend(EquationValue('변경 적용 · '+row.label,row.expression,row.analysis_value) for row in extra)
    return inputs, calculations, outputs
