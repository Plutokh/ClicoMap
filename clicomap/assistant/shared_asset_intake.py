"""Read the quoted city, depot and unit-bound inputs in a shared equipment request."""

import re
from math import isfinite, ulp

from clicomap.planning.shared_asset import label

from .boundary_traffic_intake import places
from .extraction_grounding import MONEY_NUM, number_value
from .region_intake import _parts


NEW=re.compile(r'새\s*질문|처음부터|다른\s*정책')
_CONTEXT=re.compile(r'공동(?:으로)?[^.!?;\n]{0,38}(?:장비|청소차|분진흡입차|살수차)|(?:장비|청소차|분진흡입차|살수차)[^.!?;\n]{0,30}공동')
_INTERCITY=re.compile(r'대기질|대기\s*오염|차고지|공차|관할\s*밖|청소차|분진흡입차|살수차|(?:두|양)\s*(?:도시|지자체|시군구)|(?:도시|지자체)\s*별')
_FOLLOW=re.compile(r'비용|운행|운영|공차|차고지|부담|관할|청소|거리|PM\s*(?:10|2\.5)|배출|근거|절반|지출|공동|작업|경로|\d+\s*일')
_CLEANER=re.compile(r'(?:진공\s*)?노면\s*청소차|도로\s*청소차|분진\s*흡입차|살수차|청소차')
_COST=re.compile(r'(?:도시|지역|시군구|시)\s*별\s*(?:지출|비용)|(?:공공|전체|총|공동)\s*(?:지출|사업\s*비용)|(?:어디|누가|어느\s*도시).{0,15}부담')
_SOURCE=re.compile(r'공개\s*(?:자료|데이터|기록|원장)|관할\s*밖\s*이동\s*기록|실제\s*운행\s*기록|차고지\s*경로\s*확인')
_DEPOT=re.compile(r'차고지[^.!?;\n]{0,30}(?:바꾸|옮기|이전|변경|대안|비교)|(?:바꾼|옮긴|변경한)\s*차고지')
_HALF=re.compile(r'절반\s*씩|반반|균등\s*(?:분담|부담)|(?:50\s*대\s*50|50\s*:\s*50)')
_INCL=re.compile(r'(?:공차\s*)?(?:이동비|공차비|운행비)(?:는|가|를|도)?[^.!?;\n,]{0,20}(?:포함(?:돼|되어|했|됩|함|해|입력)|별도\s*가산\s*없)')
_EXCL=re.compile(r'(?:공차\s*)?(?:이동비|공차비|운행비)(?:는|가|를)?\s*(?:따로|별도|추가)(?:로)?(?:\s*(?:계산|합산|더해))?')
_VALUE=rf'(?P<value>{MONEY_NUM})'
_SEP=r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
_RAW=re.compile(r'(?<![A-Za-z0-9.])-?\d+(?:[,.]\d+)*(?!\d|[,.]\d)')
_RANGE=re.compile(r'\s*(?:[~∼]|에서\s*(?=\d)|이상|이하|초과|미만|아니라|대신|말고)')
_PM=re.compile(r'(?<![A-Za-z0-9])PM\s*(?:2\.5|10)(?![A-Za-z0-9.])',re.I)
_UNIT_KM=r'km\s*/\s*일(?![A-Za-z0-9])'
_UNIT_COST=r'(?P<currency>원|억)\s*/\s*일(?![A-Za-z0-9])'


def starts(text):
    return not NEW.search(text) and bool(_CONTEXT.search(text) and _INTERCITY.search(text))


def follows(text):
    return bool(_FOLLOW.search(text))


def municipalities(text, regions, *, opening=False):
    subdivisions={}
    catalog=list(regions)
    for region in regions:
        parts=_parts(region['name'])
        if len(parts)>=3 and parts[-2].endswith('시'):
            name=' '.join(parts[:-1])
            subdivisions.setdefault(name,set()).add(parts[-1])
    known={r['name'] for r in catalog}
    catalog.extend(dict(name=city,code='city:'+city) for city,wards in subdivisions.items() if len(wards)>1 and city not in known)
    matches=places(text,catalog,opening=opening)
    # An explicitly mentioned ward identifies the more precise municipality.
    wards={' '.join(parts[:-1]) for row,_ in matches if len(parts:=_parts(row['name']))>=3}
    return [(row,quote) for row,quote in matches if row['name'] not in wards]


def _area(row):
    if not row:
        return r'(?!)'
    short=row['short']
    choices=sorted({short,short[:-1] if short.endswith(('시','군','구')) else short},key=lambda v:-len(v))
    return '(?:'+'|'.join(re.escape(v) for v in choices)+')'


def _pattern(word,unit):
    return re.compile(rf'(?:{word}){_SEP}{_VALUE}\s*{unit}',re.I)


def _value(raw):
    value=number_value(raw['value'])
    unit=raw.groupdict().get('currency')
    if unit=='억':
        value*=1e8
    if unit and isfinite(value) and abs(round(value)-value)<=2*ulp(value):
        return round(value)
    return value


