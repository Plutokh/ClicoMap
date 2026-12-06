"""Read cost timing and comparable A/B inputs from explicit Korean spans."""

import re

from clicomap.data_access.lifecycle_references import PPS_ASSETS
from clicomap.planning.asset_lifecycle import FLAGS, VARIANT_FIELDS, field_spec

from .extraction_grounding import MONEY_NUM, number_value


SEP = r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
NUMBER = rf'(?P<value>{MONEY_NUM})'
_CASH_TERMS = re.compile(r'현재\s*가치|할인율|잔존\s*가치|매각\s*(?:가치|시세)|장치\s*수명|장비\s*수명|철거\s*비용|필터\s*교체\s*주기|조달청.{0,12}내용\s*연수')
_PPS = re.compile(r'조달청\s*(?:고시(?:의)?\s*)?(?:기준\s*(?:장비\s*)?수명|내용\s*연수)')
_PPS_NAMES = {code:re.compile(r'\s*'.join(name)) for code,(name,_) in PPS_ASSETS.items()}
_PIMAC = re.compile(r'(?:예타|예비\s*타당성\s*조사)\s*(?:수행\s*총괄\s*지침|지침|기준)?\s*(?:의\s*)?(?:사회적\s*)?할인율')
_EXCLUSION = re.compile(r'\s*(?:은|는|을|를|도)?\s*(?:빼고|제외|말고|쓰지|적용하지)')
_DOMAINS = {'cooking':re.compile(r'조리매연|음식점|식당|숯불|직화\s*구이'),
            'heating':re.compile(r'난방|보일러|히트펌프|열원'),
            'equipment':re.compile(r'장치|장비|설비|집진기|시설')}
FOLLOWUP = re.compile(r'비용|투자|가격|교체|철거|잔존|매각|장부|수명|기간|할인|현재가치|가동|운영|필터|정비|현금|감축|'
                      r'주민\s*편익|비용\s*관점|공공\s*(?:예산|지출)|민간\s*사업|(?:점주|업체)\s*부담|조달청|A안|B안|시비|절감|수입|수익|매출|물가',re.I)
OTHER = re.compile(r'최적\s*(?:배분|조합)|정책\s*포트폴리오|다른\s*(?:시군구|지역|사업|정책)|처음부터|새\s*질문')
_MARKER = re.compile(r'(?<![A-Za-z가-힣])(?:(?P<a>A\s*안)|(?P<b>B\s*안)|(?P<common>공통|두\s*안\s*모두|양쪽\s*모두))'
                     r'(?=\s|$|[:：은는이의가,])',re.I)
_AFTER = re.compile(r'^\s*(?:(?:(?:의|은|는|이|가)(?=\s)|[:：])\s*)?')
_COMPARE_LIFE = re.compile(rf'(?:장비\s*|장치\s*|설비\s*)?수명{SEP}(?P<before>{MONEY_NUM})\s*년\s*'
                           rf'(?:대신|대비|과)\s*(?P<after>{MONEY_NUM})\s*년')
_CHANGE = re.compile(r'\s*(?:~|∼|에서\s*(?=\d)|이상|이하|초과|미만|(?:이|가|은|는)?\s*(?:말고|아니라|대신))')
_NUMBER = re.compile(r'(?<![A-Za-z\d.])[-+]?\d+(?:[,.]\d+)*(?!\d|[,.]\d)')


def starts(text):
    equipment = any(pattern.search(text) for pattern in _DOMAINS.values())
    equipment |= bool(_PPS.search(text) and any(pattern.search(text) for pattern in _PPS_NAMES.values()))
    return bool((starts_fixed(text) or _CASH_TERMS.search(text) and equipment)
                and not re.search(r'최적\s*(?:배분|조합)|정책\s*포트폴리오',text))


