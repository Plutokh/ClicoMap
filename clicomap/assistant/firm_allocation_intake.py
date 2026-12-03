"""Match firm identity, period, spending basis, and pollutant units to the text."""

from math import isfinite,ulp
import re

from clicomap.planning.firm_allocation import FIELDS

from .extraction_grounding import MONEY_NUM,NUM,number_value


_FACTORY=re.compile(r'주물\s*(?:공장|업체)|공장.{0,12}(?:설비\s*지원|방지시설)|사업장.{0,10}방지\s*시설')
_PROTECT=re.compile(r'(?:소규모\s*(?:업체|기업|사업장)|중소\s*사업장)(?:의|을|에|은|이)?[^.!?\n]{0,28}(?:보호|배분|할당|비중|우선|써야)|최소\s*배분')
NEW=re.compile(r'새\s*질문|처음부터|다른\s*정책')
FOLLOW=re.compile(r'업체|지원금|총사업비|예산|집행액|배분|기간|우선|감축|목표|가동|측정|단위|형평|근거|장치|집진|kg',re.I)
_SPEC=re.compile(r'(?<![A-Za-z0-9])(?P<species>NOx|질소산화물|PM\s*2\.5|초미세먼지)(?![A-Za-z0-9]|\.\d)',re.I)
_NUMBER=re.compile(r'(?<![A-Za-z0-9.])-?\d+(?:[,.]\d+)*(?!\d|[,.]\d)')
_SIZE=re.compile(r'(?:^|[,，])\s*(?:규모\s*)?(?P<group>소규모|소기업|일반|그\s*외|비소규모)(?=\s*(?:[,，.]|$))')
_NAME=r'[A-Za-z0-9가-힣][A-Za-z0-9가-힣_-]{0,18}'
_PROJECT=r'[A-Za-z0-9가-힣][A-Za-z0-9가-힣· _-]{0,25}'
_MARKER=re.compile(rf'(?:^|[;\n]|(?<=[.?!])\s+)(?P<head>\s*업체\s+(?P<firm>{_NAME})\s*(?:/\s*|\s+)(?P<project>{_PROJECT}?)\s*[:：])')
_SEP=r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
_VALUE=rf'(?P<value>{MONEY_NUM})'
_MONEY=rf'{_VALUE}\s*(?P<currency>원|억(?=$|[\s.,;!?]|으로|을|이하|까지|에서))'
_RANGE=re.compile(r'\s*(?:~|∼|에서\s*(?=\d)|초과|미만|아니라|말고|대신)')
_NORMAL=re.compile(r'(?:측정\s*단위|가동\s*기간|운영\s*기간|단위와\s*기간).{0,26}(?:통일|맞추|환산|동일한)')
_GOAL_REVIEW=re.compile(r'(?:포기한|놓친|미달한)\s*목표|(?:달성한|달성\s*여부)\s*목표|목표별\s*(?:성공|달성|미달)')
_HARD=re.compile(r'(?:두|모든)\s*목표(?:를|는|도)?\s*(?:모두\s*)?(?:동시에\s*)?(?:필수|반드시|충족해야|둘\s*다\s*지켜)')
_SOFT=re.compile(r'(?:두|모든)\s*목표(?:는|를)?\s*(?:참고|판정)\s*만')
_KIND={'spent':r'실제\s*(?:집행액|지출액|지급액|쓰는\s*돈)(?:의|에서|\s*기준)?',
       'budget':r'(?:전체|총|편성된|정해진)\s*예산(?:의|\s*기준)'}
_SCOPES={'support':r'공공\s*지원금(?:\s*(?:만|기준|예산))|공공보조금\s*(?:기준|예산)',
         'project':r'(?:전체\s*사업비|총사업비)(?:\s*(?:만|기준|예산))|자부담\s*포함\s*총사업비'}


def starts(text):
    return bool(_FACTORY.search(text) and _PROTECT.search(text))


def follows(text):
    return bool(FOLLOW.search(text) or _SPEC.fullmatch(text.rstrip('.?!').strip()))


