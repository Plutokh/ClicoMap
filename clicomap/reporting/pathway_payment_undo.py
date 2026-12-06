"""Show the scoped before/after payment conditions and current engine allocation."""

from collections import defaultdict
from math import fsum

from clicomap.assistant.pathway_payment_edits import COST_NAMES
from clicomap.assistant.pathway_payment_shares import pct
from clicomap.assistant.pathway_payment_undo import current

from .worked_model import EquationValue, _n


def records(doc):
    plan=doc['request']
    changes=current(plan)
    if not changes:
        return
    indices={row['month']:index for index,row in enumerate(doc['monthly'])}
    policies={row['id']:row['name'] for row in plan['policies']}
    accounts={row['id']:row['name'] for row in plan['funds']}
    paid=defaultdict(list)
    for row in doc['allocation_ledger']:
        paid[row['policy'],row['component'],row['month']].append((row['fund'],row['payment_krw']))
    shortage={(row['policy'],row['component'],row['month']):row['gap_krw']
              for row in doc['violations'] if row['kind']=='unfunded_component'}
    excess={(row['policy'],row['component'],row['month']):row['gap_krw']
            for row in doc['violations'] if row['kind']=='excess_component_payment'}
    for change in changes:
        pid,cost=change['policy'],change['cost']
        cells=[(pid,cost,indices[month]) for month in change['months']]
        by_fund=defaultdict(list)
        for cell in cells:
            for fid,amount in paid.get(cell,()):
                by_fund[fid].append(amount)
        now={fid:fsum(amounts) for fid,amounts in by_fund.items()}
        previous=change['comparison_accounts']
        spent=fsum(now.values())
        gap=fsum(shortage.get(cell,0.) for cell in cells)
        over=fsum(excess.get(cell,0.) for cell in cells)
        required=spent+gap-over

        def describe(rates):
            return ', '.join(f'{accounts.get(fid,fid)} {pct(part)}' for fid,part in rates.items()) or '사용자 지정 분담 없음'

        funding_lines=[f'{accounts.get(fid,fid)} {_n(previous.get(fid,0.),2)}원 → {_n(now.get(fid,0.),2)}원'
                       for fid in sorted(previous.keys()|now.keys()) if previous.get(fid) or now.get(fid)]
        worked=' · '.join(f'{accounts[fid]} {_n(required,2)}원 × {pct(part)} = {_n(required*part,2)}원'
                           for fid,part in change['after'].items())
        yield dict(정책=policies[pid],비용=COST_NAMES[cost],월=', '.join(change['months']),
                   변경='이전 비율 복원' if change['after'] else '사용자 지정 분담 해제',
                   변경전=describe(change['before']),현재=describe(change['after']),
                   변경전지급_원=change['comparison_paid'],현재지급_원=spent,현재미지급_원=gap,재원별지급전후=' · '.join(funding_lines),
                   현재필요비용_원=required,현재초과지급_원=over,비율대입식=worked,
                   복원기준기록=change.get('restore_revision'))


def with_payment_undo(result,columns):
    inputs,formulas,outputs=[],[],[]
    for row in records(result['document']):
        title=f"{row['정책']} · {row['비용']} · {row['월']} · {row['변경']}"
        inputs.append(EquationValue(title,'변경 전 '+row['변경전']))
        basis=f"계산 기록 {row['복원기준기록']}의 조건" if row['복원기준기록'] is not None else '현재 비용의 사용자 지정 조건 해제'
        if row['현재']=='사용자 지정 분담 없음':
            applied=f"지급 {_n(row['현재지급_원'],2)}원 + 미지급 {_n(row['현재미지급_원'],2)}원"
            if row['현재초과지급_원']:
                applied+=f" − 초과 지급 {_n(row['현재초과지급_원'],2)}원"
            method=f"기존 계정별 예산과 사용 범위로 비용을 다시 배분\n필요비용 {_n(row['현재필요비용_원'],2)}원 = {applied}"
        else:
            method='복원 비율로 계정별 필요액 계산\n'+row['비율대입식']
        formulas.append(EquationValue(title,f"{basis}\n{row['변경전']} → {row['현재']}\n{method}"))
        totals=f"변경 전 지급 {_n(row['변경전지급_원'],2)}원 → 이번 분석 지급 {_n(row['현재지급_원'],2)}원"
        breakdown=row['재원별지급전후']
        unpaid=f"이번 분석 미지급 {_n(row['현재미지급_원'],2)}원"
        outputs.append(EquationValue(title,'\n'.join(line for line in (totals,breakdown,unpaid) if line)))
    return [*inputs,*columns[0]],[*formulas,*columns[1]],[*outputs,*columns[2]]
