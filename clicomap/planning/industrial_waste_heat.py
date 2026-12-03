"""Conserve a common steam supply across users and apply backup only during overlap."""

from math import fsum, isfinite


KIND = 'industrial_waste_heat'
SHARED = '두 사용처는 같은 증기 배관을 공유'
COMPATIBLE = '폐열은 각 수요처의 온도·압력·공급시간 조건을 충족'
BACKUP = '부족한 유효열은 기존 LNG 보일러가 같은 효율로 전량 공급'
SAME_METER = '계약과 계량은 같은 정산기간·인도 열량 기준'
POLICIES = {'동시 수요량 비율로 배분':'proportional','사용처 A에 우선 공급':'a','사용처 B에 우선 공급':'b'}
INPUTS = {
    'source':('회수 전 가용 폐열 출력','MW',0,1e6),
    'base_rate':('기준 폐열 회수율','%',0,100),
    'alt_rate':('비교 폐열 회수율','%',0,100),
    'loss':('공통 증기 배관 열손실률','%',0,100),
    'hours':('수요가 있는 평가시간','시간',1,8784),
    'window_hours':('전체 평가기간 시간','시간',1,8784),
    'stopped':('전체 폐열 공급 중단시간','시간',0,8784),
    'overlap':('수요와 겹친 공급 중단시간','시간',0,8784),
    'load_a':('사용처 A의 유효 열부하','MW',0,1e6),
    'load_b':('사용처 B의 유효 열부하','MW',0,1e6),
    'eta_common':('LNG 보일러 공통 효율','%',0.01,100),
    'eta_a':('사용처 A의 LNG 보일러 효율','%',0.01,100),
    'eta_b':('사용처 B의 LNG 보일러 효율','%',0.01,100),
    'nox_common':('LNG 보일러 공통 NOx 계수','kg/MWh',0,1e5),
    'nox_a':('사용처 A의 LNG NOx 계수','kg/MWh',0,1e5),
    'nox_b':('사용처 B의 LNG NOx 계수','kg/MWh',0,1e5),
    'contract':('계약서 예상 총 인도열','MWh',0,1e10),
    'meter_total':('사용처 합산 계량 인도열','MWh',0,1e10),
    'meter_a':('사용처 A의 계량 인도열','MWh',0,1e10),
    'meter_b':('사용처 B의 계량 인도열','MWh',0,1e10),
    'meter_header':('공통 배관 사용처 인도 경계의 계량 열량','MWh',0,1e10),
}


def _values(fields,first,b):
    common = fields.get(first+'_common')
    return ((fields.get(first+'_a',common),fields.get(first+'_b',common)) if b else (fields.get(first+'_a',common),))


def _distribute(total,loads,policy):
    if len(loads)==1 or total==0 or total==fsum(loads):
        return (total,) if len(loads)==1 else loads if total else (0,0)
    if policy=='proportional':
        first = total*loads[0]/fsum(loads)
        return first,total-first
    if policy in ('a','b'):
        index = ('a','b').index(policy)
        priority=min(total,loads[index])
        return (priority,total-priority) if index==0 else (total-priority,priority)
    return None


def _scenario(fields,loads,recovery):
    capacities = dict(gross=fields['source'],recovered=fields['source']*recovery/100)
    net = capacities['recovered']*(1-fields['loss']/100)
    potential = min(net,fsum(loads))
    result = dict(**capacities,net=net,potential=potential,unused=net-potential)
    shares = _distribute(potential,loads,fields.get('policy'))
    if shares is not None:
        sites = [dict(site=site,load=load,potential=amount)
                 for site,load,amount in zip('AB',loads,shares)]
        result['sites'] = sites
    hours = fields.get('hours')
    if hours is None:
        return result
    result['potential_heat'] = potential*hours
    if not fields.get('compatible'):
        return result
    result.update(heat=potential*hours,demand=fsum(loads)*hours)
    if fields.get('backup'):
        result['needed_normal'] = result['demand']-result['heat']
    efficiency = _values(fields,'eta',len(loads)==2)
    nox = _values(fields,'nox',len(loads)==2)
    # Both total and site claims require one allocation, even when rates differ.
    if shares is not None:
        for row,eta,factor in zip(sites,efficiency,nox):
            row['heat']=row['potential']*hours
            if eta is not None and fields.get('backup'):
                row['fuel_saved']=row['heat']/(eta/100)
                row['fuel_backup']=(row['load']-row['potential'])*hours/(eta/100)
                if factor is not None:
                    row['nox_saved']=row['fuel_saved']*factor
        for key in ('fuel_saved','fuel_backup','nox_saved'):
            if all(key in row for row in sites):
                result[key]=fsum(row[key] for row in sites)
    return result


def _bound(fields):
    total,load,overlap = (fields.get(key) for key in ('stopped','hours','overlap'))
    window = fields.get('window_hours')
    if window is not None and any(x is not None and x>window for x in (total,load)):
        raise ValueError('수요와 중단 시간은 각각 전체 평가기간 이내여야 합니다.')
    if overlap is not None and (total is not None and overlap>total or load is not None and overlap>load):
        raise ValueError('수요와 중단의 겹침 시간은 각각의 전체 시간보다 길 수 없습니다.')
    if overlap is not None and window is not None and None not in (total,load) and overlap<total+load-window:
        raise ValueError('전체 기간에서 가능한 최소 겹침 시간보다 작습니다. 시간대를 확인해 주세요.')
    if overlap is not None:
        return overlap,overlap
    if None not in (total,load):
        return max(0,total+load-window) if window is not None else 0,min(total,load)
    return None


