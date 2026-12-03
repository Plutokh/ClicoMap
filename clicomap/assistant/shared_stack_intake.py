"""Attach explicitly named emission shares and rates to two controls."""

import re

from clicomap.planning.shared_stack import LABELS

from .extraction_grounding import ALIASES, MONEY_NUM, NEG, VALUE_ATTACHMENT, number_value


A=r'(?:방지\s*시설|집진\s*(?:기|시설)|배출\s*저감\s*설비)'
B=r'(?:연료\s*(?:전환|교체|변경))'
CHANGE=r'새\s*질문|처음부터|다른\s*정책'
NEW=re.compile(CHANGE)
_SHARED=re.compile(r'(?:같은|동일한|공통)\s*(?:배출원|배출구|배출\s*흐름)|공유\s*(?:배출원|대상)|중복\s*(?:감축|대상|배출)|단독\s*효과.{0,24}(?:더하지|합산하지)')
_AFTER=r'(?:를|을)?\s*(?:적용\s*)?(?:이후|다음(?:의|에)?|후)\s*(?:의\s*)?'
_AMOUNT=rf'(?P<value>{MONEY_NUM})'
_MASS=rf'(?:(?P<mass_days>{MONEY_NUM})\s*일\s*(?:전체|합계|동안|치)\s*)?{_AMOUNT}\s*(?P<unit>kg|㎏|톤|t)(?![A-Za-z0-9])(?:\s*/\s*(?P<rate>년))?'
_EFF=r'(?:(?:단독|직접|추가)\s*)?(?:순)?(?:감축률|저감률|제거율|효율)'
_BY=r'(?:의\s*)?(?:기준\s*)?(?:배출(?:량)?\s*(?:중\s*)?)?(?:대상\s*)?(?:몫|비율|비중|분율)?'
_CUTOFF=re.compile(r'\s*(?:~|∼|이상|이하|초과|미만|에서\s*(?=\d))')
_BOUND=re.compile(r'(?<![a-zA-Z0-9.])-?\d+(?:[,.]\d+)*(?!\d|[,.]\d)')
_SPECIES=re.compile(r'(?<![A-Za-z0-9])(?:'+'|'.join(f'(?P<{name.replace(".","_")}>{r})' for name,r in ALIASES.items())+r')(?![A-Za-z0-9]|\.\d)',re.I)
_EXCLUSIVE=re.compile(r'(?:평가\s*기간|전체\s*기간)(?:\s*(?:동안|에|에는))?[^.?!\n]{0,24}(?:한\s*조치|하나)\s*만(?:\s*(?:선택|운영|가동))?|'
                      r'(?:두\s*조치\s*중\s*)?(?:한\s*조치|하나)\s*만\s*(?:선택|골라|계속\s*가동|계속\s*운영)')
_ALTERNATE=re.compile(r'교대(?:로)?\s*(?:가동|운영|운전)|번갈아\s*(?:가동|운영|돌리|운전)|시간대를?\s*나눠\s*(?:가동|운영)')
_AMBIGUOUS=re.compile(r'(?:한\s*조치|하나)\s*만\s*(?:동시에\s*)?(?:가동|운영|작동)|동시\s*(?:가동|운전|운영)(?:은|는|이)?\s*(?:불가|금지|못)|'
                      r'같이\s*(?:돌릴|쓸)\s*수\s*없')
_JOINT=re.compile(r'(?:두\s*조치(?:를|는)?\s*)?(?:병행|동시(?:에)?\s*(?:가동|운영)|(?:같이|함께)\s*(?:시행|가동|운영|적용)|두\s*조치를\s*같이)(?![^.!?\n]{0,10}(?:불가|못|안\s*돼))')
_THROUGHPUT=re.compile(r'(?:원료\s*처리량|생산량|처리\s*물량|조업\s*활동량)(?:은|는|이|을|도)?[^.!?\n]{0,35}?(?P<state>같(?:아|다|습|게)|동일|다르|다릅|같지\s*않|달라|변경)',re.I)
_CANCEL_EQUAL=re.compile(r'동일(?:하지|한\s*게)\s*(?:않|아니)|같(?:은|지)\s*(?:게\s*)?(?:아니|않)')
_EVIDENCE=re.compile(r'(?:원래|기존|기준)\s*배출량.{0,20}(?:상한|근거|출처).{0,29}(?:어떤|확인|알려|봐)|(?:어떤|무슨)\s*(?:근거|자료).{0,22}(?:상한|확인)')
_COMPARE=re.compile(r'(?:처리|적용)\s*순서(?:에\s*따라|별|를)?(?:\s*(?:바꾸|바뀌|달라|비교|보여))?|두\s*순서(?:를|의|도|는)?\s*(?:비교|대조|보여)|어느\s*순서|순서(?:를|가)?\s*(?:바꾸|바뀌면)')
_DEFAULT_RATES=re.compile(r'후속\s*(?:감축률|저감률|효율)(?:은|는|이|도)?\s*(?:두\s*조치|양쪽|두\s*순서)(?:\s*모두)?\s*단독(?:\s*(?:감축률|효율)|률)(?:과|을)?\s*(?:같|그대로|적용)')
_UNIFORM=re.compile(r'기준\s*배출(?:량)?(?:은|는|이)?\s*(?:시간에\s*)?(?:고르게|균등하게)\s*(?:발생|분포)(?:합니다|한다고|하지\s*않습니다|하지\s*않는다)?')
FOLLOW=re.compile(r'방지\s*시설|집진|연료\s*(?:전환|변경)|기준\s*배출|처리량|공통\s*(?:대상|비중|평가)|배출원|상한|기간|가동|교대|순서|효율|감축률|출처|근거|연간\s*합계',re.I)


