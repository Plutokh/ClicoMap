"""Tie one-year budget edits and named commissioning changes to the user's words."""

from math import isfinite, ulp
import re

from clicomap.planning.annual_budget import label

from .extraction_grounding import MONEY_NUM, number_value


NEW = re.compile(r'새\s*질문|처음부터|다른\s*정책')
FOLLOW = re.compile(r'예산|비용|초기비|설치비|운영비|부담|감축|목표|가동|효과|공장|세탁소|차량|단가|가정|근거|지연|늦|개월|개월차|일정|한도', re.I)
_SPLIT = re.compile(r'차량[^.!?\n]{0,28}세탁소[^.!?\n]{0,24}공장|공장[^.!?\n]{0,28}세탁소[^.!?\n]{0,24}차량')
_FISCAL = re.compile(r'(?:초기비|설치비)[^.!?\n]{0,66}(?:운영비|감축\s*목표)|(?:연간|매년)\s*운영비')
_WINDOW = re.compile(r'한\s*해|(?:1|일)\s*년|열두\s*달|12\s*개월|첫해')
_SECTOR = r'차량|세탁소|공장'
_SECTORS = {'차량':'car','세탁소':'laundry','공장':'factory'}
_NAME = r'[가-힣a-zA-Z\d][가-힣a-zA-Z\d_·-]{0,19}'
_MARKER = re.compile(rf'(?:^|[;\n]|(?<=[.?!])\s+)(?P<head>\s*(?:후보\s*)?(?P<sector>{_SECTOR})\s+(?P<name>{_NAME})\s*[:：])')
_SEP = r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
_NUMBER = rf'(?P<value>{MONEY_NUM})'
_AMOUNT = rf'{_NUMBER}\s*(?P<unit>원|억(?=$|[\s,.;!?)\n]|으로|까지|이하|로))'
_SPECIES = re.compile(r'(?<![A-Za-z\d])(?P<species>PM\s*2\.5|PM\s*10|NOx|SOx|VOCs?|NH[3₃]|CO2|CO|질소산화물|초미세먼지)(?![A-Za-z\d]|\.\d)', re.I)
_MASS = rf'{_NUMBER}\s*(?P<unit>kg|㎏|톤|t|g)(?![A-Za-z\d])'
_RAW = re.compile(r'(?<![A-Za-z\d.])-?\d+(?:[,.]\d+)*(?!\d|[,.]\d)')
_UNCERTAIN = re.compile(r'\s*(?:[~∼]|에서\s*(?=\d)|초과|미만|대신|말고|아니라)')
_AFTER = re.compile(rf'\s*(?:직접\s*)?(?:감축(?:량)?\s*)?(?:목표(?:량)?|최소)?{_SEP}{_MASS}', re.I)
_PRIORITY = re.compile(r'\s*(?:감축(?:량)?\s*)?(?:을|를)?\s*(?:우선|최대화)')
_DELAY_REVIEW = re.compile(r'(?:늦어|늦출|늦는|미뤄|미루|지연).{0,32}(?:목표|미달|무너지|비교|어떻)|(?:지연\s*(?:전후|영향)|변경\s*일정\s*비교)')
_DELAY_COUNT = re.compile(r'(?:공장\s*(?P<post>\d+|한|두|세|네)\s*(?:곳|개소)|(?P<pre>\d+|한|두|세|네)\s*(?:곳|개소)의?\s*공장)')
_SOFT = re.compile(r'(?:지연(?:은|을)?|지연\s*가정(?:은|을)?)\s*(?:없음|취소|해제|제외|빼)')
_NAMED_DELAY = re.compile(rf'(?P<sector>{_SECTOR})\s+(?P<name>[a-zA-Z][a-zA-Z\d_-]{{0,19}}|[가-힣\d][가-힣\d_·-]{{0,19}}?)(?=\s*[,，]|(?:와|과|를|을|는|은)(?=\s)|\s+(?:동시에|각각|모두|각|\d))')
_DELAY = re.compile(rf'{_NUMBER}\s*개월(?!차)\s*(?:씩\s*)?(?:가동(?:을)?\s*)?(?:지연|늦|연기|미뤄)')


def starts(text):
    distinct = re.search(r'동시에|각각|별도|두\s*(?:한도|비용)|나눠|구분',text)
    return not NEW.search(text) and bool(_SPLIT.search(text) or distinct and _FISCAL.search(text) and _WINDOW.search(text))


def follows(text):
    return bool(FOLLOW.search(text) or any(re.search(pattern,text) for pattern in _INTENTS.values())
                or _SPECIES.fullmatch(text.rstrip('.?!').strip())
                or any(_PRIORITY.match(text,s.end()) for s in _SPECIES.finditer(text)))


def _pattern(prefix, value):
    return re.compile(rf'(?:{prefix}){_SEP}{value}', re.I)


