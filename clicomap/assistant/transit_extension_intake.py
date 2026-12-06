"""Recognize explicitly labelled demand and exhaust inputs in transit conversations."""

import re

from clicomap.planning.transit_demand import (ACTIVITY_INPUTS, ALTERNATIVES, COST_INPUTS, EMISSION_INPUTS, SHIFT_INPUTS,
                                             activity_distances, required_emission_keys, validate_amount)

from .extraction_grounding import ALIASES, MONEY_NUM, UNSIGNED_NUM, number_value


ACTION = re.compile(r'(?P<bus>(?:버스\s*)?(?:증차|증편)(?:안)?)|(?P<fare>환승\s*(?:요금\s*)?할인(?:안)?|할인안)')
AMOUNT = rf'-?(?:(?:{UNSIGNED_NUM})?[만억조]\s+)*(?:{UNSIGNED_NUM}|만)'
SEP = r'\s*(?:(?:은|는|이|가|을|를|약|[:=])\s*)*'
SHIFT = re.compile(r'기존\s*(?:의\s*)?대중교통|이미\s*대중교통|나머지\s*중\s*승용차|환승\s*할인\s*이용\s*인통행|승용차\s*평균\s*탑승')
EXHAUST = re.compile(r'배출|주행거리|검토\s*물질|평균\s*회피거리|추가\s*버스\s*운행(?:당|\s*횟수)',re.I)
SHORT_RATE = re.compile(r'일평균|일일|하루|월평균|(?:일|월)\s*기준|(?:km|건)\s*/\s*(?:일|월)',re.I)
YEAR_RATE = re.compile(r'연간|연평균|매년|년\s*당|(?:km|건)\s*/\s*년',re.I)
EMISSION_WORDS = {
    'car_km':r'(?:(?:줄어든|줄인|피한|대체된|감소한)\s*(?:승용차|자가용)|(?:승용차|자가용)\s*(?:대체|감소|절감|줄어든))\s*(?:총\s*)?(?:주행거리|VKT)',
    'bus_km':r'(?:추가된?\s*버스|버스\s*추가)\s*(?:총\s*)?(?:주행거리|VKT)',
    'car_factor':r'(?:승용차|자가용)\s*(?:배기관\s*)?배출\s*계수',
    'bus_factor':r'버스\s*(?:배기관\s*)?배출\s*계수',
}
ACTIVITY_WORDS = {
    'car_trip_km':r'(?:(?:승용차\s*)?대체\s*차량\s*통행당\s*)?평균\s*회피거리',
    'bus_runs':r'추가\s*버스\s*운행(?:\s*횟수)?',
    'bus_run_km':r'추가\s*버스\s*운행(?:당|\s*1\s*회당)\s*(?:거리|주행거리)',
}
SPECIES = re.compile('|'.join(f'(?P<p{n}>{pattern})' for n,pattern in enumerate(ALIASES.values())),re.I)
UNITS = {'인통행':r'(?:건|인\s*통행)', '%':r'%', '명/대':r'명\s*/\s*대', 'km':r'(?:km|㎞)', 'g/km':r'g\s*[/／]\s*(?:km|㎞)'}
CAR_SHARE = r'나머지\s*(?:이용\s*인통행\s*)?중\s*(?:이전\s*)?(?:승용차|자가용)\s*전환\s*비중'
CAR_SHARE_RANGE = re.compile(rf'{CAR_SHARE}{SEP}(?P<low>{AMOUNT})\s*%?\s*(?:[~∼～–-]|에서|부터)\s*(?P<high>{AMOUNT})\s*%\s*(?:까지)?')


def single_pending_input(text, fields):
    """Bind a short, unit-bearing reply only when a single checked input is missing."""
    if not all(key in fields for key in ('years','region_name')):
        return None
    if fields.get('transit_mode')=='shift':
        missing=[(key,label,unit) for key,(label,unit) in SHIFT_INPUTS.items() if key not in fields]
    elif fields.get('transit_mode')=='emission' and fields.get('emission_species'):
        effective,_ = activity_distances(fields)
        missing=[(key,f'{action} · {label}',unit) for key,(action,label,unit) in required_emission_keys(effective).items() if key not in effective]
    else:
        return None
    if len(missing)!=1:
        return None
    key,label,unit=missing[0]
    if match:=re.fullmatch(rf'\s*(?P<value>{AMOUNT})\s*{UNITS[unit]}\s*(?:입니다|이에요|예요|(?:으)?로(?:\s*(?:계산|변경|바꿔|해)\s*(?:해\s*)?(?:줘|주세요)?)?)?[.!]?\s*',text,re.I):
        return dict(key=key,label=label,value=match['value'],quote=match[0])


