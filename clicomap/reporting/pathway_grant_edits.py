"""Trace a user-supplied grant amendment through the account ledger."""

from collections import defaultdict
from math import fsum, isclose

from clicomap.assistant.pathway_existing_grants import current
from clicomap.assistant.pathway_target_calendar import month_formula

from .pathway_month_edits import _month_list
from .worked_model import EquationValue, _n


def _amount(value):
    return f'{_n(value,2)}원'


def _grant_formulas(edit):
    amount=_amount(edit['amount'])
    additions=defaultdict(list)
    for cell in edit['changes']:
        additions[cell['before'],cell['after']].append(cell['month'])
    lines=[]
    for (previous,new),chosen in additions.items():
        operation=edit['mode']
        if operation=='set':
            change=f'{_amount(previous)} → {amount}'
        else:
            symbol='+' if operation=='add' else '−'
            change=f'{_amount(previous)} {symbol} {amount} = {_amount(new)}'
        lines.append(f'{_month_list(chosen)} · {change}')
    return lines


def with_grant_edits(result, columns):
    doc=result['document']
    plan=doc['request']
    changes=current(plan)
    if not changes:
        return columns
    ledger={(row['fund'],row['month_index']):row for row in doc['fund_ledger']}
    indices={row['month']:index for index,row in enumerate(doc['monthly'])}
    inputs,formulas,outputs=[],[],[]
    for edit in reversed(list(changes.values())):
        cells=edit['changes']
        selected=[row['month'] for row in cells]
        label=f"{edit['name']} 교부액 · {_month_list(selected)}"
        rows=[ledger[edit['account'],indices[month]] for month in selected]
        total=sum(cell['after'] for cell in cells)
        modeled=fsum(row['grant_krw'] for row in rows)
        paid=fsum(row['payment_krw'] for row in rows)
        expired=fsum(row['expired_krw'] for row in rows)
        last=rows[-1]
        previous=ledger.get((edit['account'],last['month_index']-1),{}).get('cash_krw',0.)
        ending=previous+(last['grant_krw']-last['payment_krw'])-last['expired_krw']
        if not isclose(ending,last['cash_krw'],rel_tol=1e-10,abs_tol=.01):
            raise ValueError('계정별 교부액·지급·불용을 대입한 잔액이 분석 원장과 다릅니다.')
        basis=list(dict.fromkeys(month_formula(item,item['to']) for item in edit['calendar']))
        applied='설정한 교부액' if len(cells)==1 else '선택 월에 설정한 교부액 합계'
        inputs.append(EquationValue(label,f"{applied} {_amount(total)}\n사용자 입력 · {len(cells)}개월"))
        account_parts=f"{last['month']} 잔액 · {_amount(previous)} + {_amount(last['grant_krw'])} − {_amount(last['payment_krw'])} − {_amount(last['expired_krw'])} = {_amount(last['cash_krw'])}"
        last_total=plan['budget_krw'][last['month_index']]
        other_grants=last_total-cells[-1]['after']
        month_total=f"{last['month']} 교부 계획 합계 · {_amount(cells[-1]['after'])} + 타 계정 {_amount(other_grants)} = {_amount(last_total)}"
        formulas.append(EquationValue(label,'\n'.join([*basis,*_grant_formulas(edit),month_total,account_parts])))
        output=f"분석 원장 교부액 {_amount(modeled)} · 지급 {_amount(paid)} · 불용 {_amount(expired)}\n{last['month']} 월말 잔액 {_amount(last['cash_krw'])}"
        if any(not isclose(row['grant_krw'],cell['after'],rel_tol=0,abs_tol=.01) for row,cell in zip(rows,cells,strict=True)):
            output+=' · 조건부 재원 규칙 반영'
        if doc['status']=='diagnostic_no_feasible_plan':
            output+=' · 제약을 충족하지 못한 진단안'
        elif doc['status']=='specified_plan_violates_constraints':
            output+=' · 지정안의 재정 제약 미충족'
        outputs.append(EquationValue(label,output))
    return [*inputs,*columns[0]],[*formulas,*columns[1]],[*outputs,*columns[2]]