def starts(text):
    return bool(re.search(A,text) and re.search(B,text) and _SHARED.search(text))


def follows(text):
    return bool(FOLLOW.search(text) or _SPECIES.fullmatch(text.rstrip('.?!').strip()))


def label(key):
    return {
        'species':'직접 배출 물질','region_name':'평가 지역','scope':'배출량 기간','operation':'운영 제한',
        'order':'우선 계산할 적용 순서','same_throughput':'기준과 대안 원료 처리량 동일 여부',
        'review_evidence':'기준 배출량 증빙 보기','compare_orders':'두 처리 순서 비교','shared_review':'동일 배출원 조건',
        'uniform_emissions':'기준 배출의 시간 균등 가정','baseline_source':'기준 배출량 자료',
        'upper_source':'상한의 근거','efficiency_source':'감축률 자료','window_basis_time':'가동시간 비중 입력',
        'reuse_default_rates':'두 순서의 후속률에 단독 감축률 적용',
    }.get(key,LABELS.get(key,(key,''))[0])


def _match(phrase,unit):
    return re.compile(rf'(?:{phrase}){VALUE_ATTACHMENT}{unit}',re.I)


_PERCENT=rf'{_AMOUNT}\s*(?:%|퍼센트|프로)'
_FIELDS={
    'baseline':_match(r'(?:(?P<annual>연간|연평균)\s*)?(?:두\s*조치\s*전|조치\s*전|기준|원래|기존)\s*(?:총\s*)?배출량',_MASS),
    'upper':_match(r'(?:(?P<annual>연간)\s*)?(?:(?:원래|기준|기존|총|조치\s*전)\s*)?배출량(?:의)?\s*(?:상한|최대(?:치|값)?)',_MASS),
    'days':_match(r'(?:공통\s*)?(?:평가|비교|검토)\s*기간',rf'{_AMOUNT}\s*일'),
    'a_after_b':_match(rf'{B}{_AFTER}{A}\s*(?:의\s*)?{_EFF}',_PERCENT),
    'b_after_a':_match(rf'{A}{_AFTER}{B}\s*(?:의\s*)?{_EFF}',_PERCENT),
    'shared':_match(rf'(?:두\s*조치(?:의)?\s*)?(?:공유|공통|중복|겹치는)\s*(?:대상|부분|배출원)?\s*{_BY}',_PERCENT),
    'a_only':_match(rf'{A}\s*만(?:의)?\s*{_BY}',_PERCENT),
    'b_only':_match(rf'{B}\s*만(?:의)?\s*{_BY}',_PERCENT),
    'a_scope':_match(rf'{A}(?:의)?\s*(?:전체\s*대상|대상\s*(?:배출량|배출)?\s*비중)(?:\s*비중)?',_PERCENT),
    'b_scope':_match(rf'{B}(?:의)?\s*(?:전체\s*대상|대상\s*(?:배출량|배출)?\s*비중)(?:\s*비중)?',_PERCENT),
    'a_eff':_match(rf'{A}(?:의)?\s*{_EFF}',_PERCENT),
    'b_eff':_match(rf'{B}(?:의)?\s*{_EFF}',_PERCENT),
    'a_window':_match(rf'{A}\s*(?:단독\s*)?(?:가동\s*(?:기간|시간대)?\s*(?:의\s*)?)?(?P<window>기준\s*배출\s*(?:량\s*)?비중|가동\s*시간\s*비중)',_PERCENT),
    'b_window':_match(rf'{B}\s*(?:단독\s*)?(?:가동\s*(?:기간|시간대)?\s*(?:의\s*)?)?(?P<window>기준\s*배출\s*(?:량\s*)?비중|가동\s*시간\s*비중)',_PERCENT),
}