def extract(text, fields):
    items,used={},[]
    a,b=(_area(fields.get('area_'+side)) for side in ('a','b'))

    def record(key,value,span,*,exact=False):
        first,last=span
        if exact and _RANGE.match(text,last):
            raise ValueError(label(key)+'에 적용할 값 하나를 알려주세요.')
        prior=items.get(key)
        if prior and prior['value']!=value:
            raise ValueError(label(key)+'에 적용할 서로 다른 조건이 있습니다. 하나를 확인해 주세요.')
        items[key]=dict(key=key,value=value,label=label(key),quote=text[first:last].strip())
        used.append((first,last))

    def keep(key,value,raw,offset=0,*,exact=False):
        record(key,value,(offset+raw.start(),offset+raw.end()),exact=exact)

    if raw:=_CLEANER.search(text):
        keep('asset','cleaner',raw)
    if raw:=_SOURCE.search(text):
        keep('intent','source',raw)
    elif raw:=_DEPOT.search(text):
        keep('intent','depot',raw)
    elif raw:=_COST.search(text):
        keep('intent','cost',raw)
    if _HALF.search(text) and (fields or re.search(r'공동|공통|비용|부담|분담',text)):
        keep('share_a',50,_HALF.search(text))
    if raw:=_INCL.search(text):
        keep('travel_mode','included',raw)
    if raw:=_EXCL.search(text):
        keep('travel_mode','incremental',raw)
    for expr,value in ((rf'{a}(?:은|는|이|가)?\s*(?:전액\s*)?(?:부담|지급)','a'),
                       (rf'{b}(?:은|는|이|가)?\s*(?:전액\s*)?(?:부담|지급)','b'),
                       (r'차고지\s*(?:소재)?\s*(?:도시|지자체)(?:가|에서|는)?\s*부담','depot'),
                       (r'공동비로\s*(?:분담|처리|계산)|공동비에\s*(?:더해|합산)','shared')):
        if raw:=re.search(r'(?:공차\s*)?(?:이동비|공차비)(?:는|도|를|을)?\s*'+expr,text):
            keep('travel_payer',value,raw)
    for match in _PM.finditer(text):
        used.append(match.span())
        if '2' in match[0] and not _SOURCE.search(text):
            raise ValueError('이 장비 비교는 재비산 PM10과 장비 자체 PM10 배출을 사용합니다. PM2.5 농도·수혜에는 별도의 경로와 노출 근거가 필요합니다.')
    pattern=_pattern(r'(?:운영|평가|비교|작업)\s*(?:기간|일수)?',r'일(?![월년])')
    if raw:=pattern.search(text) or re.fullmatch(rf'{_VALUE}\s*일(?:입니다|로)?[.!?]?',text):
        keep('days',_value(raw),raw,exact=True)
    global_inputs={
        'common':_pattern(r'(?:장비\s*)?(?:공동\s*(?:비용|계약비)|공동비|공통\s*(?:비용|계약비)|공통비)',_UNIT_COST),
        'travel_rate':_pattern(r'(?:공차\s*)?(?:이동|공차)\s*(?:비용\s*)?단가',r'(?P<currency>원)\s*/\s*km'),
        'work_factor':_pattern(r'(?:작업|청소)\s*(?:차량\s*)?(?:중\s*)?(?:PM\s*10\s*)?(?:배출\s*)?계수',r'g\s*/\s*km'),
        'travel_factor':_pattern(r'(?:공차\s*(?:이동)?|이동)\s*(?:PM\s*10\s*)?(?:배출\s*)?계수',r'g\s*/\s*km'),
    }
    for area,alias in (('a',a),('b',b)):
        global_inputs['direct_'+area]=_pattern(rf'{alias}\s*(?:시별\s*)?(?:직접\s*(?:비용|지출)|직접비)',_UNIT_COST)
        global_inputs['work_'+area]=_pattern(rf'{alias}\s*(?:청소|작업)\s*거리',_UNIT_KM)
        global_inputs['avoided_'+area]=_pattern(rf'{alias}\s*(?:재비산\s*)?(?:PM\s*10\s*)?(?:회피|감축)(?:량|\s*계수)?',r'kg\s*/\s*km')
        part=_pattern(rf'(?:공동비\s*중\s*)?{alias}\s*(?:공동비\s*)?(?:분담률|부담률|몫)',r'%|퍼센트')
        for raw in part.finditer(text):
            share=_value(raw)
            keep('share_a',share if area=='a' else 100-share,raw,exact=True)
    for key,expr in global_inputs.items():
        for raw in expr.finditer(text):
            keep(key,_value(raw),raw,exact=True)

    markers=re.compile(rf'(?:^|[;\n]|(?<=[.?!])\s+)(?P<head>\s*(?P<case>현재|현행|기존|이전안|대안|변경안)\s*(?:차고지)?\s*(?P<owner>{a}|{b})?\s*[:：])')
    heads=list(markers.finditer(text))
    for index,head in enumerate(heads):
        option='current' if head['case'] in ('현재','현행','기존') else 'alternative'
        if head['owner']:
            district='a' if re.fullmatch(a,head['owner']) else 'b'
            record(option+':depot',district,head.span('head'))
        start=head.end()
        stop=heads[index+1].start('head') if index+1<len(heads) else len(text)
        section=text[start:stop]
        targets=(('a',a),('b',b),('outside',r'(?:두\s*도시\s*)?관할\s*밖|관외|외부\s*지역'))
        for key,alias in targets:
            for raw in _pattern(rf'(?:{alias})\s*(?:공차\s*(?:왕복)?|왕복(?:\s*공차)?)',_UNIT_KM).finditer(section):
                keep(option+':travel_'+key,_value(raw),raw,start,exact=True)
    if not heads:
        for option,clock in (('current',r'현재|기존|현행'),('alternative',r'대안|이전할|이전안|변경할')):
            if raw:=re.search(rf'(?:{clock})\s*차고지{_SEP}(?P<owner>{a}|{b})(?=\s|[.,;!?]|$)',text):
                keep(option+':depot','a' if re.fullmatch(a,raw['owner']) else 'b',raw)
    for raw in _RAW.finditer(text):
        if not any(begin<=raw.start() and raw.end()<=end for begin,end in used):
            raise ValueError('값에 적용할 도시와 단위를 확인해 주세요. 비용은 원/일, 공차 왕복과 청소거리는 km/일로 받을 수 있습니다.')
    return items
