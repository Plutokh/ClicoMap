"""Distinguish scheduled sampling, observed hours, and extrapolation choices."""

from copy import deepcopy
import re

from clicomap.reporting.stack_coverage import KIND, LABELS, REPRESENTATIVE, SAME, SIDES, build, missing

from .conversation_state import archive_result, result_revision
from .extraction_grounding import ALIASES, NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


STACK = r'굴뚝|배출구|굴뚝배출'
COVERAGE = r'관측\s*(?:시간|비중|공백)|누락|결측|미관측|측정\s*(?:횟수|빈도|시간)|분기(?:당|마다|별)|대표성|표본'
ANNUAL = r'연간|연\s*(?:감축|배출)|(?<!\d)1\s*년|연간화'
ATTACH = r'\s*(?:은|는|이|가|을|를|:|=)?\s*(?:약\s*)?'
BEFORE = r'(?:교체|설치|시행|정책)\s*전(?!후)|(?<![가-힣])(?:전|기준|기존)\s*(?=연간|실제|가동|유효|미관측|관측|측정)'
AFTER = r'(?:교체|설치|시행|정책)\s*후|(?<![가-힣])(?:후|대안)\s*(?=연간|실제|가동|유효|미관측|관측|측정)'
SIDE = re.compile(rf'(?P<before>{BEFORE})|(?P<after>{AFTER})')
RULES = {
    'total': (r'연간\s*(?:실제\s*)?가동\s*(?:시간)?|실제\s*가동\s*시간',r'시간|h'),
    'observed': (r'(?:유효\s*)?(?:관측|측정)\s*시간|유효\s*(?:관측|측정)',r'시간|h'),
    'mass': (r'관측(?:\s*구간)?\s*배출량(?:\s*합계)?|관측\s*배출\s*합계',r'kg|㎏'),
    'rate': (r'(?:유효\s*)?관측\s*(?:평균\s*)?배출률',r'kg\s*/\s*(?:시간|h)'),
}
RANGE_LEAD = r'(?:미관측|결측)\s*(?:구간\s*)?배출률(?:\s*범위)?'
RATE_UNIT = RULES['rate'][1]
RANGE = re.compile(rf'{RANGE_LEAD}{ATTACH}(?P<low>{NUM})\s*(?:{RATE_UNIT})?\s*(?:[~～∼–-]|에서|부터)\s*(?P<high>{NUM})\s*{RATE_UNIT}(?![A-Za-z])',re.I)
QUARTERS = re.compile(rf'분기\s*(?:당|마다|에\s*한해)?\s*(?P<n>{NUM}|한|두|세|네)\s*(?:회|번)')
POINT_TAIL = r'\s*(?:[~～∼–]|에서|부터|이상|이하|초과|미만)'
MEASURED_ONLY = r'관측(?:한|된)?\s*(?:자료|값|시간|구간)?만|실측(?:값|자료)?만'
NO_EXTRAPOLATION = r'외삽\s*(?:제외|빼고|빼줘)'
SAME_TEXT = r'같은\s*(?:굴뚝|배출구).{0,60}각(?:각)?\s*1\s*년(?:의\s*(?:자료|기록))?\s*(?:입니다|이에요|맞아요)'
EXTRAPOLATE = r'관측\s*평균.{0,30}(?:나머지|미관측).{0,25}(?:적용|외삽|써)'
NUMERIC = re.compile(rf'(?<![\dA-Za-z]){NUM}\s*(?:시간|h(?![A-Za-z])|kg|㎏|mg\s*/)',re.I)
GENERAL_DUST = r'(?<!미세)(?<!미세 )(?:굴뚝\s*)?(?:총\s*)?먼지(?!\s*(?:PM\s*[- ]?\d|\())'
POLLUTANT_REPLY = re.compile(rf'^(?:배출\s*물질(?:은|을|이|:)?\s*)?(?:{"|".join((*ALIASES.values(),GENERAL_DUST))})'
                             r'\s*(?:입니다|이에요|예요|이요|(?:으로|로)\s*[^?\n]{0,24}|만)?[.!?]?$' ,re.I)
OTHER_TOPIC = r'보일러|도로\s*청소|육상전력|가스\s*배출계수|내일\s*(?:의\s*)?.{0,20}농도|농도\s*(?:예측|전망|예보)|건강\s*편익'


