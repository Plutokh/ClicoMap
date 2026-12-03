"""Read the common fiscal frame and attach individual outcomes to their policy."""

import re

from clicomap.planning.cross_endpoint import EXPOSURE_SPECIES, MASS_SPECIES, field_spec

from .extraction_grounding import MONEY_NUM, number_value


SEP=r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
NUMBER=rf'(?P<value>{MONEY_NUM})'
ROAD=r'노면\s*청소|도로\s*청소|분진\s*흡입차'
VEHICLE=r'저공해차(?:량)?(?:\s*지원)?|친환경차\s*(?:보급|지원)'
PLAN=re.compile(rf'(?<![가-힣A-Za-z])(?:(?P<road>{ROAD})|(?P<vehicle>{VEHICLE}))',re.I)
_COST_CONTEXT=re.compile(r'경제성|비용\s*대비|효과\s*단가|같은\s*\d+\s*년|성과\s*지표|순편익|주민\s*노출')
FOLLOWUP=re.compile(r'기간|년간|할인율|가격\s*기준|불변가격|부담|재원|재정|현재가치|예산|지출|운영비|감축|농도|노출|편익|경계|기준선|'
                    r'다른\s*(?:시|도시|지자체)|효과\s*단가|자료|노면|저공해',re.I)
NEW=re.compile(r'새\s*질문|처음부터|다른\s*정책|최적\s*조합|함께\s*시행|동시\s*시행')
_BOUNDARY_DENIAL=re.compile(r'(?:기준선|경계)[^.!?\n]{0,24}(?:다릅|다르|같지\s*않|동일하지\s*않|공통이\s*아니|아닙니다)')
_BOUND=re.compile(r'(?<![A-Za-z\d.])[-+]?\d+(?:[,.]\d+)*(?!\d|[,.]\d)')
_SPECIES=r'(?P<species>PM\s*2\.5|PM\s*10|NOx|SOx|VOC|NH[3₃]|NO[2₂]|SO[2₂]|O[3₃]|CO(?![A-Za-z0-9₂]))'
_BARE_SPEC=re.compile(_SPECIES,re.I)
_DELIM=re.compile(r'\s*(?:[~∼]|에서\s*(?=\d)|이상|이하|초과|미만|(?:이|가|은|는)?\s*(?:아니라|대신|말고))')


def starts(text):
    seen={raw.lastgroup for raw in PLAN.finditer(text)}
    return seen=={'road','vehicle'} and bool(_COST_CONTEXT.search(text)) and not NEW.search(text)


def label(key):
    return {
        'region_name':'평가 지역', 'scope':'비용 부담 범위','focus':'우선 결과 지표','same_boundary':'공통 기준선과 평가 경계',
        'mass_boundary':'직접 배출 비교 경계','exposure_boundary':'주민 노출 비교 경계',
        'transfer_review':'타 지역 단가 검토','missing_benefits':'미확보 편익은 별도 표시',
    }.get(key,field_spec(key)[0])


def _pattern(phrase,unit):
    return re.compile(rf'(?:{phrase}){SEP}{NUMBER}\s*{unit}',re.I)


_GLOBAL={
    'years':_pattern(r'공통\s*기간|비교\s*기간|평가\s*기간|분석\s*기간|기간',r'년'),
    'price_year':_pattern(r'(?:불변가격\s*)?(?:가격|비용)\s*기준(?:연도)?',r'년'),
    'discount':_pattern(r'(?:연\s*)?(?:실질\s*)?할인율',r'(?:%|퍼센트)'),
}
_HORIZON=re.compile(rf'{NUMBER}\s*년\s*(?:간\s*)?(?:경제성|비용\s*대비|비교|평가)')
_PRICE=re.compile(rf'{NUMBER}\s*년\s*불변\s*가격')
_PLAN_FIELDS={
    'initial':_pattern(r'(?:초기|최초)\s*(?:지출|비용|설치비|사업비)|설치\s*비',r'원(?!\s*/)'),
    'annual':_pattern(r'(?:연간|연)\s*(?:지출|운영비|유지비|비용|부담)|운영비',r'원(?:\s*/\s*년)?(?!\s*/)'),
    'pv':_pattern(r'(?:비용|지출|부담)\s*현재\s*가치|(?:할인된|할인)\s*비용',r'원(?!\s*/)'),
    'benefit':_pattern(r'(?:화폐\s*)?(?:편익|편익가치)\s*현재\s*가치',r'원(?!\s*/)'),
    'population':_pattern(r'(?:같은\s*)?(?:노출\s*평가\s*인구|평가\s*인구|노출\s*인구|평가\s*주민)',r'명'),
    'mass_y':_pattern(rf'연간\s*(?:(?:직접|배출)\s*)*{_SPECIES}\s*(?:직접\s*)?(?:배출\s*)?(?:순)?감축(?:량)?',
                      r'(?P<unit>kg|㎏|t|톤)(?:\s*/\s*년)?(?!\s*/)'),
    'mass_total':_pattern(rf'(?:기간\s*(?:누적|합계|전체)|누적)\s*(?:(?:직접|배출)\s*)*{_SPECIES}\s*(?:배출\s*)?(?:순)?감축(?:량)?',
                          r'(?P<unit>kg|㎏|t|톤)(?!\s*/)'),
    'delta_exposure':_pattern(rf'(?:연평균\s*)?{_SPECIES}\s*(?:(?:연평균|노출|주민)\s*)*(?:농도\s*)?(?:노출\s*)?(?:감소|감축)(?:폭|량)?',
                              r'(?:[μµu]g|㎍)\s*/\s*(?:m³|m3|㎥)(?!\s*/)'),
}
_SCOPE={
    'local':r'(?:지자체|지방자치단체|시청|시비|구비)\s*(?:부담|예산|지출|만)(?:만)?',
    'public':r'전체\s*공공\s*(?:부담|지출|예산)|공공\s*(?:부담|예산|비용)\s*(?:전체|기준|관점)',
    'project':r'(?:사업\s*전체|총사업|공공과\s*민간(?:\s*합계)?)\s*(?:비용|비|지출|기준)',
}
_FOCUS={
    'exposure':r'주민\s*노출(?:을|로|부터)?\s*(?:우선|먼저|기준)|주민\s*노출\s*중심',
    'mass':r'(?:직접\s*배출|배출\s*감축|배출량)\s*(?:을|으로|부터|량을)?\s*(?:먼저|우선|기준)|비용\s*대비\s*성과',
    'cost':r'(?:지자체|지방자치단체|공공)\s*(?:부담|지출|비용)\s*만\s*(?:먼저|볼|보여|보고)|비용\s*만\s*(?:먼저|볼|보여|보고)',
}
_FLAGS={
    'same_boundary':r'(?:같은|공통)\s*(?:기준선|평가\s*기준선)(?:과|과\s*같은|·|및|과\s*동일한)?\s*(?:평가\s*)?(?:경계|지역|대상)\s*(?:를|로|에|에서|은|기준|라고|조건으로|가정)?',
    'transfer_review':r'다른\s*(?:시|도시|지자체)(?:의)?[^.!?\n]{0,40}(?:단가|계수|효과|자료)',
    'missing_benefits':r'(?:자료가\s*없는|미확보|누락된)\s*편익[^.?!\n]{0,30}(?:0|미확보|표시)',
}


