"""Choose integer connection sessions under a shared feeder and budget."""

from decimal import Decimal, ROUND_HALF_UP
from math import fsum, isfinite

from clicomap.scenarios.emission_inventory import SPECIES

from .portfolio_optimizer import solve


SLOTS={'day':'낮','night':'야간'}
DEVICES={'ship':('선박','척'),'vehicle':('차량','대')}
SCOPES={'energy':'추가 전력량요금', 'operating':'전력량요금과 기타 연결비'}
SCENARIOS={'reference':'기존 단가', 'changed':'변경 단가'}
UNITS={
    'base':('기존 부하','kW'), 'limit':('공동 인입 한도','kW'), 'hours':('운영시간','시간'),
    'tariff':('기존 전력량 단가','원/kWh'), 'changed':('변경 전력량 단가','원/kWh'),
    'ship_cap':('동시접속 선박 한도','척'), 'peak':('단위당 최대 부하','kW'), 'energy':('단위당 에너지','kWh'),
    'count':('가용 접속 수',''), 'effect':('단위당 직접 감축','kg'), 'fee':('단위당 기타 연결비','원'),
    'budget':('예산','원'), 'days':('반복 운영일','일'),
}


def field_spec(key):
    *prefix,field=key.split(':')
    label,unit=UNITS.get(field,(field,''))
    if prefix:
        parts=[SLOTS[prefix[0]]]
        if len(prefix)==2:
            policy,unit_count=DEVICES[prefix[1]]
            parts.append(policy)
            if field=='count':
                unit=unit_count
        return ' '.join((*parts,label)),unit
    return label,unit


def _dec(value):
    return Decimal(str(value))


def power_units(value):
    return int(_dec(value)*1000)


def _slot_fields(fields,slot):
    result={key.removeprefix(slot+':'):value for key,value in fields.items()
            if key.startswith(slot+':') and key.count(':')==1}
    if 'limit' not in result and 'limit' in fields:
        result['limit']=fields['limit']
    return result


def _devices(fields,slot):
    return {device:{key.removeprefix(f'{slot}:{device}:'):value for key,value in fields.items() if key.startswith(f'{slot}:{device}:')}
            for device in DEVICES}


def validate(fields):
    for key,value in fields.items():
        field=key.rsplit(':',1)[-1]
        if field in UNITS:
            upper=3650 if field=='days' else 24 if field=='hours' else 1e12 if field=='budget' else 10**7 if field=='fee' else 10**6
            low=1 if field=='days' else -1e6 if field=='effect' else 0
            if type(value) not in (float,int) or not isfinite(value) or not low<=value<=upper:
                raise ValueError(field_spec(key)[0]+'의 값과 단위를 확인해 주세요.')
            if field in ('days','budget','count','ship_cap','fee') and int(value)!=value:
                raise ValueError(field_spec(key)[0]+'은 정수로 알려주세요.')
            if field in ('peak','limit','base') and _dec(value)*1000!=power_units(value):
                raise ValueError(field_spec(key)[0]+'은 0.001kW 단위까지 입력해 주세요.')
        elif key=='species' and value not in SPECIES or key=='scope' and value not in SCOPES:
            raise ValueError('직접 배출 감축 물질과 비용의 예산 범위를 확인해 주세요.')
    if sum(fields.get(slot+':hours',0) for slot in SLOTS)>24+1e-10:
        raise ValueError('낮과 야간은 겹치지 않는 구간이며 하루의 운영시간 합계는 24시간 이하여야 합니다.')
    for slot,title in SLOTS.items():
        raw=_slot_fields(fields,slot)
        for device,row in _devices(fields,slot).items():
            if row.get('count',0)>0 and ('peak' in row and row['peak']==0 or raw.get('hours')==0):
                raise ValueError(title+' '+DEVICES[device][0]+'의 접속 수를 0으로 두거나 양의 최대 부하와 운영시간을 알려주세요.')
            if {'energy','peak'}<=row.keys() and 'hours' in raw and _dec(row['energy'])>_dec(row['peak'])*_dec(raw['hours']):
                raise ValueError(title+' '+DEVICES[device][0]+'의 에너지가 최대 kW × 운영시간을 넘습니다. kW와 kWh를 확인해 주세요.')
            if row.get('count',0)>0 and row.get('energy')==0:
                raise ValueError(title+' '+DEVICES[device][0]+'에 양의 이용 kWh를 입력하거나 가용 접속 수를 0으로 설정해 주세요.')