def starts_fixed(text):
    """Recognize a declared owner's cashflow, even without a device name."""
    return bool(_FIXED_REVIEW.search(text) and _PATTERNS['initial'].search(text) and _PATTERNS['annual_om'].search(text)
                and not re.search(r'예산\s*배분|지원\s*대상\s*선정|최대\s*지원량|운영비\s*한도', text))


def label(key):
    if key in FLAGS:
        return {'demolition_requested':'철거 비용 검토','residual_requested':'잔존가치 검토','effect_requested':'물리 감축과 주민 영향',
                'filter_evidence':'필터 정비 근거 확인','asset_evidence':'중고 매각·회계 장부가 구분',
                'fixed_cashflow':'명시한 연간 현금흐름','constant_prices':'물가 상승 제외'}[key]
    return {'domain':'대상 사업', 'region_name':'대상 지역', 'operation':'수명 만료 뒤 운영 방식',
            'city_flows':'시비 지출·절감의 범위',
            'annual_cash_basis':'연간 현금 유입 구분',
            'perspective':'비용 부담 관점', 'pollutant':'감축 지표', 'discount_reference':'할인율 공개 기준',
            'life_reference':'조달청 물품분류', 'a_life_reference':'A안 조달청 물품분류',
            'b_life_reference':'B안 조달청 물품분류'}.get(key,field_spec(key)[0])


def _pattern(phrase,unit):
    return re.compile(rf'(?:{phrase}){SEP}{NUMBER}\s*{unit}',re.I)


def _money(phrase,allowed_rate=False,*,initial_cost=False):
    suffix=r'(?:\s*/\s*년)?(?!\s*/)' if allowed_rate else r'(?!\s*/)'
    if initial_cost:
        suffix+=r'(?!\s*(?:은|는|이|가|을|를)?\s*(?:총\s*)?(?:예산|한도|상한))'
    return _pattern(phrase,r'(?:원|(?<=[억만조])(?=$|[^\d가-힣]|이면|이고|입니다|으로|으로는))'+suffix)


