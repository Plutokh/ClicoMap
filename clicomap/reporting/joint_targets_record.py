"""Substitute the saved allocation into cost, effects and constraints."""

from decimal import Decimal
from math import fsum

from clicomap.planning.joint_targets import CASE_LIMITS,SCOPES,SITE_SECTORS,budget_case_fields,case_limits,decision_parts,spend_limits

from .joint_targets import (average_goal_conversion,cap_text,case_index,case_profile,case_rows,case_title,
                            case_unit_costs,evidence_text,goal_text,n,plan_status,spend_check,unit_cost_text)
from .worked_model import EquationValue,_matched


def _substitution(name,terms,value,saved,unit):
    expression=' + '.join(terms) or '0'
    cell=_matched(name,expression,value,saved,unit,6)
    return EquationValue(name,expression+' = '+cell.analysis_value)


def columns(result,plan_label=None,*,compact_cost=False):
    fields=result['adapter_request']['fields']
    work=result['document']['work']
    rows,plans,targets=(work[key] for key in ('rows','plans','targets'))
    chosen=next((plan for plan in plans if plan['label']==plan_label),None) if plan_label else None
    if chosen is None and plans:
        chosen=plans[0] if fields.get('decision') or work.get('budget_cases') else next((plan for plan in plans if plan['feasible']),None)
    if chosen and 'budget_case' in chosen:
        position=case_index(work,chosen)
        fields=budget_case_fields(fields,position)
        rows=case_rows(work,position)
        if profile:=case_profile(work,position):
            targets=profile['targets']
            fields={**fields,'decision':profile['decision']}
    species=work.get('species',targets)
    inputs=[]
    if 'region_name' in fields:
        inputs.append(EquationValue('평가 지역',fields['region_name']))
    if chosen and 'budget_case' in chosen:
        inputs.append(EquationValue('선택 비교안',chosen['label']))
    if 'budget' in fields:
        scope=SCOPES.get(fields.get('scope'),'비용 범위 확인 중')
        entered=(spend_check(fields,scope) if 'budget_relation' in fields or 'budget_min' in fields
                 else f"{scope} {n(fields['budget'])}원")
        inputs.append(EquationValue('예산과 기간',f"{entered} · {n(fields.get('years'))}년"))
    if fields.get('decision') and plans:
        mode,foci=decision_parts(fields['decision'])
        plan=chosen if work.get('case_profiles') else plans[0]
        criterion=' · '.join(foci)+' 각각 최대 감축' if mode=='separate' else plan.get('criterion',plan['label'])
        inputs.append(EquationValue('우선 비교 기준',criterion))
    if targets or work.get('average_targets'):
        values=[f'{s} {n(v)}kg' for s,v in targets.items()]
        values.extend(f'{s} 연평균 {n(rate)}kg/년' for s,rate in work.get('average_targets',{}).items())
        inputs.append(EquationValue('최소 목표',' · '.join(values)))
    conditions=[f'{name} ≥ {n(row["floor"])}{row.get("unit", "")}' for name,row in rows.items() if row['floor']]
    if 'site_cap' in fields:
        conditions.insert(0,f"사업장 ≤ {n(fields['site_cap'])}곳")
    if 'industry_cap' in fields:
        conditions.insert(0,f"산업시설 ≤ {n(fields['industry_cap'])}곳")
    if conditions:
        inputs.append(EquationValue('실행 조건',' · '.join(conditions)))
    if not plans:
        return inputs,[EquationValue('확인할 조건',' '.join(work['questions']))],[EquationValue('후보 근거',f'{len(rows)}개 후보의 사용 조건을 확인합니다.')]
    outputs=[]
    for plan in plans:
        if plan['feasible']:
            effects=' · '.join(f'{s} {n(v)}'+('kg' if v is not None else '') for s,v in plan['totals'].items())
            base=f"{n(plan['cost'])}원 · {effects} · 사업장 {n(plan['site_count'])}곳"
            if years:=fields.get('years'):
                for pollutant in work.get('average_targets',{}):
                    if (value:=plan['totals'].get(pollutant)) is not None:
                        base+=f' · {pollutant} 연평균 {n(value/years)}kg/년'
            base+=' · '+plan_status(plan,work)
        else:
            base=plan_status(plan,work)
        outputs.append(EquationValue(plan['label'],base))
    if not chosen or not chosen['feasible']:
        if blocking:=(chosen or {}).get('blocking'):
            reason=evidence_text(blocking)
            return inputs,[EquationValue('계산에 필요한 자료',reason)],outputs
        constraints=[spend_check(fields),*conditions]
        minima=(chosen or {}).get('applied_minima',targets if chosen in plans[:1] else {})
        constraints.extend(f'{s} ≥ {n(v)}kg' for s,v in minima.items())
        return inputs,[EquationValue('모든 후보 조합의 검사 조건',' · '.join(constraints))],outputs
    qty={name:count for name,count in chosen['quantities'].items() if count}
    allocations=' · '.join(f'{name} {count}{rows[name]["unit"]}' for name,count in qty.items())
    inputs.append(EquationValue('선택 물량 · '+chosen['label'],allocations or '선택 0'))
    for name in (tuple(qty) if fields.get('catalog_mode') else tuple(qty)[:3]):
        row=rows[name]
        coeffs=' · '.join(f'{s} {n(v)}'+('kg' if v is not None else '') for s in species for v in (row['effects'].get(s),))
        annual=' · 연간 감축 계수' if row.get('effect_basis')=='annual' else ''
        inputs.append(EquationValue(name+' 단위당',f"{n(row['cost'])}원 · {coeffs}{annual}"))
        if 'reference_capacity' in row:
            inputs.append(EquationValue(name+' 공개자료',row['source']))
            inputs.append(EquationValue(name+' 적용 가정',row['assumption']))
    scale,unit=(1_000_000,'백만원') if compact_cost else (1,'원')
    cost_terms=[f"{count} × {n(rows[name]['cost']/scale)}" for name,count in qty.items()]
    amount=sum(count*rows[name]['cost'] for name,count in qty.items())/scale
    cost=_substitution('선택 조합 비용',cost_terms,amount,chosen['cost']/scale,unit)
    cost_proof=(cost.expression+'\n지출 조건 '+spend_check(fields,n(chosen['cost']/scale)+unit,scale=scale,unit=unit)
                if 'budget_min' in fields else spend_check(fields,cost.expression,scale=scale,unit=unit))
    equations=[EquationValue(cost.label,cost_proof)]
    for s in ([chosen['primary'],*(s for s in species if s!=chosen['primary'])]
              if fields.get('decision') else species):
        if missing:=[name for name in qty if rows[name]['effects'].get(s) is None]:
            equations.append(EquationValue(s+' 기간 누계',', '.join(missing)+f' {s} 계수가 없어 합계를 보류'))
            continue
        factors=[(count,rows[name]['effects'][s],rows[name]['period_factor']) for name,count in qty.items()]
        terms=[f'{count} × {n(value)}'+(f' × {n(years)}' if years!=1 else '') for count,value,years in factors]
        cell=_substitution(s+' 기간 누계',terms,fsum(count*value*years for count,value,years in factors),chosen['totals'][s],'kg')
        if s in targets:
            relation='≥' if chosen['margins'][s]>=0 else '<'
            cell=EquationValue(cell.label,cell.expression+f' {relation} 목표 {n(targets[s])}kg')
        if conversion:=average_goal_conversion(work,fields.get('years'),s):
            cell=EquationValue(cell.label,cell.expression+'\n연평균 목표 환산 '+conversion)
        equations.append(cell)
    if fields.get('catalog_mode'):
        equations.append(EquationValue('배분 기준','각 실행안의 감축 하단 × 정수 물량 · 산업시설 합계 ≤ '
                                      +str(fields.get('industry_cap',2))+'곳 · 같은 대상의 중복 산정 제외 가정'))
        if 'diesel_cap' in fields:
            from clicomap.planning.program_references import DIESEL
            used = ' + '.join(str(qty.get(k,0)) for k in DIESEL)
            equations.append(EquationValue('조기폐차 + DPF',f"{used} ≤ {fields['diesel_cap']}대"))
    counts=[count for name,count in qty.items() if rows[name]['sector'] in SITE_SECTORS and
            (not fields.get('catalog_mode') or rows[name]['unit']=='곳')]
    if 'site_cap' in fields:
        cell=_substitution('선택 사업장 수',[n(count) for count in counts],sum(counts),chosen['site_count'],'곳')
        equations.append(EquationValue(cell.label,cell.expression+f" ≤ {n(fields['site_cap'])}곳"))
    if 'industry_cap' in fields:
        counts=[count for name,count in qty.items() if rows[name]['sector']=='industrial']
        cell=_substitution('선택 산업시설 수',[n(count) for count in counts],sum(counts),chosen['industry_count'],'곳')
        equations.append(EquationValue(cell.label,cell.expression+f" ≤ {n(fields['industry_cap'])}곳"))
    if floors:=[f"{name} {qty[name]}{rows[name]['unit']} ≥ {n(row['floor'])}{rows[name]['unit']}" for name,row in rows.items() if row['floor']]:
        equations.append(EquationValue('필수 후보 검사',' · '.join(floors)))
    available=spend_limits(fields)[1]-chosen['cost']
    outputs.append(EquationValue(chosen['label']+' 예산 잔액',f'{n(available)}원'))
    return inputs,equations,outputs