def _outage(fields,case,bounds):
    lo,hi=bounds
    hours=fields['hours']
    name = 'heat' if 'heat' in case else 'potential_heat'
    result=dict(overlap_low=lo,overlap_high=hi)
    if lo!=hi:
        result.update(lost_heat_low=case[name]*lo/hours,lost_heat_high=case[name]*hi/hours)
        return result
    result['lost_heat'] = case[name]*lo/hours
    result['after_heat'] = case[name]-result['lost_heat']
    if 'fuel_saved' in case:
        result['additional_fuel'] = case['fuel_saved']*lo/hours
        result['after_fuel_saved'] = case['fuel_saved']-result['additional_fuel']
    if 'nox_saved' in case:
        result['additional_nox'] = case['nox_saved']*lo/hours
        result['after_nox_saved'] = case['nox_saved']-result['additional_nox']
    return result


def _ledger(fields):
    work = {key:fields[key] for key in ('contract','meter_total','meter_a','meter_b','meter_header') if key in fields}
    if fields.get('same_meter'):
        count=fields.get('users')
        if count==2 and {'meter_a','meter_b'}<=work.keys():
            total=fsum((work['meter_a'],work['meter_b']))
        elif count==1 and 'meter_a' in work:
            total=work['meter_a']
        else:
            total=None
        if total is not None and 'meter_total' in work and abs(total-work['meter_total'])>1e-5:
            raise ValueError('같은 인도 경계의 사용처별 합과 입력한 계량 합계가 다릅니다. 적용값을 정정해 주세요.')
        if total is not None or 'meter_total' in work:
            work['actual']=work['meter_total'] if 'meter_total' in work else total
            if 'contract' in work:
                work['contract_delta']=work['actual']-work['contract']
                if work['contract']:
                    work['attainment']=100*work['actual']/work['contract']
            if 'meter_header' in work:
                work['meter_delta']=work['meter_header']-work['actual']
    return work


def assess(fields):
    for key,(label,unit,low,high) in INPUTS.items():
        if key not in fields:
            continue
        val=fields[key]
        if type(val) not in (float,int) or not isfinite(val) or not low<=val<=high:
            raise ValueError(f'{label}의 값과 단위({unit})를 확인해 주세요.')
    if fields.get('users') not in (None,1,2) or fields.get('policy') not in (None,*POLICIES.values()):
        raise ValueError('사용처 수 또는 같은 시간대 열 배분 기준을 확인해 주세요.')
    work=dict(ledger=_ledger(fields))
    bounds=_bound(fields)
    if bounds is not None:
        work['bounds']=list(bounds)
    users=fields.get('users')
    if not (users==1 or users==2 and fields.get('shared')):
        return work
    loads=tuple(fields.get(key) for key in ('load_a','load_b')[:users])
    if None in loads or not {'source','loss','base_rate'}<=fields.keys():
        return work
    for name,rate in (('base','base_rate'),('alt','alt_rate')):
        if rate in fields:
            work[name]=_scenario(fields,loads,fields[rate])
            if bounds is not None and 'hours' in fields:
                work[name+'_outage']=_outage(fields,work[name],bounds)
    if 'alt' in work:
        work['changes']={key:work['alt'][key]-work['base'][key] for key in ('potential','potential_heat','heat','fuel_saved','nox_saved')
                         if key in work['base'] and key in work['alt']}
    return work


def missing(fields,work):
    focus=fields['focus']
    keys,choices=[],[]
    users=fields.get('users')
    if focus=='ledger':
        if 'contract' not in fields:
            keys.append('contract')
        if 'meter_total' not in fields and not ('meter_a' in fields and (users==1 or users==2 and 'meter_b' in fields)):
            keys.append('meter_total')
        if 'contract' in fields and 'same_meter' not in fields or fields.get('same_meter') is False:
            keys.append('same_meter')
            choices.append(SAME_METER)
    else:
        if users is None:
            keys.append('users')
        if users==2 and not fields.get('shared'):
            keys.append('shared')
            choices.append(SHARED)
        keys.extend(key for key in ('source','base_rate','loss','load_a',*(('load_b',) if users==2 else ())) if key not in fields)
        if focus!='allocation':
            if 'hours' not in fields:
                keys.append('hours')
            if not fields.get('compatible'):
                keys.append('compatible')
                choices.append(COMPATIBLE)
            if not fields.get('backup'):
                keys.append('backup')
                choices.append(BACKUP)
            for site,eta in zip('ab',_values(fields,'eta',users==2)):
                if eta is None:
                    keys.append('eta_'+site)
            if fields.get('wants_nox'):
                for site,factor in zip('ab',_values(fields,'nox',users==2)):
                    if factor is None:
                        keys.append('nox_'+site)
        if any('sites' not in work[key] for key in ('base','alt') if key in work):
            keys.append('policy')
            choices.extend(POLICIES)
        if focus=='outage' and 'overlap' not in fields and ('bounds' not in work or work['bounds'][0]!=work['bounds'][1]):
            keys.append('overlap')
    labels=dict(users='사용처 수',shared='공통 증기 배관 여부',compatible='수요처별 온도·압력·공급시간 적합 여부',
                backup='기존 LNG 보일러의 동등 열공급 가능 여부',policy='부족할 때 배분 방식',
                same_meter='같은 정산기간·인도열 계량 경계')
    if not keys:
        return [],None,[]
    prompt='확인할 입력은 '+', '.join(labels.get(key) or f'{INPUTS[key][0]} ({INPUTS[key][1]})' for key in keys)+'입니다.'
    if focus=='outage' and 'overlap' in keys:
        prompt += ' 설비 중단 전체 시간만으로는 수요를 실제로 잃은 시간을 확정할 수 없습니다.'
    return keys,prompt,choices
