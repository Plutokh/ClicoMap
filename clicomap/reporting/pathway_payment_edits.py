"""Show the same scoped payments as the analysis ledger in the calculation record."""

from math import fsum, isclose

from clicomap.assistant.pathway_payment_edits import COST_NAMES, current, entry_shares
from clicomap.assistant.pathway_payment_shares import pct
from clicomap.assistant.pathway_target_calendar import month_formula
from clicomap.planning.financing_contracts import is_payment_rule

from .pathway_month_edits import _month_list
from .worked_model import EquationValue, _n


def with_payment_edits(result,columns):
    doc=result['document']
    plan=doc['request']
    edits=current(plan)
    if not edits:return columns
    rules=plan['financing']['matching']
    ledger={(row['policies'][0],row['components'][0],row['from_month']):row for row in doc['matching_ledger']
            if is_payment_rule(rules[row['rule']])}
    allocations={(row['fund'],row['policy'],row['component'],row['month']):row['payment_krw'] for row in doc['allocation_ledger']}
    indices={row['month']:index for index,row in enumerate(doc['monthly'])}
    names={row['id']:row['name'] for row in plan['policies']}
    accounts={row['id']:row['name'] for row in plan['funds']}
    inputs,formulas,outputs=[],[],[]
    for entry in reversed(list(edits.values())):
        shares=entry_shares(entry)
        cells=[(pid,cost,indices[month]) for pid in entry['policies'] for cost in entry['components'] for month in entry['months']]
        rows=[ledger[cell] for cell in cells]
        required=fsum(row['required_cost_krw'] for row in rows)
        payments={fid:fsum(allocations.get((fid,*cell),0.) for cell in cells) for fid in shares}
        paid=fsum(payments.values())
        gap=fsum(row['unpaid_krw'] for row in rows)
        if not (isclose(paid,fsum(row['payment_krw'] for row in rows),rel_tol=1e-10,abs_tol=.01)
                and isclose(required,paid+gap,rel_tol=1e-10,abs_tol=.01)
                and all(isclose(value,fsum(row['payments'][fid] for row in rows),rel_tol=1e-10,abs_tol=.01)
                        for fid,value in payments.items())):
            raise ValueError('지정 지급처의 비용별 원장과 미지급 합계가 다릅니다.')
        title=entry['name']+' 지급 · '+_month_list(entry['months'])
        if subject:=entry.get('policy_label'):title=subject+' · '+title
        policy=', '.join(names[pid] for pid in entry['policies'])
        cost=', '.join(COST_NAMES[c] for c in entry['components'])
        payer=', '.join(f'{accounts[fid]} {pct(share)}' for fid,share in shares.items())
        remaining=entry.get('remaining_share_account')
        change=entry.get('share_change',{})
        source_months=change.get('copy_from')
        if source_months:
            payer+=f' · {_month_list(source_months)} 적용값 재사용'
        elif remaining in shares:
            payer+=f' · {accounts[remaining]} 몫은 잔여분으로 계산'
        inputs.append(EquationValue(title,f'{policy} · {cost}\n{payer} · 사용자 시나리오'))
        calendar=list(dict.fromkeys(month_formula(basis,basis['to']) for basis in entry['calendar']))
        if change:
            if source_months:
                origin=f'{change["copy_policy"]} · {change["copy_cost"]} · ' if change.get('copy_policy') else ''
                calendar.append(f'{origin}{_month_list(source_months)} 분담률 → {_month_list(entry["months"])}에 적용')
            for fid in change.get('accounts',()):
                previous=change['before'].get(fid)
                if 'delta_points' in change:
                    delta=change['delta_points']
                    operator='−' if delta < 0 else '+'
                    calendar.append(f'{accounts[fid]} 분담률 = {pct(previous)} {operator} {pct(abs(delta)/100)}p = {pct(shares[fid])}')
                elif previous is not None:
                    calendar.append(f'{accounts[fid]} 분담률 {pct(previous)} → {pct(shares[fid])} (사용자 입력)')
        status='적용 지출 없음' if required<=.01 else '지급 부족' if gap>.01 else '지급처 조건 충족'
        if len(shares)>1:
            needs={fid:required*share for fid,share in shares.items()}
            shortages={fid:max(0.,needs[fid]-payments[fid]) for fid in shares}
            if not isclose(fsum(shortages.values()),gap,rel_tol=1e-10,abs_tol=.01):
                raise ValueError('계정별 분담 부족액의 합계가 분석 원장과 다릅니다.')
            lines=[f'{accounts[fid]} · 필요비용 {_n(required,2)}원 × {pct(share)} = {_n(needs[fid],2)}원'
                   for fid,share in shares.items()]
            if remaining in shares and not source_months:
                portion=' − '.join(pct(share) for fid,share in shares.items() if fid!=remaining)
                lines.insert(0,f'{accounts[remaining]} 분담률 = 100% − {portion} = {pct(shares[remaining])}')
            formulas.append(EquationValue(title,'\n'.join([*calendar,*lines])))
            ledger_lines=[f'{accounts[fid]} · 지급 {_n(payments[fid],2)}원 · 미지급 {_n(shortages[fid],2)}원' for fid in shares]
            outputs.append(EquationValue(title,'\n'.join([*ledger_lines,status])))
            continue
        lines=[*calendar,f'필요비용 {_n(required,2)}원 × 100% = {_n(required,2)}원',
               f'필요비용 {_n(required,2)}원 − 지정 계정 지급 {_n(paid,2)}원 = 미지급 {_n(gap,2)}원']
        formulas.append(EquationValue(title,'\n'.join(lines)))
        outputs.append(EquationValue(title,f'분석 원장 지정 계정 지급 {_n(paid,2)}원 · 미지급 {_n(gap,2)}원\n{status}'))
    return [*inputs,*columns[0]],[*formulas,*columns[1]],[*outputs,*columns[2]]
