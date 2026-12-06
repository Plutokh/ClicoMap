"""Replay comparable annual shore-power scenarios by vessel class."""

from math import isclose, isfinite

from .shore_berth import ACTIVITY_SOURCE, VESSEL_SOURCE
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'shore_priority'
TITLE = '선종별 육상전력 연결 우선순위'
METHOD = '성공 접속 횟수와 실제 전력공급 시간으로 연간 전력량을 구해 선박 직접 NOx, 전력 공급 배출과 운영비를 비교합니다.'
BPA = dict(title='부산항만공사 · 고압·저압 AMP 설치 현황',
           url='https://www.busanpa.com/index.bpa?menuCd=DOM_000000106002001004')
SHIPS = {'container':'컨테이너선','agency':'관공선','ferry':'여객선','tanker':'유조선','tug':'예인선'}
SPECS = {
    'plan': ('연간 계획 접안','회/년',1_000_000),
    'share': ('계획 대비 참여율','%',100),
    'stay': ('회당 접안시간','시간',8760),
    'wait': ('접안 후 대기','시간',8760),
    'setup': ('접속 준비','시간',8760),
    'release': ('접속 해제','시간',8760),
    'hours': ('회당 실제 접속시간','시간',8760),
    'kw': ('대체 전기부하','kW',1e6),
    'actual': ('실제 연간 육상전력 사용량','kWh/년',1e12),
    'factor': ('선내 전기생산 NOx 계수','g/kWh',1e5),
    'night': ('회당 야간 접속시간','시간',8760),
    'night_actual': ('실제 연간 야간 사용량','kWh/년',1e12),
    'fuel_price': ('회피 연료비 단가','원/kWh',1e6),
}
GLOBAL = {
    'grid': ('공통 소비단 전력 NOx 계수','g/kWh',1e5),
    'day_price': ('주간 전력 단가','원/kWh',1e6),
    'night_price': ('야간 전력 단가','원/kWh',1e6),
    'flat_price': ('단일 전력 단가','원/kWh',1e6),
    'port_capex': ('항만공사 설비비','원',1e15),
    'port_opex': ('항만공사 연간 운영비','원/년',1e15),
}
TIMES = ('stay','wait','setup','release')
ACTIVITY = ('plan','share',*TIMES,'hours','kw')
INTENTS = {'local','net','time','price','cash'}


def _field(ship, field):
    return ship+'__'+field


def label(key):
    if '__' in key:
        ship, field = key.split('__')
        return SHIPS[ship]+' '+SPECS[field][0]
    return GLOBAL[key][0]


def _duration(values):
    stay, reported = values.get('stay'), values.get('hours')
    idle = sum(values.get(key,0) for key in TIMES[1:])
    if stay is not None and idle+(reported or 0)>stay+1e-9:
        raise ValueError('같은 항차의 접안 중 대기·준비·해제와 전력공급 시간이 접안시간을 넘습니다. 서로 겹치는 구간은 한 번만 입력해 주세요.')
    if reported is not None:
        return reported
    if all(key in values for key in TIMES):
        return max(0,stay-idle)
    return None


