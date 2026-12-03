"""Facility-month observations and scoped parking-policy comparisons."""

from functools import lru_cache
from hashlib import sha256
import json
from math import fsum, isfinite
from pathlib import Path


SNAPSHOT = Path(__file__).resolve().parents[2]/'data/parking_demand/2026-11-22/suseong-parking.json'
SNAPSHOT_SHA = 'b85aeed84c12ac273e87b8fcea67653e458f54b76b103b94be3e6a7a8737fb03'
SCOPE = '대구광역시 수성구'
FIELDS = {
    'entries':('이동 비율의 기준 입차', '건'),
    'share':('그중 골목으로 이동한 비율', '%'),
    'distance':('이동한 차량 1대당 추가 주행', 'km/대'),
    'idle':('이동한 차량 1대당 추가 공회전', '분/대'),
    'moving_factor':('주행 배출계수', 'g/km'),
    'idle_factor':('공회전 배출계수', 'g/h'),
    'before_spaces':('시행 전 운영 주차면', '면'),
    'after_spaces':('시행 후 운영 주차면', '면'),
    'before_days':('시행 전 관측 일수', '일'),
    'after_days':('시행 후 관측 일수', '일'),
    'before_entries':('시행 전 실제 입차', '건'),
    'after_entries':('시행 후 실제 입차', '건'),
    'before_road':('시행 전 같은 도로·시간대 교통량', '대'),
    'after_road':('시행 후 같은 도로·시간대 교통량', '대'),
    'before_revenue':('시행 전 지자체 귀속 징수액', '원'),
    'after_revenue':('시행 후 지자체 귀속 징수액', '원'),
    'public_cost':('지자체 추가 사업·운영비', '원'),
    'air_benefit':('별도로 산정한 대기편익', '원'),
}
MODES = {
    'inventory':(),
    'displacement':('entries','share','distance','idle','moving_factor','idle_factor'),
    'verification':('before_spaces','after_spaces','before_days','after_days','before_entries','after_entries','before_road','after_road'),
    'economics':('before_revenue','after_revenue','public_cost','air_benefit'),
}


@lru_cache(maxsize=1)
def snapshot():
    raw = SNAPSHOT.read_bytes()
    if sha256(raw).hexdigest()!=SNAPSHOT_SHA:
        raise ValueError('수성구 공개 주차 자료의 지문이 일치하지 않습니다.')
    return json.loads(raw)


def observed_months(name, start, end, data):
    return {month:row for month,row in data['observations'].get(name,{}).items() if start<=month<=end}


def missing_inputs(fields):
    mode = fields['mode']
    if mode=='inventory':
        return []
    missing = []
    if mode!='verification' and not fields.get('period'):
        missing.append('period')
    if mode=='displacement' and any(fields.get(key,1)>0 for key in ('distance','idle')) and not fields.get('species'):
        missing.append('species')
    for key in MODES[mode]:
        if key=='moving_factor' and fields.get('distance')==0 or key=='idle_factor' and fields.get('idle')==0:
            continue
        if key not in fields:
            missing.append(key)
    if mode=='verification' and not fields.get('matched'):
        missing.insert(0,'matched')
    return missing


def number(value):
    return f'{value:,.5f}'.rstrip('0').rstrip('.') if value==0 or abs(value)>=.00001 else f'{value:.5g}'


def calculate(fields):
    """Return each identifiable output with its substituted equation and unit."""
    mode = fields['mode']
    display = []

    def add(label, value, unit, expression):
        display.append(dict(label=label,value=value,unit=unit,expression=f'{expression} = {number(value)} {unit}'))

    def delta(label, before, after, unit):
        change=fields[after]-fields[before]
        add(label,change,unit,f'{number(fields[after])} − {number(fields[before])}')
        return change

    for key in MODES[mode]:
        if key not in fields:
            continue
        value=fields[key]
        limit=100 if key=='share' else 1e15
        minimum=1 if key.endswith(('_days','_spaces')) else 0
        if type(value) not in (int,float) or not isfinite(value) or not minimum<=value<=limit:
            raise ValueError('입력 범위를 확인해 주세요. '+FIELDS[key][0])

    if mode=='displacement' and fields.get('period') and {'entries','share'}<=fields.keys():
        moved=fields['entries']*fields['share']/100
        add('골목으로 이동한 차량통행',moved,'건',f"{number(fields['entries'])} × {number(fields['share'])}%")
        masses={}
        for activity,factor,label,divisor,unit in (
            ('distance','moving_factor','추가 주행',1,'km'),('idle','idle_factor','추가 공회전',60,'시간')):
            if activity not in fields:
                continue
            suffix = ' ÷ 60' if divisor==60 else ''
            quantity=moved*fields[activity]/divisor
            expr=f'{number(moved)} × {number(fields[activity])}{suffix}'
            add(label+' 활동량',quantity,unit,expr)
            if fields.get('species') and (factor in fields or quantity==0):
                mass=quantity*fields.get(factor,0)/1000
                expr='0' if quantity==0 else f'{number(quantity)} × {number(fields[factor])} ÷ 1,000'
                add(label+' '+fields['species'],mass,'kg',expr)
                masses[activity]=mass
        if len(masses)==2:
            add('골목 이동에 따른 추가 '+fields['species'],fsum(masses.values()),'kg',
                f"{number(masses['distance'])} + {number(masses['idle'])}")
    elif mode=='verification' and fields.get('matched'):
        turnovers={}
        for side,label in (('before','시행 전'),('after','시행 후')):
            spaces,days,entries=(fields.get(side+'_'+key) for key in ('spaces','days','entries'))
            if all(value is not None for value in (spaces,days,entries)):
                turnovers[side]=entries/(spaces*days)
                add(label+' 회전율',turnovers[side],'건/면·일',f'{number(entries)} ÷ ({number(spaces)} × {number(days)})')
        if len(turnovers)==2:
            add('회전율 변화',turnovers['after']-turnovers['before'],'건/면·일',
                f"{number(turnovers['after'])} − {number(turnovers['before'])}")
        if {'before_road','after_road','before_days','after_days'}<=fields.keys():
            before,after=(fields[side+'_road']/fields[side+'_days'] for side in ('before','after'))
            add('같은 시간창의 일평균 도로 교통량 변화',after-before,'대/일',
                f"{number(fields['after_road'])} ÷ {number(fields['after_days'])} − {number(fields['before_road'])} ÷ {number(fields['before_days'])}")
    elif mode=='economics' and fields.get('period'):
        if {'before_revenue','after_revenue'}<=fields.keys():
            change=delta('지자체 귀속 징수액 증감','before_revenue','after_revenue','원')
            if 'public_cost' in fields:
                costs=fields['public_cost']
                add('지자체 재정 순변화',change-costs,'원',f'{number(change)} − {number(costs)}')
        if 'air_benefit' in fields:
            add('별도 입력한 대기편익',fields['air_benefit'],'원',number(fields['air_benefit'])+' (평가자료 입력)')
    return display
