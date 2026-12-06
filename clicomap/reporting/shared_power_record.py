"""Show the numerical kW, cost, and direct-reduction checks for one tariff case."""

from math import fsum

from clicomap.planning.shared_power import DEVICES,SCOPES,SLOTS,connection_cost,power_units

from .shared_power import n
from .worked_model import EquationValue,_matched


def _equation(title,text,value,saved,unit):
    checked=_matched(title,text,value,saved,unit,6)
    return EquationValue(title,text+' = '+checked.analysis_value)


def columns(result,scenario=None):
    fields=result['adapter_request']['fields']
    work=result['document']['work']
    slots,plans=work['slots'],work['plans']
    plan=plans.get(scenario or ('changed' if 'changed' in plans else 'reference'))
    inputs=[EquationValue('전력 설비 지역',fields.get('region_name','지역 확인 중'))]
    days=int(fields.get('days',0))
    if plan:
        inputs.append(EquationValue('선택 단가·기간·예산',f"{plan['label']} · {days}일 · {SCOPES[fields['scope']]} {n(fields['budget'])}원"))
    equations,outputs=[],[]
    for slot,title in SLOTS.items():
        raw=slots[slot]['raw']
        spare=slots[slot]['spare']
        if spare is None:
            outputs.append(EquationValue(title+' 인입 부하','기존 부하와 한도 확인 중'))
            continue
        base,limit=(raw[item] for item in ('base','limit'))
        facts=f'기존 {n(base)}kW · 한도 {n(limit)}kW'
        if 'ship_cap' in raw:
            facts+=f" · 동시접속 최대 {n(raw['ship_cap'])}척"
        if not plan:
            inputs.append(EquationValue(title+' 인입 조건',facts))
            cell=_equation(title+' 기존 부하 차감',f'{n(limit)} − {n(base)}',limit-base,spare,'kW')
            equations.append(cell)
            outputs.append(EquationValue(title+' 기존 부하 차감 후 여유',n(spare)+'kW'))
            if (requested:=slots[slot]['requested']) is not None:
                outputs.append(EquationValue(title+' 전체 동시 요청',n(requested)+'kW'))
            continue
        lines=[plan['lines'][slot+':'+device] for device in DEVICES]
        tariff=lines[0]['tariff']
        duration=n(raw['hours'])+'시간' if 'hours' in raw else '가용 접속 0'
        inputs.append(EquationValue(title+' 인입·요금',f'{facts} · {duration} · {n(tariff)}원/kWh'))
        facts=[]
        for line in lines:
            device,unit=DEVICES[line['device']]
            row=slots[slot]['devices'][line['device']]
            energy=f"{n(line['energy'])}kWh"
            if row.get('energy_basis')=='constant_power':
                energy+=f"({n(line['peak'])}×{n(raw['hours'])})"
            facts.append(f"{device} {line['count']}{unit} × ({n(line['peak'])}kW · {energy} · {n(row.get('effect',0))}kg)")
        inputs.append(EquationValue(title+' 선정량·단위 입력',' · '.join(facts)))
        terms=' + '.join(f"{line['count']} × {n(line['peak'])}" for line in lines)
        peak=(power_units(base)+sum(line['count']*power_units(line['peak']) for line in lines))/1000
        cell=_equation(title+' 필요 인입',f'{n(base)} + {terms}',peak,plan['peaks'][slot],'kW')
        equations.append(EquationValue(cell.label,cell.expression+f' ≤ {n(limit)}kW'))
        outputs.append(EquationValue(title+' 필요 인입',f"{n(plan['peaks'][slot])}kW · 여유 {n(limit-plan['peaks'][slot])}kW"))
        costs=[]
        for line in lines:
            if not line['count']:
                continue
            charge=f"{n(line['energy'])} × {n(tariff)}"+(f" + {n(line['fee'])}" if line['fee'] else '')
            costs.append(f"{line['count']} × 반올림(({charge}) × {days})")
        equations.append(_equation(title+' 비용',' + '.join(costs) or '0',
                         sum(line['count']*connection_cost(line['energy'],tariff,line['fee'],days) for line in lines),
                         sum(line['cost'] for line in lines),'원'))
    if plan:
        live=[line for line in plan['lines'].values() if line['count']]
        reductions=' + '.join(f"{line['count']} × {n(line['effect']/days)}" for line in live) or '0'
        equations.append(_equation(fields['species']+' 직접 감축',f'({reductions}) × {days}',
                                  fsum(line['count']*line['effect'] for line in live),plan['reduction'],'kg'))
        per_slot=[sum(line['cost'] for line in plan['lines'].values() if line['slot']==slot) for slot in SLOTS]
        cost=_equation('총 비용',' + '.join(n(cost) for cost in per_slot),sum(per_slot),plan['cost'],'원')
        equations.append(EquationValue(cost.label,cost.expression+f" ≤ {n(fields['budget'])}원"))
        outputs.append(EquationValue(plan['label']+' 총 감축·비용',f"{fields['species']} {n(plan['reduction'])}kg · {n(plan['cost'])}원"))
        outputs.append(EquationValue('예산 잔액',n(fields['budget']-plan['cost'])+'원'))
        if 'original_repriced' in plan:
            outputs.append(EquationValue('기존 조합을 변경 단가로 유지',n(plan['original_repriced'])+'원'))
    elif work['questions']:
        outputs.append(EquationValue('다음으로 확인할 조건',work['questions'][0]))
    return inputs,equations,outputs