def summary_columns(result,columns,amendments=()):
    inputs,equations,outputs=columns
    work=result['document']['work']
    priorities=('예산과 기간','우선 비교 기준','최소 목표','실행 조건')
    first=[row for label in priorities for row in inputs if row.label==label]
    mode,foci=decision_parts(work.get('decision',''))
    amended,edit_equations=_amendments(result,amendments)
    if work.get('budget_cases') and work['plans']:
        applied,calculation,values=_budget_proof(result,inputs)
        return _insert_amendments(applied,amended),[*edit_equations,*calculation],values
    if work['plans'] and len(foci)>1:
        fields=result['adapter_request']['fields']
        include_cost=('budget_relation' in fields or 'budget_min' in fields or
                      any((item['key']=='budget' or item['key'].endswith(':cost'))
                          and fields.get(item['key'])==item['value'] for item in amendments))
        applied,calculation,values=_separate_proof(result,first,work['plans'][:len(foci)+(mode=='compare')],
                                                  include_cost=include_cost)
        return _insert_amendments(applied,amended),[*edit_equations,*calculation],values
    selected=next((row.label.removeprefix('선택 물량 · ') for row in inputs if row.label.startswith('선택 물량 · ')),None)
    if selected is None and (plans:=result['document']['work']['plans']):
        selected=plans[0]['label']
    primary=[row for row in outputs if row.label==selected]
    others=[row for row in outputs if row.label!=selected]
    first.extend(row for row in inputs if row.label.startswith('선택 물량 · '))
    return _insert_amendments(first,amended),[*edit_equations,*equations[:4]],([*primary,*others])[:3]