def _numbers(text, specs):
    items=[]
    for key,label,pattern in specs:
        matches=list(re.finditer(pattern,text,re.I))
        if any(re.match(r'\s*(?:이|가|은|는)?\s*(?:아니|말고|대신|에서\s*(?:-?\d|[일이삼사오육칠팔구십백천만]))',text[match.end():]) for match in matches):
            raise ValueError(f'{label}에 적용할 최종 값만 다시 알려주세요.')
        values={50 if match['value']=='절반' else number_value(match['value']) for match in matches}
        if len(values)>1:
            raise ValueError(f'{label}에 서로 다른 값이 있습니다. 적용할 값을 하나만 알려주세요.')
        if values:
            value=values.pop()
            validate_amount(key,value)
            items.append(dict(key=key,value=value,quote=matches[-1][0],label=label))
    return items


def shift_items(text, *, years=None):
    label=lambda key:SHIFT_INPUTS[key][0]
    ranges=list(CAR_SHARE_RANGE.finditer(text))
    if len(ranges)>1:
        raise ValueError('나머지 중 승용차 전환 비중에 적용할 범위를 하나만 알려주세요.')
    if ranges and re.match(r'\s*(?:으)?로\s*(?:변경|바꾸|바꿔|높이|낮추)',text[ranges[0].end():]):
        raise ValueError('전환 비중을 새 값으로 변경할지 범위로 비교할지 확인해 주세요.')
    scalar=CAR_SHARE_RANGE.sub(' ', text)
    items=_numbers(scalar,(
        ('shift_trips',label('shift_trips'),rf'(?:환승\s*할인\s*)?이용\s*인통행{SEP}(?P<value>{AMOUNT})\s*(?:건|인\s*통행)'),
        ('shift_existing',label('shift_existing'),rf'기존\s*대중교통\s*(?:이용\s*)?비중{SEP}(?P<value>{AMOUNT}|절반)(?:\s*%|(?<=절반))'),
        ('shift_car_share',label('shift_car_share'),rf'{CAR_SHARE}{SEP}(?P<value>{AMOUNT})\s*%'),
        ('shift_occupancy',label('shift_occupancy'),rf'(?:전환\s*전\s*)?(?:승용차|자가용)\s*평균\s*탑승\s*인원{SEP}(?P<value>{AMOUNT})\s*명\s*/\s*대'),
    ))
    if ranges:
        low,high=(number_value(ranges[0][part]) for part in ('low','high'))
        for value in (low,high):
            validate_amount('shift_car_share',value)
        if low>high:
            raise ValueError('승용차 전환 비중의 하한은 상한 이하여야 합니다.')
        if any(row['key']=='shift_car_share' for row in items):
            raise ValueError('승용차 전환 비중을 한 값으로 계산할지 범위로 비교할지 골라 주세요.')
        items.append(dict(key='shift_car_share_range',value=[low,high],quote=ranges[0][0],label=label('shift_car_share')+' 범위'))
    if any(row['key']=='shift_trips' for row in items) and (SHORT_RATE.search(text) or years!=1 and YEAR_RATE.search(text)):
        raise ValueError('환승 할인 이용 인통행은 전체 평가기간의 합계로 알려주세요.')
    half=re.search(r'(?:이용자|이용객|인통행)(?:의|\s*중)\s*절반.{0,10}(?:이미|기존)\s*대중교통',text)
    if half:
        current=next((row for row in items if row['key']=='shift_existing'),None)
        if current and current['value']!=50:
            raise ValueError('기존 대중교통 비중을 한 값으로 알려주세요.')
        if not current:
            items.append(dict(key='shift_existing',value=50,quote=half[0],label=label('shift_existing')))
    return items