def parse_period_fields(text,pending,markers,labels,put,*,extra_rules=None,field_labels=LABELS):
    markers = list(markers)
    first = markers[0].start() if markers else len(text)
    sections = [(None,0,first)]
    sections += [(match.lastgroup,match.end(),markers[index+1].start() if index+1<len(markers) else len(text))
                 for index,match in enumerate(markers)]
    for side,start,end in sections:
        piece = text[start:end]

        def add(key,value,match):
            prefix = side
            if not prefix:
                matching = [field.split('_')[0] for field in pending if field.endswith('_'+key) or
                            key=='rate' and field.endswith('_mass')]
                prefix = matching[0] if len(matching)==1 else None
            if not prefix:
                raise ValueError(f'{field_labels[key][0]}에 {" 또는 ".join(labels.values())}를 붙여주세요.')
            put(f'{prefix}_{key}',value,(start+match.start(),start+match.end()),labels[prefix]+' '+field_labels[key][0])

        for key,(lead,unit) in (RULES| (extra_rules or {})).items():
            for match in re.finditer(rf'(?:{lead}){ATTACH}(?P<n>{NUM})\s*(?P<unit>{unit})(?![A-Za-z]|\s*/)',piece,re.I):
                if re.match(rf'{NEG}|{POINT_TAIL}',piece[match.end():]):
                    raise ValueError(f'{field_labels[key][0]}에 적용할 숫자 하나를 알려주세요.')
                value = number_value(match['n'])
                if key=='annual' and re.match(r'톤|t',match['unit'],re.I):
                    value *= 1000
                add(key,value,match)
        for match in RANGE.finditer(piece):
            if not re.match(NEG,piece[match.end():]):
                add('bounds',[number_value(match['low']),number_value(match['high'])],match)


def _inputs(text,pending,place,quote):
    rows,used = {},[]

    def put(key,value,span,label):
        if key in rows and rows[key]['value']!=value:
            raise ValueError(f'{label}의 적용값은 하나만 알려주세요.')
        rows[key] = dict(key=key,value=value,quote=text[span[0]:span[1]],label=label)
        used.append(span)

    if place:
        start = text.find(quote)
        put('place',place,(start,start+len(quote)),'검토 지역')
    for name,pattern in ALIASES.items():
        if (match:=re.search(pattern,text,re.I)) and not re.match(NEG,text[match.end():]):
            put('pollutant',name,match.span(),'배출물질')
    if 'pollutant' not in rows and (match:=re.search(GENERAL_DUST,text)) and not re.match(NEG,text[match.end():]):
        put('pollutant','입경 미지정 먼지',match.span(),'배출물질')
    if (match:=QUARTERS.search(text)) and not re.match(NEG,text[match.end():]):
        names = {'한':1,'두':2,'세':3,'네':4}
        count = names[match['n']] if match['n'] in names else number_value(match['n'])
        if not 0<=count<=1000 or count!=int(count):
            raise ValueError('분기당 예정 측정 횟수는 정수로 알려주세요.')
        put('quarter_count',count,match.span(),'분기당 예정 측정 횟수')
    if (match:=re.search(SAME_TEXT,text)) and not re.match(NEG,text[match.end():]):
        if re.search(r'다른|아닌|아니고|다릅니다|좌우|[?？]',match[0]):
            raise ValueError('같은 굴뚝의 전후 각 1년 자료인지 확인해 주세요.')
        put('matched',True,match.span(),'비교 범위 확인')
    if (match:=re.search(MEASURED_ONLY,text)):
        put('observed_only',True,match.span(),'실제 관측 구간만 비교')
        put('representative',False,match.span(),'관측 평균 외삽 제외')
    elif (match:=re.search(NO_EXTRAPOLATION,text)):
        put('representative',False,match.span(),'관측 평균 외삽 제외')
    elif (match:=re.search(EXTRAPOLATE,text)) and not re.match(NEG,text[match.end():]):
        put('representative',True,match.span(),'관측 평균 외삽 가정')

    parse_period_fields(text,pending,SIDE.finditer(text),SIDES,put)
    if any(not any(start<=match.start() and match.end()<=end for start,end in used) for match in NUMERIC.finditer(text)):
        raise ValueError('숫자에 교체 전후와 항목 이름을 붙여주세요. 농도만 있다면 같은 시각의 유량과 곱해 관측 배출량을 구해야 합니다.')
    if not rows and (match:=re.search(COVERAGE,text)):
        put('review',True,match.span(),'굴뚝 자료의 대표성 검토')
    return list(rows.values())