def _budget_proof(result,reference):
    work=result['document']['work']
    fields=result['adapter_request']['fields']
    plans=work['plans']
    profiles=work.get('case_profiles')
    if profiles or len(plans)>4 or len(plans)>2 and any(plan.get('case_limits') for plan in plans):
        label=next((row.expression for row in reference if row.label=='선택 비교안'),None)
        selected=next((plan for plan in plans if plan['label']==label),plans[0])
        if profiles:
            def focus(plan):
                return 'min_cost' if plan['criterion'].endswith('최소 비용') else plan['primary']

            grouped={position:[] for position in range(1,len(work['budget_cases'])+1)}
            for plan in plans:
                grouped[case_index(work,plan)].append(plan)
            plans=[next((plan for plan in group if focus(plan)==focus(selected)),group[0] if group else None)
                   for group in grouped.values()]
        else:
            plans=[plan for plan in plans if plan['criterion']==selected['criterion']]
    common=f"{fields['region_name']} · {n(fields['years'])}년 · {SCOPES[fields['scope']]}"
    if work['targets']:
        common+=' · '+' · '.join(f'{s} {n(value)}kg' for s,value in work['targets'].items())
    for s,rate in work.get('average_targets',{}).items():
        common+=f' · {s} 연평균 {n(rate)}kg/년'
    if 'site_cap' in fields:
        common+=f" · 기본 사업장 ≤ {n(fields['site_cap'])}곳" if any(plan.get('case_limits') for plan in work['plans']) else f" · 사업장 ≤ {n(fields['site_cap'])}곳"
    if 'industry_cap' in fields:
        label='기본 산업시설' if any('industry_cap' in plan.get('case_limits',{}) for plan in work['plans']) else '산업시설'
        common+=f" · {label} ≤ {n(fields['industry_cap'])}곳"
    common+=''.join(f' · {name} ≥ {n(row["floor"])}{row.get("unit", "")}' for name,row in work['rows'].items() if row['floor'])
    inputs=[EquationValue('공통 조건',common)]
    equations,outputs=[],[]
    entries=enumerate(plans,1) if profiles else ((case_index(work,plan),plan) for plan in plans)
    for position,plan in entries:
        profile=case_profile(work,position)
        prices=' · '.join(unit_cost_text(name,value) for name,value in case_unit_costs(work,position).items())
        if plan is None:
            heading=f'{case_title(work,position)} · 입력 확인'
            inputs.append(EquationValue(heading,'\n'.join(filter(None,(goal_text(profile['targets']),prices)))))
            equations.append(EquationValue(heading,' '.join(profile['questions'])))
            outputs.append(EquationValue(heading,'조건 확인 대기'))
            continue
        detail,calculation,result_values=columns(result,plan['label'],compact_cost=True)
        criterion=plan['criterion'].split(' · ')[0] if not plan['criterion'].endswith('최소 비용') else '최소 비용'
        heading=f'{case_title(work,position)} · {criterion}'
        qty=next((row.expression for row in detail if row.label=='선택 물량 · '+plan['label']),plan_status(plan,work))
        scoped=case_limits(fields,position)
        limits=' · '.join(cap_text(key,value) for key,value in scoped.items())
        varied={s:v for s,v in profile['targets'].items() if s not in work['targets']} if profile else {}
        if profile and profile['targets']!=work['targets']:
            limits=' · '.join(filter(None,(goal_text(varied),limits)))
        elif profile and any(set(case['targets'])-set(work['targets']) for case in profiles):
            limits=' · '.join(filter(None,('공통 감축 하한 적용' if work['targets'] else '감축 하한 없음',limits)))
        inputs.append(EquationValue(heading,'\n'.join(filter(None,(qty,prices,limits)))))
        selected=calculation[:1]
        if plan['feasible']:
            names={plan['primary']+' 기간 누계'}
            if varied:
                extra=next((s+' 기간 누계' for s in varied if s!=plan['primary']),None)
                if extra:
                    names.add(extra)
            names.update({'site_cap':'선택 사업장 수','industry_cap':'선택 산업시설 수'}[key] for key in scoped)
            selected.extend(row for row in calculation if row.label in names)
        equations.append(EquationValue(heading,'\n'.join(row.expression for row in selected)))
        outputs.append(EquationValue(heading,next(row.expression for row in result_values if row.label==plan['label'])))
    return inputs,equations,outputs