def update(previous,changes):
    fields={**previous,**changes}
    if 'species' in previous and 'species' in changes and previous['species']!=changes['species']:
        for key in previous:
            if key.endswith(':effect') and key not in changes:
                fields.pop(key,None)
    for slot in SLOTS:
        if slot+':hours' in changes and slot+':hours' in previous and changes[slot+':hours']!=previous[slot+':hours']:
            for device in DEVICES:
                for field in ('energy','effect'):
                    key=f'{slot}:{device}:{field}'
                    if key not in changes:
                        fields.pop(key,None)
        key=slot+':base'
        if key in changes and changes[key]!=previous.get(key) and slot+':source' not in changes:
            fields.pop(slot+':source',None)
    if changes.get('clear_tariff'):
        for slot in SLOTS:
            fields.pop(slot+':changed',None)
        fields.pop('tariff_review',None)
        fields.pop('demand_review',None)
    fields.pop('clear_tariff',None)
    if 'scope' in changes and 'scope' in previous and changes['scope']!=previous['scope'] and 'budget' not in changes:
        fields.pop('budget',None)
    return fields


def _prepare(fields):
    """Retain physical feasibility even when the financial record is incomplete."""
    slots,missing_power,missing_cost,missing_effect={},{},{},{}
    for slot,title in SLOTS.items():
        raw=_slot_fields(fields,slot)
        devices=_devices(fields,slot)
        power_gaps=[UNITS[key][0] for key in ('base','limit') if key not in raw]
        cost_gaps=[]
        effect_gaps=[]
        for device,row in devices.items():
            name=DEVICES[device][0]
            count=row.get('count')
            if count is None:
                power_gaps.append(name+' 가용 접속 수')
                continue
            capped=min(count,raw['ship_cap']) if device=='ship' and 'ship_cap' in raw else count
            row['cap']=int(capped)
            if capped==0:
                continue
            if 'peak' not in row:
                power_gaps.append(name+' 최대 부하')
            if 'energy' not in row:
                if fields.get('constant_power') and 'hours' in raw and 'peak' in row:
                    row['energy']=float(_dec(row['peak'])*_dec(raw['hours']))
                    row['energy_basis']='constant_power'
                else:
                    cost_gaps.append(name+' 단위당 kWh 또는 일정 부하 가정')
            else:
                row['energy_basis']='entered'
            if 'effect' not in row:
                effect_gaps.append(name+' 단위당 직접 감축량')
            if fields.get('scope')=='operating' and 'fee' not in row and not fields.get('fees_zero'):
                cost_gaps.append(name+' 단위당 기타 연결비')
        if any(row.get('cap',0) for row in devices.values()) and 'tariff' not in raw:
            cost_gaps.append('기존 전력량 단가')
        if any(row.get('cap',0) for row in devices.values()) and 'hours' not in raw:
            cost_gaps.append('운영시간')
        complete=not power_gaps
        spare=(power_units(raw['limit'])-power_units(raw['base']))/1000 if {'limit','base'}<=raw.keys() else None
        if complete:
            requested=power_units(raw['base'])+sum(int(row['cap'])*power_units(row.get('peak',0)) for row in devices.values())
        else:
            requested=None
        slots[slot]=dict(raw=raw,devices=devices,complete=complete,requested=requested/1000 if requested is not None else None,spare=spare)
        for store,gaps in ((missing_power,power_gaps),(missing_cost,cost_gaps),(missing_effect,effect_gaps)):
            if gaps:
                store[title]=gaps
    return slots,missing_power,missing_cost,missing_effect


def _missing(fields,slots,power,cost,effect):
    questions=[]
    if 'region' not in fields:
        questions.append('전력 설비가 있는 시도와 시군구를 알려주세요.')
    for title,gaps in power.items():
        questions.append(f"{title}에 필요한 전력 정보는 {', '.join(gaps)}입니다.")
    basic=[label for key,label in (('species','직접 감축 물질'),('scope','예산 범위'),('budget','예산 금액'),('days','반복 운영일 수')) if key not in fields]
    if basic:
        questions.append('감축 최적안을 비교하려면 '+', '.join(basic)+'도 알려주세요.')
    for title in SLOTS.values():
        gaps=cost.get(title,[])+effect.get(title,[])
        if gaps:
            questions.append(f"{title}의 비용·성과 입력은 {', '.join(gaps)}입니다.")
    if fields.get('tariff_review') and not any('changed' in slot['raw'] for slot in slots.values()):
        questions.insert(0,'계약에서 요금이 오르는 시간대(낮 또는 야간)와 변경 단가(원/kWh)를 알려주세요.')
    if fields.get('demand_review'):
        questions.insert(0,'최대수요에 붙는 원/kW 요금은 해당 계약의 계량기간과 최대수요 자료가 필요합니다. 현재 계산은 원/kWh 전력량요금 시나리오를 비교합니다.')
    return questions