def emission_items(text, previous, *, years=None):
    items=[]
    species_matches=list(SPECIES.finditer(text))
    species={tuple(ALIASES)[int(match.lastgroup[1:])] for match in species_matches}
    if len(species)>1:
        raise ValueError('이번 계산에서 사용할 물질을 하나 골라 주세요. 물질마다 별도 배출계수가 필요합니다.')
    if species:
        items.append(dict(key='emission_species',value=next(iter(species)),quote=species_matches[0][0],label='배출 검토 물질'))
    action_matches=list(ACTION.finditer(text))
    focus=None
    for action in action_matches:
        match=re.match(r'\s*(?:만|하나만)\s*(?:먼저\s*)?(?:배출|계산|보여|분석|비교|평가)',text[action.end():])
        if match:
            if focus is not None:
                raise ValueError('배출을 계산할 대안 한 가지 또는 두 대안 전체를 골라 주세요.')
            focus=action.lastgroup
            items.append(dict(key='emission_alternative',value=focus,quote=text[action.start():action.end()+match.end()],label='배출 검토 대안'))
    if both := re.search(r'두\s*대안\s*(?:모두|각각)\s*(?:의\s*)?(?:배출|계산|비교)',text):
        if focus:
            raise ValueError('배출을 계산할 대안 한 가지 또는 두 대안 전체를 골라 주세요.')
        items.append(dict(key='emission_alternative',value=None,quote=both[0],label='배출 검토 대안'))
    clauses=[(action.lastgroup,action.start(),action.end(),action_matches[i+1].start() if i+1<len(action_matches) else len(text))
             for i,action in enumerate(action_matches)]
    if not clauses and (focus:=previous.get('emission_alternative')):
        clauses=[(focus,0,0,len(text))]
    for action,start,offset,end in clauses:
        block=text[offset:end]
        specs=[]
        for key,pattern in EMISSION_WORDS.items():
            label,unit=EMISSION_INPUTS[key]
            unit_pattern=r'(?:km|㎞)(?!\s*[/／]|[a-z])' if unit=='km' else r'(?:g\s*[/／]\s*km|g\s*[/／]\s*㎞|g·km⁻¹)'
            around_species=rf'(?:\s*(?:{SPECIES.pattern})\s*)?' if unit=='g/km' else ''
            specs.append((f'emission_{action}_{key}',f'{ALTERNATIVES[action]} · {label}',
                          rf'{pattern}{around_species}{SEP}(?P<value>{AMOUNT})\s*{unit_pattern}'))
        for key,pattern in ACTIVITY_WORDS.items():
            label,unit=ACTIVITY_INPUTS[key]
            unit_pattern = r'회(?!\s*[/／]|당)' if unit=='회' else rf'(?:km|㎞)\s*[/／]\s*{unit[-1]}'
            specs.append((f'emission_{action}_{key}',f'{ALTERNATIVES[action]} · {label}',
                          rf'{pattern}{SEP}(?P<value>{AMOUNT})\s*{unit_pattern}'))
        if (SHORT_RATE.search(block) or years!=1 and YEAR_RATE.search(block)) and re.search(r'주행거리|\bVKT\b',block):
            raise ValueError('주행거리는 선택한 전체 평가기간의 누적 km로 알려주세요.')
        for row in _numbers(block,specs):
            end_of_claim=offset+block.index(row['quote'])+len(row['quote'])
            if row['key'].endswith('_factor') and (not species and 'emission_species' not in previous or
                                                  species and species_matches[0].start()>=end_of_claim):
                raise ValueError('배출계수에 해당하는 물질을 계수 앞이나 계수 이름 옆에 함께 알려주세요.')
            row['quote']=text[start:end_of_claim]
            if any(old['key']==row['key'] and old['value']!=row['value'] for old in items):
                raise ValueError(f"{row['label']}에 적용할 값은 하나만 알려주세요.")
            if not any(old['key']==row['key'] for old in items):
                items.append(row)
    return items


def cost_items(text,years):
    """Read alternative-specific cumulative spending, in the same funding scope as the limit."""
    items = {}
    actions = list(ACTION.finditer(text))
    for i,match in enumerate(actions):
        end = actions[i+1].start() if i+1<len(actions) else len(text)
        block = text[match.end():end]
        costs = list(re.finditer(rf'(?:실제\s*)?(?:추가\s*)?(?:지출(?:액)?|사업비|비용){SEP}(?P<amount>{MONEY_NUM})\s*(?P<unit>원|억)(?=\s|[,.;?!]|으로|입니다|이에요|$)',block))
        if not costs:
            continue
        if any(re.match(r'\s*(?:이|가|은|는)?\s*(?:아니|말고|대신|이상|이하|미만|초과|[~∼–]|에서\s*\d)',
                        block[cost.end():]) for cost in costs):
            raise ValueError('예산과 비교할 대안별 지출의 최종 값을 하나씩 알려주세요.')
        if SHORT_RATE.search(block) or years!=1 and YEAR_RATE.search(block):
            raise ValueError('대안별 지출을 전체 평가기간 합계로 알려주세요.')
        amounts = {number_value(cost['amount'])*(1e8 if cost['unit']=='억' else 1) for cost in costs}
        key = 'cost_'+match.lastgroup
        if len(amounts)!=1 or key in items and items[key]['value'] not in amounts:
            raise ValueError('대안별 지출의 최종 값을 하나씩 알려주세요.')
        value = amounts.pop()
        if not 0<=value<=1e13:
            raise ValueError('대안별 지출을 0원 이상으로 알려주세요.')
        items[key] = dict(key=key,value=value,quote=text[match.start():match.end()+costs[-1].end()],label=COST_INPUTS[key])
    return list(items.values())