def _amendments(result,amendments):
    request=result['adapter_request']
    fields=request['fields']
    rows=result['document']['work']['rows']
    applied,calculations=[],[]
    for item in amendments:
        key,value=item['key'],item['value']
        if key not in fields or fields[key]!=value:
            continue
        if key in ('budget','budget_min'):
            title,suffix=('총예산' if key=='budget' else '최소 지출'),'원'
        else:
            _,name,field=key.split(':',2)
            unit=rows[name].get('unit','단위')
            detail={'cost':'단위 비용','capacity':'가능 수량','unit':'실행 단위'}.get(field,field+' 감축계수')
            title,suffix=f'{name} {detail}',{'cost':f'원/{unit}','capacity':unit,'unit':''}.get(field,f'kg/{unit}')
        display=(n(value)+suffix if type(value) in (int,float) else n(value) if value is None else value)
        applied.append(f'{title} {display}')
        if (edit:=item.get('operation')) and item['quote'] in request['question']:
            raw=Decimal(str(edit['base']))
            operand=Decimal(str(edit['operand']))
            scale=edit['action']=='scale'
            computed=raw*operand if scale else raw+operand
            if edit['unit']==suffix and float(computed)==value:
                sign='×' if scale else '−' if operand<0 else '+'
                modifier=n(abs(operand))+('' if scale else suffix)
                calculations.append(f'{title} {n(raw)}{suffix} {sign} {modifier} = {display}')
        elif (conversion:=item.get('conversion')) and item['quote'] in request['question'] and item.get('unit')==suffix:
            original=Decimal(str(conversion['value']))
            factor=Decimal(str(conversion['factor']))
            if float(original*factor)==value:
                calculations.append(f'{title} {n(original)}{conversion["unit"]} × {n(factor)}kg/톤 = {display}')
    applied_row=EquationValue('이번에 적용한 변경', ' · '.join(applied)) if applied else None
    edit_equations=[EquationValue('변경값 계산',' · '.join(calculations))] if calculations else []
    return applied_row,edit_equations


