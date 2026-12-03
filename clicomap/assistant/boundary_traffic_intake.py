"""Ground a two-area comparison in direction, regime, units and source text."""

import re
from datetime import date
from math import isfinite, ulp

from clicomap.planning.boundary_traffic import DIRECTIONS, label

from .extraction_grounding import MONEY_NUM, number_value
from .region_intake import _belongs, _declared_provinces, _parts


NEW = re.compile(r'새\s*질문|처음부터|다른\s*정책')
_CONTEXT = re.compile(r'인접한\s*(?:통행로|도로)|(?:구|행정|시군구)\s*경계|(?:두\s*구(?!역)|두\s*지역|두\s*지자체|인접\s*구).{0,36}(?:시행|운행|도로|교통|우회|규제|단속)|공동\s*(?:운행\s*제한|차량\s*규제|교통\s*규제)')
_TRAFFIC = re.compile(r'운행|교통|도로|통행|차량|우회|단속')
_FOLLOW = re.compile(r'통행|차량|방향|우회|감축|배출|단속|운행|검지기|관측|운영비|공동비|단독|공동|평가|교통|한\s*번|중복|지출|같이|물질|\d\s*일|NOx|PM\s*(?:2\.5|10)',re.I)
_SPLIT = re.compile(r'양\s*방향(?:은|을|도)?\s*(?:따로|구분|분리)|방향\s*별\s*(?:로)?\s*(?:구분|따로)')
_DEDUP = re.compile(r'(?:한\s*번만|중복.{0,7}(?:빼|제거|제외|없이|되나)|같은\s*차량.{0,7}겹)')
_PAUSE_INTENT = re.compile(r'단속[^.!?\n]{0,32}(?:휴지|중단|쉬|멈추|안\s*하)|(?:하루|\d+\s*일)[^.!?\n]{0,16}단속[^.!?\n]{0,16}(?:중단|쉬|멈추)')
_COST = re.compile(r'(?:구|지역|지자체|시군구)\s*별\s*(?:지출|비용)|각\s*(?:구|지역|지자체)의\s*(?:지출|비용)|(?:비용|지출)과\s*광역')
_CLEAR = re.compile(r'중단(?:은|을)?\s*(?:없음|취소|해제|제외|빼)|모두\s*계속\s*단속')
_SPECIES = re.compile(r'(?<![A-Za-z\d])(?P<species>PM\s*2\.5|PM\s*10|NOx|SOx|VOC|NH[3₃]|CO2|CO|질소산화물|초미세먼지)(?![A-Za-z\d]|\.\d)',re.I)
_NUM = rf'(?P<value>{MONEY_NUM})'
_SEP = r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
_RAW = re.compile(r'(?<![A-Za-z0-9.])-?\d+(?:[,.]\d+)*(?!\d|[,.]\d)')
_RANGE = re.compile(r'\s*(?:[~∼]|에서\s*(?=\d)|이상|이하|초과|미만|아니라|대신|말고)')
_DATE = re.compile(r'(?<!\d)(?P<year>20\d{2})\s*(?:년\s*|-)(?P<month>\d{1,2})\s*(?:월\s*|-)(?P<day>\d{1,2})(?:\s*일)?(?!\d)')
_DETECTOR = re.compile(r'(?<![A-Za-z0-9])(?:[ABDF]-\d{2}|C-\d{2})(?![A-Za-z0-9])',re.I)
_DAYS = re.compile(rf'(?:(?:공통\s*)?(?:평가|비교)(?:\s*(?:기간|일수))?|시행\s*(?:기간|일수)){_SEP}{_NUM}\s*일(?![월년])')
_PAUSE_DAYS = re.compile(r'단속(?:을|은|는|이)?[^.!?\n,;]{0,14}?(?P<days>하루|이틀|사흘|\d+\s*일)\s*(?:동안\s*)?(?:쉬|중단|멈추)|단속\s*(?:중단|휴지)\s*(?P<after>하루|이틀|사흘|\d+\s*일)')
_CURRENCY = r'(?P<currency>원|억)(?:\s*/\s*일|(?=$|[\s,.;!?]))'
_RATE_PATTERNS = {'cancel':r'(?:통행\s*)?(?:취소|억제)(?:율|\s*비율)?','shift':r'우회(?:율|\s*비율)?'}


def starts(text):
    return not NEW.search(text) and bool(_CONTEXT.search(text) and _TRAFFIC.search(text))


def follows(text):
    return bool(_FOLLOW.search(text) or _CLEAR.search(text))