_MONEY_FIELDS = {
    'capex_limit': _pattern(r'(?:초기비(?:용)?|설치비|초기\s*투자비)\s*(?:예산|한도)(?:\s*한도)?', _AMOUNT),
    'opex_limit': _pattern(r'(?:연간\s*)?운영비\s*(?:예산|한도)(?:\s*(?:은|는|을|를)?\s*(?:매년|연간))?', _AMOUNT),
    'capex': _pattern(r'(?:대당\s*|곳당\s*|단위당\s*)?(?:초기비(?:용)?|설치비|초기\s*투자비)', _AMOUNT),
    'opex': _pattern(r'(?:대당\s*|곳당\s*|단위당\s*)?(?:연간|연|12\s*개월)\s*(?:운영비|유지비)', _AMOUNT),
}
_COUNTS = {
    'capacity': _pattern(r'최대(?:\s*(?:실행|지원|설치))?', rf'{_NUMBER}\s*(?:대|곳|개소|건|개)'),
    'commission': _pattern(r'(?:가동|운영)\s*(?:시작|개시)', rf'{_NUMBER}\s*개월차'),
    'lag': _pattern(r'(?:가동\s*후\s*)?효과\s*(?:지연|시차|발현까지)', rf'{_NUMBER}\s*개월(?!차)'),
    'delay': _pattern(r'(?:^|[,，])\s*(?:가동\s*(?:개시|시작)\s*)?(?:추가\s*)?지연', rf'{_NUMBER}\s*개월(?!차)'),
}
_SCOPE = {
    'local': r'(?:시비|시청\s*부담|지자체\s*부담|지방비)\s*(?:만|기준|관점|부담)',
    'public': r'(?:전체\s*공공\s*(?:부담|지출)|공공지원금)\s*(?:만|기준|관점)?',
    'project': r'(?:자부담\s*포함\s*)?총사업비\s*(?:만|기준|관점)',
}
_BASIS = {
    'first': r'(?:첫해|첫\s*해|1년차)\s*(?:실제|실집행)\s*(?:가동\s*)?운영비',
    'full': r'(?:정상\s*가동|완전\s*가동|풀가동)(?:\s*12\s*개월)?\s*(?:의)?\s*운영비|12\s*개월\s*정상\s*가동\s*운영비',
}
_INTENTS = {
    'diagnosis': r'(?:가장\s*크게\s*막|막는\s*조건|병목|제약.{0,18}완화|미달\s*(?:이유|원인))',
    'evidence': r'(?:공개\s*(?:단가|자료|근거)|비용\s*출처|현장\s*가정|출처와\s*가정)',
    'delay': _DELAY_REVIEW.pattern,
}
_START = re.compile(r'(?:(?:평가|검토|사업)\s*)?(?:시작(?:월)?|기준월)\s*(?:은|는|:|=)?\s*(?P<year>20\d{2})\s*년\s*(?P<month>\d{1,2})\s*월')
_START_ALL = _pattern(r'(?:모든|전체)\s*(?:후보|사업)\s*(?:가동|운영)\s*(?:시작|개시)', rf'{_NUMBER}\s*개월차')
_ANNUAL = re.compile(r'(?:연간|12\s*개월|연)\s*(?:직접\s*)?$')


def _species(match):
    raw = re.sub(r'\s+', '', match['species']).upper().replace('₃','3')
    return {'NOX':'NOx', 'SOX':'SOx', 'VOCS':'VOC', '질소산화물':'NOx', '초미세먼지':'PM2.5'}.get(raw, raw)


def _number(raw):
    value = number_value(raw['value'])
    unit = (raw.groupdict().get('unit') or '').lower()
    factor = {'억':1e8,'톤':1000,'t':1000,'g':.001}.get(unit,1)
    result = value*factor
    if unit in ('원','억') and isfinite(result) and abs(result-round(result))<=2*ulp(result):
        return round(result)
    return result