def connection_cost(energy,tariff,fee,days):
    """Per repeated connection: round once, at the evaluation-period KRW total."""
    return int(((_dec(energy)*_dec(tariff)+_dec(fee))*days).quantize(Decimal('1'),rounding=ROUND_HALF_UP))


def _optimize(fields,slots,scenario):
    days=int(fields['days'])
    species=fields['species']
    actions,limits,lines=[],{},{}
    for slot,value in slots.items():
        raw=value['raw']
        tariff=raw.get('changed',raw.get('tariff',0)) if scenario=='changed' else raw.get('tariff',0)
        weights={}
        for device,row in value['devices'].items():
            identifier=f'{slot}:{device}'
            fee=row.get('fee',0) if fields['scope']=='operating' else 0
            energy=row.get('energy',0) if row['cap'] else 0
            price=connection_cost(energy,tariff,fee,days)
            effect=(row.get('effect',0) if row['cap'] else 0)*days
            peak=power_units(row.get('peak',0))
            weights[identifier]=peak
            actions.append(dict(id=identifier,capacity=row['cap'],public_cost_krw=price,effects_kg={'declared':{species:effect}}))
            lines[identifier]=dict(slot=slot,device=device,peak=peak/1000,energy=energy,tariff=tariff,fee=fee,price=price,effect=effect)
        limits[slot]=(power_units(raw['limit'])-power_units(raw['base']),weights)
    choice=solve(actions,['declared'],budget_krw=int(fields['budget']),primary=species,resource_caps=limits,allow_free=True)
    if not choice['feasible']:
        raise ValueError('현재 예산·전력 한도에서 실행 조합을 확인할 수 없습니다.')
    for line,q in zip(lines.values(),choice['quantities'],strict=True):
        line.update(count=q,cost=q*line['price'],reduction=q*line['effect'],total_energy=q*line['energy']*days)
    peaks={slot:(power_units(value['raw']['base'])+sum(power_units(row['peak'])*row['count']
              for row in lines.values() if row['slot']==slot))/1000 for slot,value in slots.items()}
    return dict(label=SCENARIOS[scenario],lines=lines,peaks=peaks,cost=choice['public_cost_krw'],reduction=choice['worst_primary_kg'])


def assess(fields):
    validate(fields)
    slots,power,cost,effect=_prepare(fields)
    if fields.get('feeder_shared') is False:
        return dict(slots=slots,plans={},questions=['수전점이 서로 다릅니다. 각각의 전력 사용량과 인입 한도를 별도로 확인해야 합니다.'],
                    computed=False,overloaded=[])
    questions=_missing(fields,slots,power,cost,effect)
    overloaded=[SLOTS[slot] for slot,row in slots.items() if row['spare'] is not None and row['spare']<0]
    plans={}
    if overloaded:
        questions.insert(0,' · '.join(overloaded)+'의 기존 부하만으로 인입 한도를 초과합니다. 기존 부하 또는 유효 인입 한도를 확인해 주세요.')
    if fields.get('overlap'):
        questions.insert(0,'낮과 야간이 겹치면 같은 전력 사용을 두 번 셀 수 있습니다. 서로 겹치지 않는 시간대를 알려주세요.')
    complete=not (power or cost or effect or overloaded or fields.get('overlap')) and {'region','species','budget','scope','days'}<=fields.keys()
    if complete:
        plans['reference']=_optimize(fields,slots,'reference')
        if any('changed' in slot['raw'] for slot in slots.values()) and not fields.get('demand_review'):
            plans['changed']=_optimize(fields,slots,'changed')
            original=plans['reference']['lines']
            plans['changed']['original_repriced']=sum(original[key]['count']*row['price'] for key,row in plans['changed']['lines'].items())
    return dict(slots=slots,plans=plans,questions=questions,computed=bool(plans) or any(row['spare'] is not None for row in slots.values()),
                overloaded=overloaded)