def _alias(name):
    last = _parts(name)[-1]
    return last, last[:-1] if last.endswith(('구','시','군')) else last


def _place_pattern(value):
    return rf'(?<![가-힣]){re.escape(value)}(?=$|[\s,.;·/→↔:!?]|->|(?:입니다|이에요|예요|에|의|와|과|랑|이랑|하고|로|를|은|는|이|가|만|까지|단독))'


def places(text, regions, *, opening=False):
    declared = _declared_provinces(text)
    found={}
    for row in regions:
        name=row['name']
        if declared and not _belongs(name.split()[0],declared) and name not in text:
            continue
        short, _ = _alias(name)
        if raw:=re.search(_place_pattern(name)+'|'+_place_pattern(short),text):
            found[row['code']] = (raw.start(),dict(code=row['code'],name=name,short=short),raw[0])
    if not found:
        return []
    grouped={}
    for record in found.values():
        grouped.setdefault(record[0],[]).append(record)
    resolved=[]
    for group in grouped.values():
        precise=[item for item in group if item[2]==item[1]['name']]
        choices=precise or group
        if len(choices)>1 and opening:
            raise ValueError('이름이 같은 지역이 있어요. 비교할 두 곳의 시도와 시군구를 알려주세요.')
        if len(choices)==1:
            resolved.append(choices[0])
    return [(row,raw) for _,row,raw in sorted(resolved,key=lambda x:x[0])]


def _value(raw):
    amount = number_value(raw['value'])
    unit=raw.groupdict().get('currency')
    if unit=='억':
        amount *= 100_000_000
    if unit and isfinite(amount) and abs(round(amount)-amount)<=2*ulp(amount):
        return round(amount)
    return amount


def _pattern(prefix, unit):
    return re.compile(rf'(?:{prefix}){_SEP}{_NUM}\s*{unit}',re.I)


def _area_pattern(area):
    if not area:
        return r'(?!)'
    return '(?:'+'|'.join(re.escape(value) for value in dict.fromkeys(_alias(area['name'])))+')'