def label(key):
    extra={'priority':'우선 감축 물질','denominator':'최소 배분율의 기준','scope':'비용 범위','require_targets':'두 목표 필수 여부',
           'review_targets':'목표별 달성 여부 보기','normalization':'측정 단위와 기간 환산','protected_context':'소규모 업체 보호 배분',
           'region_name':'평가 지역'}
    if key.startswith('item:'):
        _,firm,project,field=key.split(':')
        detail=FIELDS.get(field,'감축량 기간 기준' if field.startswith('basis_') else '감축 측정 질량 단위' if field.startswith('mass_unit_') else field+' 직접 감축')
        return f'{firm} {project} {detail}'
    if key.startswith('target:'):
        return key.split(':')[1]+' 목표(kg)'
    return FIELDS.get(key,extra.get(key,key))


def _match(phrase,unit):
    return re.compile(rf'(?:{phrase}){_SEP}{unit}',re.I)


_FIRM_CAP=_match(r'(?:업체\s*(?:별|당)|기업\s*(?:별|당))\s*(?:지원금\s*)?(?:상한|한도|최대)?|한\s*업체에[^,;.!?\n]{0,29}?(?:상한|한도|최대)',_MONEY)
_YEARS=_match(r'(?:공통\s*)?(?:평가|비교)\s*기간',rf'{_VALUE}\s*년')
_BUDGET=_match(r'(?:총\s*)?예산(?:\s*한도)?',_MONEY)
_SHARE=_match(r'소규모\s*(?:최소\s*)?(?:배분율|배분\s*비중|비중)|(?:사업비|지원금|예산|집행액|지출액)(?:의)?',rf'{_VALUE}\s*(?:%|퍼센트)')
_RATES=rf'{_VALUE}\s*(?P<unit>kg|㎏|g|톤|t)(?![A-Za-z0-9])(?:\s*/\s*(?P<time>h|시간|일|년)(?![A-Za-z0-9]))?'
_EFFECT=re.compile(rf'\s*(?:(?:직접|순|연간|누적)\s*)*(?:감축(?:량)?\s*)?{_SEP}{_RATES}',re.I)
_TARGET=re.compile(rf'\s*(?:(?:직접|순)\s*)*(?:감축\s*)?(?:목표(?:량)?|최소)?{_SEP}{_RATES}',re.I)
_ROW_FIELDS={'support':_match(r'(?:공공\s*)?(?:지원금|보조금)',_MONEY),'project':_match(r'(?:총사업비|자부담\s*포함\s*사업비)',_MONEY),
             'hours':_match(r'(?:실제\s*)?가동(?:시간)?',rf'{_VALUE}\s*시간'),'days':_match(r'(?:실제\s*)?가동(?:일(?:수)?|기간)?',rf'{_VALUE}\s*일')}


def _species(raw):
    return 'NOx' if raw['species'].lower() in ('nox','질소산화물') else 'PM2.5'


def _value(raw):
    data=raw.groupdict()
    number=number_value(data['value'])
    if data.get('currency')=='억':
        number*=1e8
    elif data.get('unit','').lower() in ('t','톤'):
        number*=1000
    elif data.get('unit','').lower()=='g':
        number/=1000
    if data.get('currency') and isfinite(number) and abs(number-round(number))<=2*ulp(number):
        return round(number)
    return number