def extract(text,*,opening=False):
    items={}
    spans=[]

    def put(key,value,raw):
        if key in items and value!=items[key]['value']:
            raise ValueError(label(key)+'에 적용할 조건을 하나로 알려주세요.')
        items[key]=dict(key=key,label=label(key),value=value,quote=raw[0].strip())
        spans.append(raw.span())

    if opening and (raw:=_SHARED.search(text)):
        put('shared_review',True,raw)
    for key,pattern in (('review_evidence',_EVIDENCE),('compare_orders',_COMPARE),('reuse_default_rates',_DEFAULT_RATES)):
        if raw:=pattern.search(text):
            put(key,True,raw)
    for raw in _SPECIES.finditer(text):
        put('species',raw.lastgroup.replace('_','.'),raw)
    if re.search(r'(?<![A-Za-z0-9])(?:CO[2₂]|오존|O[3₃]|이산화탄소)(?![A-Za-z0-9])',text,re.I):
        raise ValueError('이번 비교에서 직접 배출로 따질 물질을 하나 알려주세요. PM10이나 NOx처럼 원래 배출량이 확인되는 물질을 사용할 수 있습니다.')
    if raw:=_THROUGHPUT.search(text):
        state=raw['state']
        phrase=text[raw.start():raw.end()+12]
        put('same_throughput',not state.startswith(('다','같지','변경')) and not _CANCEL_EQUAL.search(phrase),raw)
    if raw:=_UNIFORM.search(text):
        put('uniform_emissions','않' not in raw[0],raw)
    for mode,pattern in (('single',_EXCLUSIVE),('alternating',_ALTERNATE),('unresolved',_AMBIGUOUS),('joint',_JOINT)):
        if raw:=pattern.search(text):
            if re.match(r'\s*(?:하지\s*않|하지\s*말|하지\s*못|말고|대신)',text[raw.end():]):
                raise ValueError('실제로 적용할 운영 방식을 알려주세요. 병행, 기간 내 한 조치, 교대 중에서 고를 수 있습니다.')
            put('operation',mode,raw)
            break
    for mode,pattern in (('ab',A+r'(?:를|을|가)?\s*먼저'),('ba',B+r'(?:를|을|가)?\s*먼저')):
        if raw:=re.search(pattern,text):
            put('order',mode,raw)
    annual=re.search(r'연간\s*(?:배출량\s*)?합계|연\s*단위\s*(?:로|기준)|1년\s*누계',text)
    if annual:
        put('scope','annual',annual)
    used_fields=[]
    for key,pattern in _FIELDS.items():
        for raw in pattern.finditer(text):
            if any(raw.start()<end and raw.end()>start for start,end in used_fields):
                continue
            if _CUTOFF.match(text,raw.end()) or re.match(NEG,text[raw.end():]):
                raise ValueError(label(key)+'에는 대입할 값을 하나 알려주세요.')
            if key in ('baseline','upper'):
                if re.match(r'\s*/',text[raw.end():]):
                    raise ValueError('같은 기간의 총 배출량 또는 연간 합계를 kg으로 알려주세요.')
                if duration:=raw['mass_days']:
                    put('scope','period',raw)
                    put('days',number_value(duration),raw)
                if raw['rate'] or raw['annual']:
                    put('scope','annual',raw)
            elif key=='days':
                put('scope','period',raw)
            else:
                window=raw.groupdict().get('window')
                if window:
                    window_time='시간' in window
                    if 'window_basis_time' in items and items['window_basis_time']['value']!=window_time:
                        raise ValueError('양쪽 교대 운전의 비중을 모두 기준 배출량 기준으로 맞춰 주세요.')
                    put('window_basis_time',window_time,raw)
            value=number_value(raw['value'])
            if raw.groupdict().get('unit','').lower() in ('톤','t'):
                value*=1000
            put(key,value,raw)
            used_fields.append(raw.span())
    for key,pattern in (('upper_source',r'(?:배출량\s*)?상한\s*(?:근거|출처)'),('baseline_source',r'기준\s*배출량\s*(?:근거|출처)'),
                        ('efficiency_source',r'(?:감축률|저감률)\s*(?:근거|출처)')):
        if raw:=re.search(pattern+r'\s*[:=]\s*([^,;.!?\n]{1,90})',text):
            put(key,raw[1].strip(),raw)
    for raw in _BOUND.finditer(text):
        if not any(start<=raw.start() and raw.end()<=end for start,end in spans):
            raise ValueError('어떤 값인지와 단위를 함께 알려주세요. 배출량은 kg 또는 톤, 대상 비중과 감축률은 %로 입력할 수 있습니다.')
    if 'reuse_default_rates' in items and items.keys()&{'a_after_b','b_after_a'}:
        raise ValueError('단독률을 그대로 쓸지, 바뀐 후속 감축률을 쓸지 확인해 주세요.')
    return items