def try_respond(previous,text,regions,*,config=None):
    last = previous or {}
    active = last.get('route')==KIND and not re.search(r'새\s*질문|처음부터|다른\s*(?:정책|굴뚝|공장)',text)
    opening = re.search(STACK,text) and re.search(COVERAGE,text) and re.search(ANNUAL,text)
    if not (opening or active):
        return None
    code,issue = resolve(text,regions)
    city = city_label(text,regions) if not code else None
    place = (dict(code=code,name=next(row['name'] for row in regions if row['code']==code)) if code else
             dict(name=city[0],whole=True) if city else None)
    place_reply = code and is_region_reply(text,code,regions) or city and re.fullmatch(rf'{re.escape(city[1])}(?:입니다|으로\s*바꿔줘)?[.!]?',text)
    relates = re.search(STACK,text)
    follow = (place_reply or POLLUTANT_REPLY.fullmatch(text) or (relates and re.search(r'물질|PM\s*[- ]?\d',text,re.I)) or
              any(re.search(pattern,text,re.I) for pattern in (COVERAGE,SAME_TEXT,EXTRAPOLATE,MEASURED_ONLY,
                  NO_EXTRAPOLATION,r'가동\s*시간|관측.*배출')))
    if not (opening or follow) or (not relates and re.search(OTHER_TOPIC,text)):
        return None
    from .conversation import new_state

    saved = deepcopy(last or new_state())
    archive_result(saved)
    fields = deepcopy(saved['fields']) if active else {}
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],question=question,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(note,prompt=None,keys=(),choices=()):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='관측 구간과 미관측 구간의 근거를 구분합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(note,prompt)))))
        return state

    pending = (last.get('pending_recheck') or {}).get('keys',[]) if active else []

    def hold(prompt,choices=()):
        if active and last.get('result'):
            state.update(result=last['result'],result_revision=result_revision(last))
        return reply('기존 입력은 유지했습니다.' if active else '',prompt,pending,choices)

    if issue and not city:
        return hold(str(issue))
    try:
        parsed = _inputs(text,pending,place,city[1] if city else text)
        if not parsed:
            _,prompt,choices = missing(fields)
            return hold(prompt or '바꿀 기간이나 관측·미관측 입력을 알려주세요.',choices)
        changes = {row['key']:row['value'] for row in parsed}
        kept = fields.copy()
        if place and kept.get('place') not in (None,place):
            kept = {key:kept[key] for key in ('pollutant','quarter_count') if key in kept}
        if 'pollutant' in changes and kept.get('pollutant') not in (None,changes['pollutant']):
            kept = {key:value for key,value in kept.items() if key in ('place','quarter_count','before_total','after_total')}
        if changes.get('observed_only'):
            for side in SIDES:
                kept.pop(side+'_bounds',None)
            if any(key.endswith('_bounds') for key in changes):
                raise ValueError('실제 관측만 볼지 미관측 구간의 범위를 적용할지 골라주세요.')
        elif changes.get('representative') or any(key.endswith('_bounds') for key in changes):
            kept.pop('observed_only',None)
        for side in SIDES:
            key_mass,key_rate = f'{side}_mass',f'{side}_rate'
            if key_mass in changes and key_rate not in changes:
                kept.pop(key_rate,None)
            elif key_rate in changes and key_mass not in changes:
                kept.pop(key_mass,None)
            if f'{side}_observed' in changes and changes[f'{side}_observed']!=kept.get(f'{side}_observed'):
                if key_mass not in changes:
                    kept.pop(key_mass,None)
                if key_rate not in changes:
                    kept.pop(key_rate,None)
        approved = select(text,parsed,'같은 굴뚝의 관측 시간·관측 질량과 미관측 배출률 경계에서 이번 문장에 있는 정보를 확인하세요.',
                          config) if config and text not in (SAME,REPRESENTATIVE) else []
        result = build({**kept,**changes},question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 입력을 확인하지 못했습니다. 전후와 단위를 붙여 변경할 값을 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=result['adapter_request']['fields'],result=result)
    if approved:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=changes,applied_fields=changes,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문 항목·단위 확인')
                       for row in approved])
    keys,prompt,choices = missing(state['fields'],result['document']['work'])
    return reply(result['summary'],prompt,keys,choices)
