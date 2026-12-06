"""Place verified changes to monthly inputs beside their analysis ledger values."""

from math import floor, fsum, isclose

from clicomap.assistant.pathway_monthly_edits import current, display_value
from clicomap.assistant.pathway_monthly_rates import adjusted_rate, operand_label
from clicomap.assistant.pathway_target_calendar import month_formula, shift_month

from .worked_model import EquationValue, _n


def _month_list(selected):
    runs=[]
    for month in selected:
        if runs and shift_month(runs[-1][-1],1)==month:
            runs[-1].append(month)
        else:
            runs.append([month])
    return ', '.join(run[0] if len(run)==1 else f'{run[0]}~{run[-1]}' for run in runs)


def _show_value(field, value, unit=None):
    if value is None:
        return '최적화에 맡김'
    unit=unit or ('원' if field=='budget_krw' else '%' if field in ('duty','participation') else '대·개소')
    return _n(display_value(field,value))+unit


def _settings(edit):
    field=edit['field']
    changed=edit['changes']
    prior=list(dict.fromkeys(row['old'] for row in changed if row['month'] in edit['months']))
    final=list(dict.fromkeys(edit['applied']))
    unit=edit.get('unit')
    status=f"적용 월 {_month_list(edit['months'])}\n적용값 "+', '.join(_show_value(field,value,unit) for value in final)
    if prior:
        status+=' · 변경 전 '+', '.join(_show_value(field,value,unit) for value in prior)
    if rate:=edit.get('rate'):
        status+=f"\n요청한 {operand_label(rate)} {_n(rate['amount'],5)}"
    if daily:=edit.get('day_basis'):
        basis=', '.join(dict.fromkeys(row['basis'] for row in daily))
        status+=f"\n지정 가동일 {daily[0]['days']}일 · {basis}"
    if outside:=len(set(row['month'] for row in changed)-set(edit['months'])):
        status+=f'\n발주 일정으로 추가 조정된 월 {outside}개'
    if dates:=list(dict.fromkeys(item['base'] for item in edit['calendar'] if item['kind'].startswith('clock'))):
        status+='\n대화 기준일 '+', '.join(dates)
    return status


def _rate_formulas(edit):
    if daily:=edit.get('day_basis'):
        return '\n'.join(f"{row['month']} · {_n(row['days'])}일 ÷ 기준 {_n(row['base_days'])}일 = {_n(row['value'],6)} ({_n(row['value']*100,4)}%)"
                         for row in daily)
    if not (rate:=edit.get('rate')):
        return ''
    groups={}
    for month,old,new in zip(edit['months'],edit['before_rates'],edit['applied'],strict=True):
        if not isclose(adjusted_rate(old,rate),new,rel_tol=0,abs_tol=1e-12):
            raise ValueError('증감 계산과 월별 계획의 비율이 다릅니다.')
        groups.setdefault((old,new),[]).append(month)
    amount=_n(rate['amount'],5)
    expressions=[]
    for (old,new),selected in groups.items():
        base=_n(display_value(edit['field'],old),5)
        value=_n(display_value(edit['field'],new),5)
        operator={'add':f'+ {amount}%p','subtract':f'− {amount}%p','increase_percent':f'× (1 + {amount}/100)',
                  'decrease_percent':f'× (1 − {amount}/100)','set_percent':f'× ({amount}/100)','multiply':f'× {amount}'}[rate['method']]
        expressions.append(f'{_month_list(selected)} · {base}% {operator} = {value}%')
    return '\n'.join(expressions)


def _effect(doc, edit, entries, indices, policies):
    field=edit['field']
    original=edit['applied']
    if field=='budget_krw':
        total=fsum(original)
        lead=(f'{_n(original[0])}원 × {len(indices)}개월' if len(set(original))==1
              else '선택 월에 입력한 교부액의 합계')
        formula=f'{lead} = {_n(total)}원'
        used=fsum(row['budget_krw'] for row in entries)
        spending=fsum(row['spend_krw'] for row in entries)
        if used!=total and any(event.get('triggered') for event in doc.get('branch_events',())):
            formula+=f'\n조건부 예산 규칙 반영 후 선택 월 교부액 {_n(used)}원'
        return formula,f'분석 원장 교부액 {_n(used)}원 · 전체 정책 지출 {_n(spending)}원'
    if field=='duty':
        factors=' · '.join(f'{_n(display_value(field,value))}% ÷ 100 = {_n(value)}' for value in dict.fromkeys(original))
        operating=fsum(row['operation_krw'] for row in entries)
        output=f'전체 정책 운전비 {_n(operating,2)}원'
        species=doc['request']['goal']
        if len(entries)==1 and not (effect:=entries[0]['effects'][species])['unknown_policies']:
            output+=f" · 전체 정책 {species} 당월 감축 {_n(effect['known_low_kg'])}kg"
        return '월별 코호트 운전계수\n'+factors,output
    pid=edit['policy']
    count=sum(row['new_units'][pid] for row in entries)
    if field=='orders':
        if edit.get('unit')=='일':
            policy=policies[pid]
            first=indices[0]
            cost=policy['opex_krw'][first]*policy['duty'][first]*original[0]
            step=f"{entries[0]['month']} · {original[0]}일 × {_n(policy['opex_krw'][first])}원/일 × {_n(policy['duty'][first])} = {_n(cost,2)}원"
            return step,f"분석 원장 작업 {count}일 · 선택 월 전체 정책 운전비 {_n(fsum(row['operation_krw'] for row in entries),2)}원"
        return f'선택 월의 고정 발주량 합계 {sum(value or 0 for value in original)}대·개소',f'분석 원장 발주 {count}대·개소'
    policy=policies[pid]
    first=indices[0]
    cap,part=policy['capacity'][first],policy['participation'][first]
    limit=f'첫 적용 월의 발주 한도\n⌊{cap} × {_n(part)}⌋ = {floor(cap*part+1e-10)}대·개소'
    return limit,f'선택 월의 분석 원장 발주 {count}대·개소'


def with_month_edits(result, columns):
    doc=result['document']
    plan=doc['request']
    changes=current(plan)
    if not changes:
        return columns
    grid={row['month']:index for index,row in enumerate(doc['monthly'])}
    policies={row['id']:row for row in plan['policies']}
    inputs,formulas,findings=[],[],[]
    for edit in reversed(list(changes.values())):
        selected=edit['months']
        indices=[grid[month] for month in selected]
        entries=[doc['monthly'][index] for index in indices]
        label=edit['label']+' · '+_month_list(selected)
        calendar='\n'.join(dict.fromkeys(month_formula(item,item['to']) for item in edit['calendar']))
        step,outcome=_effect(doc,edit,entries,indices,policies)
        if doc['status']=='diagnostic_no_feasible_plan':
            outcome+=' · 제약을 충족하지 못한 진단안'
        inputs.append(EquationValue(label,_settings(edit)))
        formulas.append(EquationValue(label,'\n\n'.join(value for value in (calendar,_rate_formulas(edit),step) if value)))
        findings.append(EquationValue(label,outcome))
    return [*inputs,*columns[0]],[*formulas,*columns[1]],[*findings,*columns[2]]