def _species(raw):
    normalized=raw.replace(' ','').upper().translate(str.maketrans('₂₃','23'))
    return {'NOX':'NOx','SOX':'SOx'}.get(normalized,normalized)


def extract(text):
    proposals,used={},[]

    def keep(key,value,raw,offset=0):
        if key in proposals and value!=proposals[key]['value']:
            raise ValueError(label(key)+'에 적용할 값이나 범위 하나를 알려주세요.')
        proposals[key]=dict(key=key,label=label(key),value=value,quote=raw[0].strip())
        used.append((offset+raw.start(),offset+raw.end()))

    for key,pattern in (*_GLOBAL.items(),('years',_HORIZON),('price_year',_PRICE)):
        for raw in pattern.finditer(text):
            if _DELIM.match(text,raw.end()):
                raise ValueError(label(key)+'에 적용할 값 하나를 알려주세요.')
            keep(key,number_value(raw['value']),raw)
    for family,patterns in (('scope',_SCOPE),('focus',_FOCUS)):
        for key,pattern in patterns.items():
            if raw:=re.search(pattern,text):
                keep(family,key,raw)
    for key,pattern in _FLAGS.items():
        if key=='same_boundary' and (denied:=_BOUNDARY_DENIAL.search(text)):
            keep(key,False,denied)
            continue
        if raw:=re.search(pattern,text):
            keep(key,True,raw)
    policies=list(PLAN.finditer(text))
    for index,marker in enumerate(policies):
        start=marker.end()
        stop=policies[index+1].start() if index+1<len(policies) else len(text)
        segment=text[start:stop]
        found=[(raw,key) for key,pattern in _PLAN_FIELDS.items() for raw in pattern.finditer(segment)]
        spans=[]
        for raw,key in sorted(found,key=lambda row:(row[0].start(),-len(row[0][0]))):
            if any(raw.start()<stop and raw.end()>start for start,stop in spans):
                continue
            if _DELIM.match(segment,raw.end()):
                raise ValueError(label(marker.lastgroup+'_'+key)+'의 새 값을 하나만 알려주세요.')
            info=raw.groupdict()
            value=number_value(info['value'])
            if key in ('mass_y','mass_total','delta_exposure'):
                species=_species(info['species'])
                exposure=key=='delta_exposure'
                allowed=EXPOSURE_SPECIES if exposure else MASS_SPECIES
                if species not in allowed:
                    raise ValueError('직접 배출 물질과 주민 노출의 농도 물질을 각각 확인해 주세요.')
                keep(marker.lastgroup+('_exposure_species' if exposure else '_mass_species'),species,raw,start)
            if info.get('unit','').lower() in ('t','톤'):
                value*=1000
            keep(marker.lastgroup+'_'+key,value,raw,start)
            spans.append(raw.span())
    all_spans=used+[raw.span() for raw in _BARE_SPEC.finditer(text)]
    for raw in _BOUND.finditer(text):
        if not any(start<=raw.start() and raw.end()<=stop for start,stop in all_spans):
            raise ValueError('어느 사업의 비용·감축·노출 자료인지와 단위를 알려주세요. 비용은 초기·연간 지출 또는 현재가치로 구분합니다.')
    return proposals