def extract(text,*,opening=False):
    items,used={},[]

    def keep(key,value,start,end,*,check=False):
        tail=text[end:]
        if check and (_RANGE.match(tail) or key=='share' and re.match(r'\s*이하',tail)
                      or key=='firm_cap' and re.match(r'\s*이상',tail)):
            raise ValueError(label(key)+'에 적용할 조건 하나를 알려주세요.')
        if key in items and items[key]['value']!=value:
            raise ValueError(label(key)+'의 값을 하나로 확인해 주세요.')
        items[key]=dict(key=key,label=label(key),value=value,quote=text[start:end].strip())
        used.append((start,end))

    def put(key,value,raw,offset=0,**kw):
        keep(key,value,offset+raw.start(),offset+raw.end(),**kw)

    markers=list(_MARKER.finditer(text))
    header=text[:markers[0].start('head')] if markers else text
    if opening and (raw:=_PROTECT.search(header)):
        put('protected_context',True,raw)
    for key,pattern in (('firm_cap',_FIRM_CAP),('years',_YEARS),('budget',_BUDGET),('share',_SHARE)):
        for raw in pattern.finditer(header):
            put(key,_value(raw),raw,check=True)
    for key,values in (('denominator',_KIND),('scope',_SCOPES)):
        for value,pattern in values.items():
            if raw:=re.search(pattern,header):
                put(key,value,raw)
    for key,pattern,value in (('normalization',_NORMAL,True),('review_targets',_GOAL_REVIEW,True),
                              ('require_targets',_HARD,True),('require_targets',_SOFT,False)):
        if raw:=pattern.search(header):
            put(key,value,raw)
    for species in _SPEC.finditer(header):
        after=header[species.end():]
        name=_species(species)
        if focus:=re.match(r'\s*(?:감축(?:량)?\s*)?(?:를|을|가|이|부터)?\s*우선',after):
            keep('priority',name,species.start(),species.end()+focus.end())
        if raw:=_TARGET.match(header,species.end()):
            quote=raw[0]
            if '목표' not in quote and '최소' not in quote and not re.search(r'(?:목표(?:는|량)?|최소|적어도)\s*$',header[:species.start()]) \
                    and not re.match(r'\s*이상',header[raw.end():]):
                raise ValueError('이 수치가 달성할 직접 감축 목표인지 확인해 주세요.')
            if raw['time'] or re.match(r'\s*이하',header[raw.end():]):
                raise ValueError('목표는 공통 평가기간의 누적 최소 감축량으로 알려주세요.')
            keep('target:'+name,_value(raw),species.start(),raw.end(),check=True)
    for index,marker in enumerate(markers):
        start=marker.end()
        end=markers[index+1].start('head') if index+1<len(markers) else len(text)
        part=text[start:end]
        prefix=f"item:{marker['firm']}:{marker['project'].strip()}:"
        if raw:=_SIZE.search(part):
            put(prefix+'group','small' if raw['group'] in ('소규모','소기업') else 'other',raw,start)
        for key,pattern in _ROW_FIELDS.items():
            for raw in pattern.finditer(part):
                put(prefix+key,_value(raw),raw,start,check=True)
        for species in _SPEC.finditer(part):
            if raw:=_EFFECT.match(part,species.end()):
                name=_species(species)
                basis={None:'total','h':'hours','시간':'hours','일':'days','년':'years'}[raw['time'].lower() if raw['time'] else None]
                if re.match(r'\s*/',part[raw.end():]):
                    raise ValueError('감축량의 시간 단위를 kg/시간, kg/일, kg/년 또는 기간 누계로 알려주세요.')
                if not raw['time'] and '연간' in raw[0]:
                    basis='years'
                keep(prefix+name,_value(raw),start+species.start(),start+raw.end(),check=True)
                keep(prefix+'basis_'+name,basis,start+species.start(),start+raw.end())
                if raw['unit'].lower() in ('g','톤','t'):
                    keep(prefix+'mass_unit_'+name,'g' if raw['unit'].lower()=='g' else 't',start+species.start(),start+raw.end())
        if raw:=re.search(r'(?:자료\s*)?(?:근거|출처)\s*[:=]\s*([^,;.!?\n]{1,90})',part):
            put(prefix+'source',raw[1].strip(),raw,start)
        if any(key.startswith(prefix) for key in items):
            used.append(marker.span('head'))
    if _SPEC.fullmatch(header.rstrip('.?!').strip()) and not markers:
        raw=_SPEC.search(header)
        put('priority',_species(raw),raw)
    species_spans=[raw.span() for raw in _SPEC.finditer(text)]
    for raw in _NUMBER.finditer(text):
        if not any(start<=raw.start() and raw.end()<=end for start,end in (*used,*species_spans)):
            raise ValueError('수치를 조건 또는 업체 사업에 연결해 주세요. 비용은 원, 직접 감축은 kg·kg/시간·kg/일 등으로 적을 수 있습니다.')
    return items