_PATTERNS = {
    'horizon': _pattern(r'(?:효과\s*)?평가\s*기간|분석\s*기간|운영\s*기간|(?:같은|고정된)\s*기간',r'년'),
    'life': _pattern(r'(?:장치|장비|설비|사용|내용)\s*수명|내용\s*연수|수명',r'년'),
    'discount': _pattern(r'(?:연\s*)?(?:실질\s*)?할인율',r'(?:%|퍼센트)'),
    'price_year': _pattern(r'(?:불변\s*가격\s*)?(?:가격|비용|불변가격)\s*기준\s*(?:연도|년)?',r'년'),
    'initial': _money(r'(?:초기|최초)\s*(?:설치\s*비|투자\s*비?|구입\s*비)|(?:장비\s*)?초기비|(?<!재)설치\s*비|설비(?:\s*비용|\s*비)?',initial_cost=True),
    'replacement': _money(r'(?:장치|장비|설비)\s*교체\s*(?:비용|비)|교체\s*비용|교체비'),
    'replacement_year': _pattern(r'(?:계획\s*(?:된|한)?\s*)?(?:(?:장치|장비|설비)\s*)?교체\s*(?:연도|시점)',r'년(?:차|째|\s*말)?'),
    'demolition_year': _pattern(r'철거\s*(?:비용|비)?(?:도)?(?:\s*(?:시점|연도))?',r'년(?:차|째|\s*말)'),
    'annual_om': _money(r'(?:연간|매년|연)\s*(?:총\s*)?(?:운영비|운영\s*비용)|운영비\s*합계|(?:운영비|운영\s*비용)\s*(?:가|는|은|이|:)?\s*(?:매년|해마다|연간|연)',True),
    'annual_savings': _money(r'(?:연간|매년|연)\s*(?:예상\s*)?(?:(?:운영비|지출)\s*)?절감(?:액|금액)?',True),
    'annual_other_om': _money(r'(?:필터\s*제외\s*)?(?:연간|연)\s*기타\s*(?:운영비|유지비)|필터\s*제외\s*(?:연간|연)\s*(?:운영비|유지비)',True),
    'annual_filter': _money(r'(?:연간|연)\s*(?:필터비|필터\s*교체비|필터\s*비용)',True),
    'filter_cost': _money(r'필터\s*(?:교체\s*)?(?:1\s*)?회(?:\s*당)?\s*(?:교체비|비용|필터비)?'),
    'filter_interval': _pattern(r'필터\s*교체\s*(?:주기|간격)',r'년'),
    'demolition': _money(r'(?:종료\s*(?:시|때)\s*)?(?:철거|해체)\s*(?:비용|비)'),
    'residual': _money(r'(?:종료\s*(?:시|때)\s*)?(?:잔존\s*가치|순\s*매각\s*(?:대금|수입)|(?:종료\s*)?회수액)'),
    'book': _money(r'(?:회계\s*)?장부\s*(?:가|가치|금액)'),
    'annual_effect': _pattern(r'(?:연간|연)\s*(?:PM\s*2\.5|PM\s*10|NOx|SOx|VOC)?\s*(?:감축량|감축)',r'kg(?:\s*/\s*년)?'),
}
_EXTRA_HORIZON = re.compile(rf'{NUMBER}\s*년\s*(?:간\s*(?:운영|비교|평가)|비교|평가)')
_FISCAL_HORIZON = re.compile(rf'{NUMBER}\s*년(?:간|\s*동안)?\s*(?:(?:동안의|간의)\s*)?(?:시비\s*부담|실제\s*부담|순\s*부담|현금\s*흐름|비용\s*현재\s*가치)')
_EXTRA_YEAR = re.compile(rf'{NUMBER}\s*년\s*불변\s*가격')
_SAVING_FIRST = re.compile(rf'(?:연간|매년|연)\s*{NUMBER}\s*원\s*(?:씩\s*)?(?:운영비\s*)?절감')
_RECEIPT_LABEL = r'(?:운영\s*)?(?:수입|수익|매출(?:액)?)'
_ANNUAL_RECEIPTS = _money(rf'(?:연간|매년|연)\s*{_RECEIPT_LABEL}|{_RECEIPT_LABEL}{SEP}(?:연간|매년|연)',True)
_ZERO_COST = {
    'annual_om':re.compile(r'(?:연간\s*)?(?:총\s*)?운영비(?:가|는)?\s*없(?:음|어요|습니다|다)'),
    'demolition':re.compile(r'(?:철거비|철거\s*비용)(?:가|는)?\s*없(?:음|어요|습니다|다)'),
    'residual':re.compile(r'(?:잔존가치|회수액)(?:가|는)?\s*없(?:음|어요|습니다|다)'),
}
_MODE = {
    'replace':re.compile(r'(?:수명\s*(?:만료\s*)?(?:때|마다|이후)\s*)?(?:교체(?:해|해서|하고)\s*(?:계속|끝까지|운영\s*유지)|계속\s*교체)'),
    'stop':re.compile(r'(?:수명\s*(?:만료|끝)(?:\s*시|\s*에|\s*후)?\s*|교체\s*없이\s*)운영\s*(?:중단|종료|끝)'),
}
_SAME = re.compile(r'(?:장비\s*)?교체\s*비(?:용)?(?:은|는)?\s*(?:초기\s*(?:설치|투자)\s*비(?:용)?|초기와)\s*(?:와|과)?\s*(?:같(?:게|음|습니다|다)|동일)')
_CITY = re.compile(r'(?:시비|시청\s*부담|시\s*예산)\s*(?:부담|지출|관점|기준|만으로)')
_VIEW = {'private':re.compile(r'(?:민간\s*사업|점주\s*부담|업체\s*부담)(?:의)?\s*(?:관점|기준)'),
         'public':re.compile(r'공공\s*(?:예산|지출)(?:의)?\s*(?:관점|기준)'),
         'equipment':re.compile(r'(?:설비|장비|설치·운영)\s*(?:비용|비)\s*(?:전체|관점|기준)'), 'city':_CITY}