def extract(text):
    items, spans = {}, []

    def add(key, value, a, b, *, verify=False):
        if verify and _UNCERTAIN.match(text,b):
            raise ValueError(label(key)+'에 최종 적용할 값 하나를 알려주세요.')
        quote = text[a:b].strip()
        if key in items and items[key]['value']!=value:
            raise ValueError(label(key)+'에 적용할 값을 하나로 확인해 주세요.')
        items[key] = dict(key=key,label=label(key),value=value,quote=quote)
        spans.append((a,b))

    def keep(key, value, raw, offset=0, *, verify=False):
        add(key,value,offset+raw.start(),offset+raw.end(),verify=verify)

    markers = list(_MARKER.finditer(text))
    header = text[:markers[0].start('head')] if markers else text
    spans.extend(raw.span() for raw in _WINDOW.finditer(header))
    if (raw:=_FISCAL.search(header)) and not any(pattern.search(header) for pattern in (_MONEY_FIELDS['capex_limit'],_MONEY_FIELDS['opex_limit'])):
        keep('split_context',True,raw)
    for key in ('capex_limit','opex_limit'):
        for raw in _MONEY_FIELDS[key].finditer(header):
            if re.match(r'\s*이상',text[raw.end():]):
                raise ValueError(label(key)+'이 실제 비용의 상한인지 확인해 주세요.')
            keep(key,_number(raw),raw,verify=True)
    for key, patterns in (('scope',_SCOPE),('basis',_BASIS)):
        for value, pattern in patterns.items():
            if raw:=re.search(pattern,header):
                if re.match(r'\s*(?:가|이|는|은)?\s*(?:아니라|말고|대신)',header[raw.end():]):
                    spans.append(raw.span())
                    continue
                keep(key,value,raw)
    for value, pattern in _INTENTS.items():
        if raw:=re.search(pattern,header):
            keep('intent',value,raw)
            break
    if raw:=_START.search(header):
        month=int(raw['month'])
        if not 1<=month<=12:
            raise ValueError('평가 시작월을 1월부터 12월 사이에서 알려주세요.')
        keep('start',f"{raw['year']}-{month:02d}",raw)
    if raw:=_START_ALL.search(header):
        keep('start_all',_number(raw),raw)
    if raw:=_SOFT.search(header):
        keep('clear_delays',True,raw)
    named = list(_NAMED_DELAY.finditer(header))
    delay = _DELAY.search(header)
    if (_DELAY_REVIEW.search(header) or delay) and (raw:=_DELAY_COUNT.search(header)):
        count = raw['post'] or raw['pre']
        keep('delay_count',int(count) if count.isdigit() else {'한':1,'두':2,'세':3,'네':4}[count],raw)
    if named and delay:
        for raw in named:
            add('candidate:'+_SECTORS[raw['sector']]+':'+raw['name']+':delay',
                _number(delay),raw.start(),delay.end(),verify=True)
    elif delay:
        raise ValueError('지연할 후보 이름을 알려주세요. 예: 공장 A와 공장 B를 각각 5개월 지연.')
    for s in _SPECIES.finditer(header):
        if focus:=_PRIORITY.match(header,s.end()):
            add('priority',_species(s),s.start(),focus.end())
        if target:=_AFTER.match(header,s.end()):
            if '목표' not in target[0] and '최소' not in target[0] and not re.match(r'\s*이상',header[target.end():]):
                raise ValueError('제시한 kg이 첫해 최소 감축 목표인지 알려주세요.')
            if re.match(r'\s*(?:/|이하|미만)', header[target.end():]):
                raise ValueError('목표는 비교 기간 전체의 최소 감축량을 kg으로 알려주세요.')
            add('target:'+_species(s),_number(target),s.start(),target.end(),verify=True)
    if _SPECIES.fullmatch(header.rstrip('.?!').strip()) and not markers:
        raw = _SPECIES.search(header)
        keep('priority',_species(raw),raw)
    for index, marker in enumerate(markers):
        a = marker.end()
        b = markers[index+1].start('head') if index+1<len(markers) else len(text)
        part = text[a:b]
        prefix = 'candidate:'+_SECTORS[marker['sector']]+':'+marker['name']+':'
        spans.append(marker.span('head'))
        for key, pattern in {**{key:_MONEY_FIELDS[key] for key in ('capex','opex')}, **_COUNTS}.items():
            for raw in pattern.finditer(part):
                keep(prefix+key,_number(raw),raw,a,verify=True)
        for match in _SPECIES.finditer(part):
            if raw:=_AFTER.match(part,match.end()):
                unit=re.match(r'\s*/\s*년',part[raw.end():])
                if '목표' in raw[0] or not (unit or _ANNUAL.search(part[:match.start()])):
                    raise ValueError(label(prefix+'effect_'+_species(match))+'을 연간 기준으로 알려주세요. 예: 연간 NOx 감축 800kg.')
                add(prefix+'effect_'+_species(match),_number(raw),a+match.start(),a+raw.end()+(unit.end() if unit else 0),verify=True)
        for raw in re.finditer(r'(?P<field>초기비|운영비|감축)\s*(?:근거|출처)\s*[:=]\s*([^,;\n]{1,100})',part):
            field={'초기비':'capex','운영비':'opex','감축':'effect'}[raw['field']]
            keep(prefix+'source_'+field,raw[2].strip().rstrip('.'),raw,a)
    allowed = spans+[r.span() for r in _SPECIES.finditer(text)]
    for raw in _RAW.finditer(text):
        if not any(a<=raw.start() and raw.end()<=b for a,b in allowed):
            raise ValueError('수치의 대상과 단위를 알려주세요. 예: 공장 A: 가동 시작 2개월차, 연간 NOx 감축 800kg.')
    return items