def _vessel(values, fields):
    duration = _duration(values)
    expected_calls = values['plan']*values['share']/100 if {'plan','share'}<=values.keys() else None
    night_hours = values.get('night')
    if night_hours is not None and duration is not None and night_hours>duration:
        raise ValueError('회당 야간 전력공급 시간은 전체 접속시간 이하여야 합니다.')
    measured = 'actual' in values
    if 'night_actual' in values and not measured:
        raise ValueError('실제 연간 야간 사용량은 같은 기간에 계량한 전체 육상전력 사용량과 함께 알려주세요.')
    # A zero planned participation has no electricity use even if the per-call inputs are unknown.
    activity = (duration, expected_calls, values.get('kw'))
    energy = values['actual'] if measured else 0 if 0 in activity else (
        duration*expected_calls*values['kw'] if None not in activity else None)
    night = values.get('night_actual') if measured else (
        night_hours*expected_calls*values['kw'] if night_hours is not None and None not in activity else None)
    if energy==0 and night is None:
        night = 0
    if night is not None and energy is not None and night>energy:
        raise ValueError('연간 야간 전력 사용량을 같은 기간 전체 사용량 이내로 알려주세요.')
    if energy is None:
        return dict(duration=duration,energy=None,measured=False)
    onboard, grid_factor = values.get('factor'), fields.get('grid')
    local = energy*onboard/1000 if onboard is not None else 0 if energy==0 else None
    net = local - energy*grid_factor/1000 if local is not None and grid_factor is not None else None
    avoid = energy*values['fuel_price'] if 'fuel_price' in values else None
    bill = None
    if 'flat_price' in fields:
        bill = energy*fields['flat_price']
    elif night is not None and {'day_price','night_price'}<=fields.keys():
        bill = (energy-night)*fields['day_price']+night*fields['night_price']
    return dict(duration=duration,expected_calls=expected_calls,energy=energy,measured=measured,night=night,
                local=local,net=net,avoid=avoid,bill=bill,ship_net=avoid-bill if None not in (avoid,bill) else None)


def assess(fields):
    ships = fields['ships']
    if len(ships)!=len(set(ships)) or not 2<=len(ships)<=len(SHIPS) or not set(ships)<=SHIPS.keys():
        raise ValueError('같은 부두에서 비교할 선종을 두 가지 이상 알려주세요.')
    if fields.get('intent') not in INTENTS or fields.get('ranking','local') not in ('local','net'):
        raise ValueError('직접 배출과 전력 공급까지 포함한 배출 중 비교 기준을 확인해 주세요.')
    if 'flat_price' in fields and {'day_price','night_price'}&fields.keys():
        raise ValueError('전력량에 단일 요금을 적용할지, 주간·야간 요금을 나눌지 선택해 주세요.')
    for key,value in fields.items():
        if key in GLOBAL:
            maximum = GLOBAL[key][2]
        elif '__' in key:
            ship, field = key.split('__')
            if ship not in ships or field not in SPECS:
                raise ValueError('수정할 선종과 항목을 확인해 주세요.')
            maximum = SPECS[field][2]
        else:
            continue
        if (type(value) not in (int,float) or not isfinite(value) or not 0<=value<=maximum
                or key.endswith('__plan') and int(value)!=value):
            raise ValueError(label(key)+'의 값과 단위를 확인해 주세요.')
    inputs = {ship:{key:fields[_field(ship,key)] for key in SPECS if _field(ship,key) in fields} for ship in ships}
    rows = {ship:_vessel(values,fields) for ship,values in inputs.items()}
    effect = fields.get('ranking','local')
    values = {ship:data.get(effect) for ship,data in rows.items()}
    leaders = []
    if None not in values.values():
        maximum = max(values.values())
        leaders = [ship for ship,value in values.items() if isclose(value,maximum,rel_tol=1e-10,abs_tol=1e-9)]
    break_even = {}
    if len(ships)==2 and leaders:
        for ship in ships:
            row, info = rows[ship], inputs[ship]
            other = next(key for key in ships if key!=ship)
            if not row['measured'] and not rows[other]['measured'] and row['duration'] is not None and {'plan','kw','factor','share'}<=info.keys():
                coefficient = info['factor'] - (fields['grid'] if effect=='net' else 0)
                potential = info['plan']*row['duration']*info['kw']*coefficient/1000
                if potential>0 and info['share']!=100:
                    break_even[ship] = dict(other=other,other_kg=values[other],potential=potential,share=100*values[other]/potential)
    return dict(inputs=inputs,rows=rows,ranking=effect,leaders=leaders,break_even=break_even)


