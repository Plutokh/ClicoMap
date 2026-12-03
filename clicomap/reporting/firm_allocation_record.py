"""Tie applicant group sums and unit conversion to the selected result."""

from fractions import Fraction
from math import fsum

from clicomap.planning.firm_allocation import DENOMINATORS,PLANS,SCOPES,SPECIES

from .firm_allocation import BASIS_UNIT,n
from .worked_model import EquationValue,_matched


def _equation(title,text,value,saved,unit):
    checked=_matched(title,text,value,saved,unit,6)
    return EquationValue(title,text+' = '+checked.analysis_value)


def columns(result,case=None):
    fields=result['adapter_request']['fields']
    work=result['document']['work']
    selected=case or work['primary']
    plan=work['plans'].get(selected)
    inputs=[EquationValue('지역과 평가 기간',f"{fields['region_name']} · {n(fields['years'])}년"),
            EquationValue('공통 예산',f"{SCOPES[fields['scope']]} {n(fields['budget'])}원"),
            EquationValue('소규모 최소 배분',f"{DENOMINATORS[fields['denominator']]}의 {n(fields['share'])}%")]
    cap=fields.get('firm_cap')
    if cap is not None:
        inputs.append(EquationValue('업체별 지원금 합계 상한',n(cap)+'원'))
    if work['targets']:
        inputs.append(EquationValue('공통 기간 감축 목표',' · '.join(f'{s} {n(value)}kg' for s,value in work['targets'].items())))
    if not plan:
        equations=[EquationValue('보호 배분 조건',f"소규모 비용 ≥ {n(fields['share']/100)} × "+
                                 (n(fields['budget'])+'원' if fields['denominator']=='budget' else '각 조합의 실제 집행액'))]
        if cap is not None:
            equations.append(EquationValue('동일 업체 지원금 합산',f'같은 업체 지원금 합계 ≤ {n(cap)}원'))
        outputs=[EquationValue(PLANS[selected],'이 조건을 모두 만족하는 조합 없음')]
        if selected=='joint':
            for s,target in work['targets'].items():
                maximum=work['plans'].get(s)
                if maximum is None:
                    continue
                limit=maximum['totals'][s]
                if not maximum['status'][s]:
                    equations.append(EquationValue(s+' 목표 상한 대조',f'{n(limit)} kg < {n(target)} kg'))
                    outputs.append(EquationValue(s+' 최대 감축',f'{n(limit)}kg / 목표 {n(target)}kg · 미달'))
            if len(outputs)==1 and any(work['plans'].get(s) for s in SPECIES):
                outputs.append(EquationValue('공동 목표 판정','물질별 최대 방안은 각각 별도 조합입니다. 두 목표를 동시에 충족하는 조합은 없습니다.'))
        return inputs,equations,outputs
    rows=[row for row in work['rows'] if row['id'] in plan['selected']]
    inputs.append(EquationValue(PLANS[selected]+' 선정 사업',' · '.join(row['firm']+' '+row['project'] for row in rows)))
    equations,outputs=[],[]
    converted=next(((row,s,effect) for row in rows for s in SPECIES if (effect:=row['effects'][s])['basis']!='total'),None)
    if converted:
        row,s,effect=converted
        basis=effect['basis']
        factor_unit={'hours':'시간','days':'일','years':'년'}[basis]
        original=BASIS_UNIT[basis].replace('kg',effect['source_unit'])
        conversion=f" × {n(effect['conversion'])}" if effect['conversion']!=1 else ''
        inputs.append(EquationValue(row['firm']+' '+s+' 환산 입력',f"{n(effect['source_value'])}{original} · {n(effect['multiplier'])}{factor_unit}"))
        equations.append(_equation(row['firm']+' '+s+' 기간 환산',f"{n(effect['source_value'])}{conversion} × {n(effect['multiplier'])}",
                                   effect['value']*effect['multiplier'],effect['kg'],'kg'))
    costs=[row['cost'] for row in rows]
    small=[row['cost'] for row in rows if row['group']=='small']
    total=sum(costs)
    percent=float(Fraction(sum(small),int(plan['denominator']))*100)
    term=' + '.join(n(value) for value in small) or '0'
    fraction=_equation('소규모 배분율',f"({term}) ÷ {n(plan['denominator'])} × 100",percent,plan['share'],'%')
    equations.append(EquationValue(fraction.label,fraction.expression+f" ≥ {n(fields['share'])}%"))
    money=_equation('예산 확인',' + '.join(n(value) for value in costs),total,plan['spent'],'원')
    equations.append(EquationValue(money.label,money.expression+f" ≤ {n(fields['budget'])}원"))
    if cap is not None and plan['paid']:
        firm=max(plan['paid'],key=plan['paid'].__getitem__)
        amounts=[row['support'] for row in rows if row['firm']==firm]
        bound=_equation('업체 합계 최대 · '+firm,' + '.join(n(value) for value in amounts),sum(amounts),plan['paid'][firm],'원')
        equations.append(EquationValue(bound.label,bound.expression+f' ≤ {n(cap)}원'))
    for s in SPECIES:
        parts=[row['effects'][s]['kg'] for row in rows]
        equations.append(_equation(s+' 기간 감축',' + '.join(n(part) for part in parts),fsum(parts),plan['totals'][s],'kg'))
    outputs.append(EquationValue('지출과 보호 배분',f"{n(plan['spent'])}원 중 소규모 {n(plan['small'])}원 · {n(plan['share'])}%"))
    for s in SPECIES:
        target=work['targets'].get(s)
        txt=n(plan['totals'][s])+'kg'
        if target is not None:
            txt+=f" / 목표 {n(target)}kg · "+('달성' if plan['status'][s] else '미달')
        outputs.append(EquationValue(s+' 직접 감축',txt))
    if plan['paid']:
        outputs.append(EquationValue('업체별 지원 합계',' · '.join(f'{firm} {n(amount)}원' for firm,amount in plan['paid'].items())))
    return inputs,equations,outputs