_FIXED_REVIEW = re.compile(r'현재\s*가치|할인율|현금\s*흐름|미할인|실제\s*부담|순\s*부담|'+_CITY.pattern)
_EXPLICIT_CITY = re.compile(r'(?:(?:설치비.{0,24}운영비(?:.{0,20}절감(?:액|금액)?)?|두\s*(?:금액|비용)|세\s*(?:비용|금액|항목)|입력한\s*금액)'
                            r'[^.!?\n]{0,22}(?:모두|전부|전액|같은)|(?:셋|둘)\s*다)'
                            r'\s*시비(?:\s*(?:기준|로|입니다|부담|지출|에서)|(?=[\s.!?]|$))')
_CITY_CONFLICT = re.compile(r'(?:절감(?:액|분)?|운영비|설치비)[^.!?,\n]{0,17}(?:민간|업체|국비|도비|타\s*재원)')
_PRICE_STEADY = re.compile(r'물가\s*(?:상승|인상|변동)(?:률)?\s*(?:은|는|을|를)?\s*(?:일단\s*|이번에는\s*)?(?:빼|제외|없|무시|반영하지|적용하지)')
_PRICE_INFLATION = re.compile(r'물가\s*(?:상승|인상|변동)(?:률)?\s*(?:은|는|을|를)?[^.!?\n]{0,16}(?:포함|반영|적용)')
_PM = re.compile(r'PM\s*2\.5|PM\s*10|NOx|SOx|\bVOC\b',re.I)