def missing(fields, work):
    intent = fields['intent']
    if intent=='time':
        keys = tuple(_field(ship,'hours') for ship,row in work['rows'].items() if row['duration'] is None)
        if not keys:
            return (), ''
        return keys, (' · '.join(label(key) for key in keys)
                      +'을 알려주세요. 기록이 없으면 같은 항차의 접안시간, 접안 후 대기, 접속 준비, 접속 해제를 각각 입력해 주세요.')
    if intent=='cash':
        port = tuple(key for key in ('port_capex','port_opex') if key not in fields)
        fuels = tuple(_field(ship,'fuel_price') for ship,values in work['inputs'].items() if 'fuel_price' not in values)
        if port or fuels:
            return (*port,*fuels), '선종별 회피 연료비 단가와 항만공사의 공통 설비비·연간 운영비 중 비어 있는 값을 알려주세요. 비용이 없는 항목은 0원으로 입력할 수 있습니다.'
    if intent=='price' or intent=='cash':
        if 'flat_price' not in fields:
            prices = tuple(key for key in ('day_price','night_price') if key not in fields)
            if prices:
                return prices, '같은 요금이 적용되는 주간·야간 단가를 원/kWh로 알려주세요. 단일 전력 단가도 입력할 수 있습니다.'
            nights = tuple(_field(ship,'night_actual' if row['measured'] else 'night') for ship,row in work['rows'].items()
                           if row['energy'] is not None and row.get('night') is None)
            if nights:
                return nights, '선종별 회당 야간 접속시간을 알려주세요. 연간 계량값을 쓰는 선종은 같은 기간의 야간 사용량(kWh/년)이 필요합니다.'
    for ship, row in work['rows'].items():
        values = work['inputs'][ship]
        if row['energy'] is None:
            keys = [key for key in ('plan','share','kw') if key not in values]
            if row['duration'] is None:
                keys.append('hours')
            return tuple(_field(ship,key) for key in keys), (
                SHIPS[ship]+'의 '+', '.join(SPECS[key][0]+'('+SPECS[key][1]+')' for key in keys)
                +'을 알려주세요. 같은 선종의 실제 연간 육상전력 사용량(kWh/년)이 있으면 그 값으로 계산할 수 있습니다.')
        if row['local'] is None and intent in ('local','net'):
            return (_field(ship,'factor'),), SHIPS[ship]+'의 선내 전기생산 기준 NOx 계수(g/kWh)를 알려주세요.'
    if work['ranking']=='net' and 'grid' not in fields and intent in ('local','net'):
        return ('grid',),'두 선종에 공급하는 전력의 소비단 NOx 계수(g/kWh)를 알려주세요. 부두에서 줄어드는 배출량은 별도로 확인할 수 있습니다.'
    return (), ''


