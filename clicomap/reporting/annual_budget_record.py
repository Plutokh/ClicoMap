"""Show the actual budget checks and monthly mass substitution for a selected case."""

from math import fsum

from clicomap.planning.annual_budget import CASES, HORIZON, OPERATING, SCOPES, SECTORS

from .annual_budget import n, outcome
from .worked_model import EquationValue, _matched


def _equal(label, expression, computed, saved, unit):
    checked = _matched(label, expression, computed, saved, unit, 4)
    return EquationValue(label,expression+' = '+checked.analysis_value)


def _sum(values):
    return ' + '.join(n(item) for item in values) or '0'


def _bound(row, within, limit, unit):
    relation = '≤' if within else '>'
    return EquationValue(row.label,f'{row.expression} {relation} {n(limit)}{unit}')


def columns(result, case=None):
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    case = case or work['case']
    entry = work['plans'][case]
    chosen = entry['chosen']
    schedule = work['schedules']['delayed' if case=='held' else case]
    policies = {row['id']:SECTORS[row['sector']]+' '+row['name'] for row in work['rows']}
    selected = [(row,chosen['selected'][row['id']]) for row in schedule if row['id'] in chosen['selected']]
    inputs = [
        EquationValue('지역과 평가기간',f"{fields['region_name']} · {work['clock'][0]}~{work['clock'][-1]}"),
        EquationValue('비용 범위와 초기비 한도',f"{SCOPES[fields['scope']]} · {n(fields['capex_limit'])}원"),
        EquationValue('운영비 한도',f"{n(fields['opex_limit'])}원 · {OPERATING[fields['basis']]}"),
    ]
    if work['targets']:
        inputs.append(EquationValue('첫해 직접 감축 목표',' · '.join(f'{s} {n(goal)}kg' for s,goal in work['targets'].items())))
    mix = ' · '.join(f"{policies[row['id']]} {q}" for row,q in selected)
    inputs.append(EquationValue(CASES[case]+' 선정 사업',mix or '선정된 사업 없음'))
    equations = []
    s = work['primary']
    starter = max((item for item in selected if s in item[0]['annual_effect']),
                  key=lambda item:(HORIZON-item[0]['effect_months'],abs(item[0]['annual_effect'][s])),default=None)
    if starter:
        row, q = starter
        annual=row['annual_effect'][s]
        name=policies[row['id']]
        inputs.append(EquationValue(name+' 연간 계수와 가동 시작',f'{s} {n(annual)}kg/단위 · {row["commission"]}개월차 · 효과 시차 {row["lag"]}개월'))
        expr=f'{n(annual)} × {row["effect_months"]} ÷ 12 × {q}'
        equations.append(_equal(name+' 첫해 '+s,expr,annual*row['effect_months']/HORIZON*q,row['effect'][s]*q,'kg'))
    capex=[row['capex']*q for row,q in selected]
    row = _equal('초기비 합계',_sum(capex),sum(capex),chosen['capex'],'원')
    equations.append(_bound(row,chosen['capex_ok'],fields['capex_limit'],'원'))
    actual12=[row['actual12']*q for row,q in selected]
    cap12=[row['cap12']*q for row,q in selected]
    actual = n(chosen['actual12']/HORIZON)
    shown = '한도 적용 운영비' if fields['basis']=='full' else '첫해 운영비'
    terms = ' + '.join(f'{n(row["annual_opex"])} × {HORIZON if fields["basis"]=="full" else row["active"]} × {q}' for row,q in selected) or '0'
    cmp = _equal(shown,f'({terms}) ÷ 12',sum(cap12)/HORIZON,chosen['cap12']/HORIZON,'원')
    equations.append(_bound(cmp,chosen['opex_ok'],fields['opex_limit'],'원'))
    if fields['basis']=='full' and actual12!=cap12:
        actual_terms = ' + '.join(f'{n(row["annual_opex"])} × {row["active"]} × {q}' for row,q in selected) or '0'
        equations.append(_equal('첫해 실제 운영비',f'({actual_terms}) ÷ 12',sum(actual12)/HORIZON,chosen['actual12']/HORIZON,'원'))
    outputs = [EquationValue(CASES[case],outcome(entry,work['targets'])),
               EquationValue('초기비 · 첫해 운영비',f"{n(chosen['capex'])}원 · {actual}원")]
    targets = work['targets']
    for species in dict.fromkeys((s,*targets)):
        saved=chosen['totals'].get(species)
        goal=targets.get(species)
        if saved is None:
            outputs.append(EquationValue(species+' 직접 감축','선정 사업의 계수 미확보'))
            continue
        values=[row['effect'][species]*q for row,q in selected]
        if len(equations)<6:
            equations.append(_equal(species+' 첫해 감축 합계',_sum(values),fsum(values),saved,'kg'))
        verdict='' if goal is None else f" / 목표 {n(goal)}kg · "+('충족' if chosen['pass_targets'][species] else '미달')
        outputs.append(EquationValue(species+' 직접 감축',n(saved)+'kg'+verdict))
    if fields['basis']=='full':
        outputs.append(EquationValue('한도 적용 운영비',n(chosen['cap12']/HORIZON)+'원'))
    if case=='delayed' and work['plans']['held']['chosen']['totals'].get(s) is not None:
        held=work['plans']['held']['chosen']['totals'][s]
        outputs.append(EquationValue('지연 후 기존 조합',f'{s} {n(held)}kg'))
    return inputs,equations,outputs