def _insert_amendments(inputs,amended):
    return [*inputs[:1],amended,*inputs[1:]] if amended else inputs


def _separate_proof(result,common,plans,*,include_cost):
    inputs=[row for row in common if row.label in ('예산과 기간','최소 목표')]
    conditions=next((row.expression for row in common if row.label=='실행 조건'),None)
    if conditions:
        if len(plans)>=4:
            inputs[0]=EquationValue(inputs[0].label,inputs[0].expression+' · '+conditions)
        else:
            inputs.append(EquationValue('실행 조건',conditions))
    equations,outputs=[],[]
    for plan in plans:
        label=plan['label']
        detail,calculation,result_values=columns(result,label)
        quantity=next((row.expression for row in detail if row.label.startswith('선택 물량 · ')),
                      '자료 확인 중' if plan.get('blocking') else '선택 가능 조합 없음')
        if plan['feasible'] and plan.get('omitted'):
            quantity+=' · 제외 '+', '.join(plan['omitted'])
        inputs.append(EquationValue(label,quantity))
        objective='선택 조합 비용' if label.endswith('최소 비용') else plan['primary']+' 기간 누계'
        primary=next((row.expression for row in calculation if row.label==objective),calculation[0].expression)
        if include_cost and plan['feasible'] and objective!='선택 조합 비용':
            cost=next(row.expression for row in calculation if row.label=='선택 조합 비용')
            primary+='\n비용 '+cost
        if objective=='선택 조합 비용':
            primary+=''.join('\n'+part for row in calculation for part in row.expression.splitlines()
                             if part.startswith('연평균 목표 환산'))
        if industry:=next((row.expression for row in calculation if row.label=='선택 산업시설 수'),None):
            primary+='\n산업시설 '+industry
        equations.append(EquationValue(label,primary))
        outputs.append(next(row for row in result_values if row.label==label))
    return inputs,equations,outputs