def build(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    metrics, inputs, tables = [], [], {}
    if fields.get('region'):
        inputs.append(_input('검토 지역',fields['region']))
    for ship, values in work['inputs'].items():
        for key,value in values.items():
            name, unit, _ = SPECS[key]
            basis = '사용자가 제공한 실적' if key in ('actual','night_actual','hours') else '사용자 입력 · 시나리오'
            inputs.append(_input(SHIPS[ship]+' '+name,value,unit,basis))
    inputs.extend(_input(name,fields[key],unit,'사용자 입력 · 공통 조건')
                  for key,(name,unit,_) in GLOBAL.items() if key in fields)
    rows, intent = work['rows'], fields['intent']
    effects = '순NOx' if work['ranking']=='net' else '직접 NOx'
    parts = []
    for ship,row in rows.items():
        if row['energy'] is None:
            continue
        name = SHIPS[ship]
        basis = '사용자 제공 연간 사용량' if row['measured'] else '입력 조건으로 추정'
        value = row.get(work['ranking'])
        if intent in ('local','net') and value is not None:
            metrics.append(_metric(name+' '+effects+' 감축',value,'kg/년',basis))
        if intent in ('price','cash') and row['bill'] is not None:
            key, tag = ('ship_net','연료비 순절감') if intent=='cash' and row['ship_net'] is not None else ('bill','전력량 요금')
            metrics.append(_metric(name+' '+tag,row[key],'원/년','선사 부담 가정 · 전력량 요금'))
        elif intent=='cash' and row['avoid'] is not None:
            metrics.append(_metric(name+' 회피 연료비',row['avoid'],'원/년','전력량 요금 차감 전'))
    if intent=='time':
        parts.append('접안 후 대기·접속 준비·해제는 전력공급이 없는 시간입니다. 실제 접속시간이 있으면 그 값을 그대로 쓰므로 다시 빼지 않습니다. 접안 전 대기는 접안시간에서 빼지 않습니다.')
        metrics.extend(_metric(SHIPS[ship]+' 전력공급',row['duration'],'시간/회','같은 항차의 실제 공급시간 또는 접안시간에서 환산')
                       for ship,row in rows.items() if row['duration'] is not None)
    if intent in ('local','net') and metrics:
        parts.append(' · '.join(f"{row['label']} {n(row['value'])}kg/년" for row in metrics)+'.')
        if len(work['leaders'])==1:
            leader = work['leaders'][0]
            if rows[leader][work['ranking']]>0:
                parts.append(SHIPS[leader]+'을 먼저 확대할 때 연간 '+effects+' 감축이 가장 큽니다.')
            else:
                parts.append('입력 범위에서 양의 '+effects+' 감축이 확인되는 선종이 없습니다.')
        elif work['leaders']:
            parts.append('비교한 선종의 최대 감축량이 같습니다.')
    if work['break_even'] and intent in ('local','net'):
        for ship,value in work['break_even'].items():
            if not 0<=value['share']<=100:
                continue
            parts.append(f"{SHIPS[ship]}의 참여율이 약 {n(value['share'])}%이면 {SHIPS[value['other']]}과 감축량이 같습니다.")
    if intent=='price':
        amounts = ' · '.join(f"{SHIPS[ship]} {n(row['bill'])}원" for ship,row in rows.items() if row.get('bill') is not None)
        if amounts:
            parts.append('연간 전력량 요금은 '+amounts+'입니다.')
        parts.append('주간·야간 공급량에 각각 단가를 적용합니다. 접속량이 같으면 요금이 바뀌어도 직접 NOx 감축량은 같습니다.')
    if intent=='cash':
        fuel = []
        for ship,row in rows.items():
            if row.get('avoid') is not None:
                entry = f"{SHIPS[ship]} {n(row['avoid'])}원/년"
                if row['ship_net'] is not None:
                    entry += f" (전력량 요금 차감 후 {n(row['ship_net'])}원/년)"
                fuel.append(entry)
        capex = n(fields['port_capex'])+'원(초기)' if 'port_capex' in fields else '설비비 확인 필요'
        opex = n(fields['port_opex'])+'원/년(운영)' if 'port_opex' in fields else '운영비 확인 필요'
        parts.extend(['선사가 피하는 연료비는 '+(' · '.join(fuel) or '선종별 연료 단가와 사용량 확인이 필요합니다')+'.',
                      '항만공사 지출은 '+capex+' · '+opex+'.'])
        if 'port_capex' in fields:
            metrics.append(_metric('항만공사 초기 설비비',fields['port_capex'],'원','공통 설비에 한 번 적용'))
    if fields.get('separate_windows') and intent in ('local','net'):
        parts.append('시간대가 겹치지 않고 설비가 두 선종과 호환되면 둘 다 이용할 수 있습니다.')
    if not parts:
        parts.append('같은 부두·연도의 선종별 실제 공급량과 선내 전기 생산 NOx를 비교합니다.')
    source = [ACTIVITY_SOURCE,VESSEL_SOURCE]
    if '부산' in fields.get('region',''):
        source.append(BPA)
    tables['선종별 활동과 NOx'] = [
        {'선종':SHIPS[ship],'전력량 근거':'사용자가 제공한 실적' if row['measured'] else '사용자 시나리오',
         '실제·추정 공급(시간/회)':row['duration'],'기대 성공 접속(회/년)':row.get('expected_calls') if not row['measured'] else None,
         '공급 전력(kWh/년)':row['energy'],'직접 감축(kg/년)':row.get('local'),'순감축(kg/년)':row.get('net')}
        for ship,row in rows.items()]
    if intent in ('price','cash'):
        tables['선사 연간 변동비'] = [
            {'선종':SHIPS[ship],'야간 전력(kWh/년)':row.get('night'),'회피 연료비(원/년)':row.get('avoid'),
             '전력량 요금(원/년)':row.get('bill'),'선사 순절감(원/년)':row.get('ship_net')} for ship,row in rows.items()]
        tables['공통 항만공사 지출'] = [{'초기 설비비(원)':fields.get('port_capex'),'운영비(원/년)':fields.get('port_opex')}]
    product = dict(work=work,method=METHOD,scope_pending=not metrics,source_snapshot={'sources':source})
    notes = [
        '두 선종은 같은 부두·연간 범위입니다. 계획 대비 참여율은 육상전력을 실제 공급할 것으로 보는 접안 비율입니다. 각 선종의 전압·주파수·접속구 호환과 시간대 가용성은 현장 확인이 필요합니다.',
        '선내 NOx는 전기 생산 기준을 사용합니다. 소비단 계수가 들어간 경우에만 계통 배출을 차감합니다. 보조보일러의 배출 변화와 지역 농도 변화는 별도 검토 범위입니다.',
        '야간 계량량이 없을 때는 접속 중 일정한 평균 전기부하를 사용합니다. 전력량 요금은 선사가 부담하는 조건이며 기본료·세금·보조금은 별도 자료가 필요합니다.',
    ]
    if BPA in source:
        notes.append('부산항만공사는 신항 3·4부두에 고압, 소형선부두에 저압 설비를 공표합니다. 두 선종이 같은 선석에서 이용 가능하다는 실적과 선종별 접속시간·요금은 별도로 확인합니다.')
    summary = ('\n\n' if intent=='cash' else ' ').join(parts)
    return _envelope(KIND,TITLE,summary,metrics,[],inputs,product,notes,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result!=build(**result['adapter_request']):
        raise ValueError('선종별 육상전력 입력과 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    work,fields = result['document']['work'],result['adapter_request']['fields']
    inputs, steps = [], []
    intent = fields['intent']
    for ship,row in work['rows'].items():
        name, values = SHIPS[ship],work['inputs'][ship]
        if row['measured']:
            applied = n(row['energy'])+' kWh/년 · 사용자 제공 실적'
            energy = n(row['energy'])
        elif row['energy']==0:
            key = next((key for key in ('plan','share','kw','hours') if values.get(key)==0),None)
            applied = SPECS[key][0]+' 0 '+SPECS[key][1] if key else '전력공급 가능 시간 0 h/회'
            energy = '0'
        elif row['energy'] is not None:
            applied = f"{n(values['plan'])}회 × {n(values['share'])}% · {n(row['duration'])}h × {n(values['kw'])}kW"
            energy = f"({n(values['plan'])} × {n(values['share'])}% × {n(row['duration'])} × {n(values['kw'])})"
        else:
            applied = ' · '.join(f"{SPECS[key][0]} {n(value)}{SPECS[key][1]}" for key,value in values.items())
            energy = None
        coefficient = values.get('factor')
        if coefficient is not None and energy is not None and intent in ('local','net'):
            applied += f" · {n(coefficient)} g/kWh"
            if work['ranking']=='net' and 'grid' in fields:
                applied += f" · 소비단 {n(fields['grid'])} g/kWh"
        if intent in ('price','cash') and row.get('bill') is not None:
            if 'flat_price' in fields:
                applied += f" · 단가 {n(fields['flat_price'])}원/kWh"
            else:
                applied += f" · 야간 {n(row['night'])} kWh · 주간/야간 {n(fields['day_price'])}/{n(fields['night_price'])}원/kWh"
        if intent=='cash' and row.get('avoid') is not None:
            applied += f" · 회피 단가 {n(values['fuel_price'])}원/kWh"
        inputs.append(EquationValue(name,applied or '대상 선종 확인'))
        ranking = work['ranking']
        if intent=='time' and row['duration'] is not None:
            formula = (n(values['hours'])+' h/회 · 실제 공급 기록으로 입력' if 'hours' in values else
                       ' − '.join(n(values[key]) for key in TIMES)+f" = {n(row['duration'])} h/회")
            steps.append(EquationValue(name+' 시간',formula))
        elif intent in ('local','net') and row['energy']==0 and row.get(ranking) is not None:
            steps.append(EquationValue(name+' NOx','전력공급 0 kWh/년 → 0 kg/년'))
        elif intent in ('local','net') and row.get(ranking) is not None:
            rate = (f"({n(coefficient)} − {n(fields['grid'])})" if ranking=='net' and coefficient is not None else
                    n(coefficient) if coefficient is not None else '0')
            steps.append(EquationValue(name+' NOx',f"{energy} × {rate} ÷ 1,000 = {n(row[ranking])} kg/년"))
        elif intent in ('price','cash') and row.get('bill') is not None:
            if 'flat_price' in fields:
                bill = f"{n(row['energy'])} × {n(fields['flat_price'])}"
            else:
                bill = f"{n(row['energy']-row['night'])} × {n(fields['day_price'])} + {n(row['night'])} × {n(fields['night_price'])}"
            bill += f" = {n(row['bill'])} 원/년"
            if intent=='cash' and row['ship_net'] is not None:
                bill = f"{n(row['energy'])} × {n(values['fuel_price'])} − ({bill.split(' = ')[0]}) = {n(row['ship_net'])} 원/년"
            steps.append(EquationValue(name+' 비용',bill))
        elif intent=='cash' and row.get('avoid') is not None:
            steps.append(EquationValue(name+' 회피 연료비',f"{n(row['energy'])} × {n(values['fuel_price'])} = {n(row['avoid'])} 원/년"))
    if intent=='cash' and 'port_capex' in fields:
        spend = n(fields['port_capex'])+' 원 · 초기 1회'
        if 'port_opex' in fields:
            spend += f" · 운영 {n(fields['port_opex'])} 원/년"
        inputs.append(EquationValue('항만공사 공통 설비',spend))
        steps.append(EquationValue('항만공사 지출','설비비는 초기 1회, 연간 운영비는 별도 표시'))
    outputs = [EquationValue(row['label'],n(row['value'])+' '+row['unit']) for row in result['metrics']]
    if intent in ('local','net'):
        for ship,boundary in work['break_even'].items():
            if not 0<=boundary['share']<=100:
                continue
            inputs.append(EquationValue(SHIPS[ship]+' 100% 참여 시', n(boundary['potential'])+' kg/년'))
            steps.append(EquationValue(SHIPS[ship]+' 동률 참여율',
                                       f"{n(boundary['other_kg'])} ÷ {n(boundary['potential'])} × 100 = {n(boundary['share'])}%"))
            outputs.append(EquationValue(SHIPS[ship]+' 동률 참여율',n(boundary['share'])+'%'))
    if not outputs:
        outputs.append(EquationValue('다음 확인',missing(fields,work)[1] or '접안 중 대기와 실제 전력공급 시간을 구분'))
    return inputs,steps or [EquationValue('산정식','계획 접안 × 성공 접속 비율 × 공급시간 × 대체 전기부하 × NOx 계수 ÷ 1,000')],outputs