def extract(text):
    proposals,covered={},[]

    def keep(key,value,quote,span):
        if key in proposals and value!=proposals[key]['value']:
            raise ValueError(label(key)+'은 하나만 지정하거나 A안·B안으로 나눠 주세요.')
        proposals[key]=dict(key=key,label=label(key),value=value,quote=quote.strip())
        covered.append(span)

    def match(key,value,raw,offset=0):
        keep(key,value,raw[0],(offset+raw.start(),offset+raw.end()))

    if _CASH_TERMS.search(text):
        for name,pattern in _DOMAINS.items():
            if raw:=pattern.search(text):
                if name!='equipment' or starts(text):
                    match('domain',name,raw)
                break
    if starts_fixed(text) and (raw:=_FIXED_REVIEW.search(text)):
        match('fixed_cashflow',True,raw)
    if raw:=_PRICE_STEADY.search(text):
        match('constant_prices',True,raw)
    elif _PRICE_INFLATION.search(text):
        raise ValueError('물가 상승을 반영한 지출은 불변가격 비교와 범위가 다릅니다. 같은 가격 기준에서 산정한 연간 금액을 알려주세요.')
    comparison=_COMPARE_LIFE.search(text)
    if comparison:
        for option,tag in (('a_','before'),('b_','after')):
            match(option+'life',number_value(comparison[tag]),comparison)
    markers=list(_MARKER.finditer(text))
    sections=[('',0,markers[0].start() if markers else len(text))]
    sections.extend((marker.lastgroup+'_' if marker.lastgroup!='common' else '',marker.end(),
                     markers[i+1].start() if i+1<len(markers) else len(text)) for i,marker in enumerate(markers))
    for prefix,begin,end in sections:
        if begin:
            begin+=_AFTER.match(text[begin:end]).end()
        part=text[begin:end]
        matches=[(raw,key,number_value(raw['value'])) for key,pattern in _PATTERNS.items() for raw in pattern.finditer(part)]
        for key,pattern in (('horizon',_EXTRA_HORIZON),('horizon',_FISCAL_HORIZON),('price_year',_EXTRA_YEAR),('annual_savings',_SAVING_FIRST)):
            matches.extend((raw,key,number_value(raw['value'])) for raw in pattern.finditer(part))
        receipts=list(_ANNUAL_RECEIPTS.finditer(part))
        if receipts and any(key=='annual_savings' for _,key,_ in matches):
            raise ValueError('연간 운영 수입과 절감을 따로 입력하셨습니다. 같은 회계 범위에서 비용에서 차감할 연간 합계를 알려주세요.')
        matches.extend((raw,'annual_savings',number_value(raw['value'])) for raw in receipts)
        matches.extend((raw,key,0) for key,pattern in _ZERO_COST.items() for raw in pattern.finditer(part))
        matches.extend((raw,'operation',mode) for mode,pattern in _MODE.items() for raw in pattern.finditer(part))
        matches.extend((raw,'replacement_same',True) for raw in _SAME.finditer(part))
        busy = []
        if comparison:
            busy.append((comparison.start()-begin,comparison.end()-begin))
        for raw,key,value in sorted(matches,key=lambda row:(row[0].start(),-len(row[0][0]))):
            if any(raw.start()<stop and raw.end()>start for start,stop in busy):
                continue
            if _CHANGE.match(part,raw.end()):
                raise ValueError(label(key)+'의 변경할 값을 하나만 알려주세요.')
            if prefix and key not in VARIANT_FIELDS:
                raise ValueError('평가기간·가격 기준연도·할인율은 두 안에 공통으로 알려주세요.')
            match(prefix+key,value,raw,begin)
            if raw.re is _ANNUAL_RECEIPTS:
                match(prefix+'annual_cash_basis','revenue',raw,begin)
            busy.append(raw.span())
        if (prefix+'life' not in proposals and not comparison
                and (authority:=_PPS.search(part)) and not _EXCLUSION.match(part,authority.end())):
            assets = [(code,raw) for code,pattern in _PPS_NAMES.items() for raw in pattern.finditer(part)]
            if len({code for code,_ in assets}) != 1:
                raise ValueError('조달청 내용연수를 적용할 장비 품명을 하나로 알려주세요. 대안이 다르면 A안·B안으로 구분해 주세요.')
            code,raw=assets[0]
            match(prefix+'life_reference',code,raw,begin)
    if 'discount' not in proposals and (rule:=_PIMAC.search(text)) and not _EXCLUSION.match(text,rule.end()):
        match('discount_reference','pimac-2026-05-29',rule)
    for sense,pattern in _VIEW.items():
        if raw:=pattern.search(text):
            if not _CHANGE.match(text,raw.end()):
                match('perspective',sense,raw)
    for value,pattern in (('unconfirmed',_CITY_CONFLICT),('confirmed',_EXPLICIT_CITY)):
        if raw:=pattern.search(text):
            if value=='confirmed':
                if re.match(r'\s*(?:이|가|은|는)?\s*(?:아니|말고|외)',text[raw.end():]):
                    value='unconfirmed'
                elif not re.search(r'절감|세\s*(?:금액|항목|비용)|셋\s*다|입력한\s*금액',raw[0]):
                    value='costs'
            match('city_flows',value,raw)
            break
    for raw in _PM.finditer(text):
        key=raw[0].upper().replace(' ','')
        match('pollutant',{'NOX':'NOx','SOX':'SOx'}.get(key,key),raw)
    flags={
        'demolition_requested':r'철거|해체', 'residual_requested':r'잔존가치|중고\s*매각|회수액',
        'effect_requested':r'주민\s*편익|(?:비용과\s*)효과(?:가|를|\s*변화)|감축',
        'filter_evidence':r'(?:업체\s*설명|정비\s*기록|필터.*(?:근거|어디에서))',
        'asset_evidence':r'(?:중고\s*매각.*장부가|장부가.*(?:용도|비교))',
    }
    for key,phrase in flags.items():
        if raw:=re.search(phrase,text):
            match(key,True,raw)
    for raw in _NUMBER.finditer(text):
        if not any(start<=raw.start() and raw.end()<=end for start,end in covered):
            raise ValueError('숫자에 평가기간·가격 기준·장비 비용·감축량 중 해당 항목과 단위를 함께 알려주세요.')
    return proposals
