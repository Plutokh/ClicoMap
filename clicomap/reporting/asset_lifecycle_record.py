"""Connect first-screen numerical substitutions to the saved annual rows."""

from math import fsum

from clicomap.data_access.lifecycle_references import PPS_ASSETS
from clicomap.planning.asset_lifecycle import PERSPECTIVES, receipt_label

from .asset_lifecycle import shown
from .worked_model import EquationValue, _matched


def _equation(label,expression,predicted,value,unit='원',digits=0):
    check=_matched(label,expression,predicted,value,unit,digits)
    return EquationValue(label,expression+' = '+check.analysis_value,check.analysis_value)


def _timed_terms(rows,key,rate):
    actual=[row for row in rows if row[key]]
    denominator=f'({shown(1+rate,6)})'
    if not actual:
        return '0'
    if len(actual)<=2:
        return ' + '.join(f"{shown(row[key])} ÷ {denominator}^{row['year']}" for row in actual)
    nominal=actual[0][key]
    factor=fsum((1+rate)**-row['year'] for row in actual)
    return f'{shown(nominal)} × {shown(factor,6)}'


def _assumptions(name,option):
    f=option['conditions']
    rows=option['rows']
    amounts=[]
    for key,title in (('annual_om','연 운영비'),('annual_savings','연 '+receipt_label(f)),('annual_other_om','연 기타 운영비'),('annual_filter','연 필터비'),
                      ('demolition','종료 철거'),('residual','종료 회수')):
        if key in f:
            amounts.append(f'{title} {shown(f[key])}원')
    if {'filter_cost','filter_interval'} <= f.keys():
        amounts.append(f"필터 {shown(f['filter_cost'])}원/회 · {shown(f['filter_interval'])}년 주기")
    horizon=(f"수명 {shown(f['life'])}년" if 'life' in f else f"평가 기간 {shown(f['horizon'])}년의 현금흐름")
    head=f"{horizon} · 설치 {shown(f['initial'])}원"
    if f.get('life_reference'):
        item,_=PPS_ASSETS[f['life_reference']]
        head=f'조달청 {item} 참고 · {head}'
    times=[str(row['year']) for row in rows if row['replaced']]
    if times:
        cost=f['initial'] if f.get('replacement_same') else f['replacement']
        years=', '.join(times[:4])+'년 말'
        if len(times)>4:
            years+=f' 외 {len(times)-4}회'
        head+=f' · 교체 {years} / {shown(cost)}원'
    details=[EquationValue(name+' 설치와 교체',head)]
    if amounts:
        details.append(EquationValue(name+' 운영·종료',' · '.join(amounts)))
    return details


def columns(result):
    doc=result['document']
    fields=result['adapter_request']['fields']
    options=doc['options']
    inputs,sequences,outputs=[],[],[]
    if fields.get('region_name'):
        inputs.append(EquationValue('대상 지역',fields['region_name']))
    applied=next(iter(options.values()))['conditions']
    T,year,discount=(applied[key] for key in ('horizon','price_year','discount'))
    view=PERSPECTIVES[fields.get('perspective','equipment')]
    basis='(예타 지침 참고)' if 'discount_reference' in fields else ''
    inputs.append(EquationValue('공통 평가 조건',f'{shown(T)}년 · {shown(year).replace(",","")}년 불변가격 · 연 {shown(discount,4)}%{basis} · {view}'))
    if 'book' in fields:
        inputs.append(EquationValue('회계 참고',f"장부가 {shown(fields['book'])}원 · 현금흐름과 별도"))
    rate=discount/100
    active_effects=[]
    first_parts=next(iter(options.values()))['components']
    for index,(name,option) in enumerate(options.items()):
        inputs.extend(_assumptions(name,option))
        rows,parts=(option[k] for k in ('rows','components'))
        if index==0 or any(parts[key]!=first_parts[key] for key in ('demolition','residual')):
            term=parts['demolition']-parts['residual']
            if term or rows[-1]['demolition'] or rows[-1]['residual']:
                outlay,receipt=(rows[-1][key] for key in ('demolition','residual'))
                end=f'({shown(outlay)} − {shown(receipt)}) ÷ ({shown(1+rate,6)})^{int(T)}'
                sequences.append(_equation(name+' 종료 비용과 회수',end,(outlay-receipt)/(1+rate)**T,term))
        recurring=parts['operating']+parts['filter']
        if recurring and (index==0 or any(parts[key]!=first_parts[key] for key in ('operating','filter'))):
            terms=' + '.join(_timed_terms(rows,key,rate) for key in ('operating','filter') if parts[key])
            calculated=fsum((row['operating']+row['filter'])/(1+rate)**row['year'] for row in rows)
            sequences.append(_equation(name+' 운영과 필터 현재가치',terms,calculated,recurring))
        if parts['replacement']:
            calculated=fsum(row['replacement']/(1+rate)**row['year'] for row in rows)
            sequences.append(_equation(name+' 장비 교체 현재가치',_timed_terms(rows,'replacement',rate),
                                       calculated,parts['replacement']))
        if parts.get('savings'):
            saving=fsum(row['savings']/(1+rate)**row['year'] for row in rows)
            sequences.append(_equation(name+' '+receipt_label(option['conditions'])+'의 현재가치',
                                       _timed_terms(rows,'savings',rate),saving,parts['savings']))
        if 'undiscounted_net_cost' in option:
            cost,receipt = (fsum(row[key] for row in rows) for key in ('cost_krw','receipts_krw'))
            face=option['undiscounted_net_cost']
            sequences.append(_equation(name+' 미할인 순지출',f'{shown(cost)} − {shown(receipt)}',cost-receipt,face))
            outputs.append(EquationValue(name+' 미할인 순지출',f'{shown(face)} 원'))
        expenses=('initial','replacement','operating','filter','demolition')
        terms=[shown(parts[key],2) for key in expenses if parts[key]]
        expression=' + '.join(terms) or '0'
        deductions=('residual','savings')
        for key in deductions:
            if parts.get(key):
                expression+=' − '+shown(parts[key],2)
        amount=option['pv_net_cost']
        sequences.append(_equation(name+' 순비용 현재가치',expression,
                                   fsum(parts[key] for key in expenses)-fsum(parts.get(key,0) for key in deductions),amount))
        text=f"{shown(amount)} 원 · 가동 {option['active_years']}년"
        if option['cumulative_effect'] is not None:
            mass=option['cumulative_effect']; pollutant=fields['pollutant']
            annual=option['conditions']['annual_effect']
            row=_equation(name+' 기간 감축',f"{shown(annual,3)} × {option['active_years']}",
                          annual*option['active_years'],mass,'kg '+pollutant,3)
            active_effects.append((name,f'{shown(annual,3)} kg {pollutant}/년',row.expression))
            text+=f' · {shown(mass,3)}kg {pollutant}'
        outputs.append(EquationValue(name+' 순비용 현재가치',text))
    if active_effects:
        inputs.append(EquationValue('가동 중 연간 감축',' · '.join(f'{name} {amount}' for name,amount,_ in active_effects)))
        sequences.append(EquationValue('가동기간 감축',' · '.join(f'{name} {math}' for name,_,math in active_effects)))
    if doc['delta'] is not None:
        a,b=(options[name]['pv_net_cost'] for name in ('A안','B안'))
        delta=doc['delta']
        sequences.append(_equation('대안 비용 차이',f'{shown(b,2)} − {shown(a,2)}',b-a,delta))
        outputs.append(EquationValue('B안−A안 순비용 차이',f'{shown(delta)} 원'))
    return inputs,sequences,outputs