def extract(text, fields):
    records,used = {},[]
    a, b = (_area_pattern(fields.get(key)) for key in ('a','b'))

    def add(key,value,first,last,*,exact=False):
        if exact and _RANGE.match(text,last):
            raise ValueError(label(key)+'에 적용할 값 하나를 알려주세요.')
        if key in records and records[key]['value']!=value:
            raise ValueError(label(key)+'에 서로 다른 값이 있어 한 값을 확인해 주세요.')
        records[key]=dict(key=key,value=value,label=label(key),quote=text[first:last].strip())
        used.append((first,last))

    def keep(key,value,match,offset=0,*,exact=False):
        add(key,value,offset+match.start(),offset+match.end(),exact=exact)

    if raw:=_SPLIT.search(text):
        keep('direction_split',True,raw)
    if (raw:=_DEDUP.search(text)) and re.search(r'한\s*번만|자료|필요|어떻게|방법|되나',text):
        keep('intent','dedup',raw)
    if raw:=_COST.search(text):
        keep('intent','cost',raw)
    if raw:=_CLEAR.search(text):
        keep('clear_pause',True,raw)
    paused=_PAUSE_INTENT.search(text)
    if paused:
        keep('intent','pause',paused)
    if raw:=_PAUSE_DAYS.search(text):
        token=raw['days'] or raw['after']
        count={'하루':1,'이틀':2,'사흘':3}.get(token)
        if count is None:
            count=int(re.sub(r'\D','',token))
        keep('pause_days',count,raw)
    if paused:
        candidates=[(m,side) for side,area in (('a',a),('b',b))
                    if (m:=re.search(rf'{area}(?:는|은|가|이|의|에서)?\s*단속[^.!?;]{{0,24}}?(?:중단|쉬|멈추)', text))]
        for raw, side in candidates:
            keep('pause_area',side,raw)
    if fields.get('pause_days') and 'pause_area' not in records:
        for side,area in (('a',a),('b',b)):
            if raw:=re.fullmatch(rf'{area}(?:요|입니다)?[.!?]?',text):
                keep('pause_area',side,raw)
    if raw:=_DAYS.search(text) or re.fullmatch(rf'{_NUM}\s*일(?:입니다|로)?[.!?]?',text):
        keep('days',_value(raw),raw,exact=True)
    if raw:=re.search(r'(?:평가|비교|검토)\s*(?:기간)?\s*(하루|이틀|사흘)',text):
        keep('days',{'하루':1,'이틀':2,'사흘':3}[raw[1]],raw)
    date_match=_DATE.search(text)
    detected=list(_DETECTOR.finditer(text))
    if detected:
        codes=list(dict.fromkeys(match[0].upper() for match in detected))
        if len(codes)>6:
            raise ValueError('관측 검지기는 한 번에 6개까지 골라 주세요.')
        for match in detected:
            used.append(match.span())
        add('detectors',codes,detected[0].start(),detected[-1].end())
    if date_match and (detected or re.search(r'관측|검지기|관측일',text)):
        day=date(*(int(date_match[k]) for k in ('year','month','day'))).isoformat()
        keep('observation_date',day,date_match)
        if 'intent' not in records:
            keep('intent','observation',date_match)
    for m in _SPECIES.finditer(text):
        normalized=re.sub(r'\s+','',m['species']).upper().replace('₃','3')
        species={'NOX':'NOx','SOX':'SOx','질소산화물':'NOx','초미세먼지':'PM2.5'}.get(normalized,normalized)
        keep('species',species,m)
    money={
        'cost_a':_pattern(rf'{a}\s*(?:직접\s*)?(?:단속비|직접비|지출)',_CURRENCY),
        'cost_b':_pattern(rf'{b}\s*(?:직접\s*)?(?:단속비|직접비|지출)',_CURRENCY),
        'cost_shared':_pattern(r'(?:통합|공동)\s*(?:일\s*)?(?:단속비|운영비|비용)|공동비',_CURRENCY),
        'shared_paid_a':_pattern(rf'(?:{a}\s*공동비\s*(?:몫|부담)|(?:공동비\s*중\s*){a}\s*부담액)',_CURRENCY),
    }
    for key,pattern in money.items():
        for raw in pattern.finditer(text):
            # Monetary inputs are explicitly daily.
            if not re.search(r'/\s*일$',raw[0]) and not re.search(r'\b일\s*(?:단속비|운영비|비용)',raw[0]):
                raise ValueError('단속비·공동비는 원/일로 알려주세요.')
            keep(key,_value(raw),raw,exact=True)
    directional = rf'(?P<forward>정방향|구간\s*A|{a}\s*(?:→|->)\s*{b})|(?P<reverse>역방향|구간\s*B|{b}\s*(?:→|->)\s*{a})'
    marker = re.compile(rf'(?:^|[;\n]|(?<=[.?!])\s+)(?P<head>\s*(?:{directional})(?:\s+(?P<case>공동(?:\s*시행)?|(?:{a}|{b})\s*(?:단독(?:\s*시행)?|만(?:\s*시행)?)))?\s*[:：])',re.I)
    chunks=list(marker.finditer(text))
    flow=_pattern(r'(?:중복\s*(?:제거|제외)\s*)?(?:대상\s*(?:경로\s*)?|고유\s*)통행(?:량)?',r'(?:대|통행)\s*/\s*일')
    paths={f'{kind}_{side}':_pattern(rf'{prefix}\s*{area}(?:\s*(?:내|구간|거리))*',r'km(?!\s*/|[A-Za-z])')
           for kind,prefix in (('base',r'기존(?:\s*경로)?'),('detour',r'우회(?:\s*경로)?'))
           for side,area in (('a',a),('b',b))}
    factors={f'{kind}_factor':_pattern(rf'{prefix}\s*(?:배출\s*)?계수',r'g\s*/\s*km(?![A-Za-z])')
             for kind,prefix in (('base','기존'),('detour','우회'))}
    for i,mark in enumerate(chunks):
        start=mark.end()
        stop=chunks[i+1].start('head') if i+1<len(chunks) else len(text)
        direction='forward' if mark['forward'] else 'reverse'
        case=mark['case']
        regime='both' if case and case.startswith('공동') else 'a' if case and re.match(a,case) else 'b' if case else None
        part=text[start:stop]
        parsed={key:_pattern(prefix,r'(?:%|퍼센트)') for key,prefix in _RATE_PATTERNS.items()} if regime else {'flow':flow,**paths,**factors}
        for key,expr in parsed.items():
            target=':'.join((direction,regime,key) if regime else (direction,key))
            for raw in expr.finditer(part):
                keep(target,_value(raw),raw,start,exact=True)
    # Don't quietly apply part of a numeric edit when a value or its units didn't match.
    for raw in _RAW.finditer(text):
        if not any(first<=raw.start() and raw.end()<=last for first,last in used):
            raise ValueError('방향과 적용안을 함께 알려주세요. 예: 정방향 공동: 취소 10%, 우회 20%.')
    return records
