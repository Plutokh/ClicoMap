"""Read a shared comparison scope and source-grounded evidence for two facilities."""

from copy import deepcopy
import re

from clicomap.reporting.facility_ranking import CHOICES, FACILITIES, KIND, LABELS, SAME, SAME_INTENSITY, build, missing

from .conversation_state import archive_result, result_revision
from .extraction_grounding import ALIASES, NEG
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select
from .stack_coverage_question import COVERAGE, GENERAL_DUST, NUMERIC, OTHER_TOPIC, POLLUTANT_REPLY, parse_period_fields


FACILITY = r'공장|사업장|배출시설|배출구'
MISSING_RECORDS = COVERAGE+r'|빈\s*(?:날|시간|자료|칸)|비어\s*(?:있|있는)|자료.{0,10}(?:부족|불완전)|빠진\s*(?:날|시간)'
ORDER = r'순위|순서|정렬|더\s*(?:많|높)|어느\s*(?:곳|쪽).{0,12}먼저'
SCORING = {'mass':r'연간\s*총\s*배출량|총\s*배출량\s*(?:순위|기준|으로|으로\s*비교)|배출량\s*(?:이\s*)?(?:많은|높은)\s*순',
           'intensity':r'생산량\s*당\s*배출량|제품\s*\d*\s*톤당\s*배출량|배출\s*원단위'}
POLICY_PRIORITY = r'(?:감축|저감)\s*(?:잠재량|효과|우선순위)|건강\s*피해\s*순위|정책\s*우선순위'
SIDE = re.compile(r'(?<![A-Za-z0-9])(?:(?P<a>(?:(?:공장|사업장)\s*A(?![A-Za-z])|A\s*(?:공장|사업장)|A(?=\s|[:：은는의가])))'
                  r'|(?P<b>(?:(?:공장|사업장)\s*B(?![A-Za-z])|B\s*(?:공장|사업장)|B(?=\s|[:：은는의가]))))(?:은|는|이|가|의|[:：])?',re.I)
YEAR = re.compile(r'(?<!\d)(?P<year>19\d{2}|20\d{2}|21\d{2})\s*년(?!\s*(?:간|동안))')
EXTRA = {
    'upper': (r'(?:미관측|결측)\s*(?:구간\s*)?배출률\s*상한',r'kg\s*/\s*(?:h|시간)'),
    'annual': (r'(?:공표|공개|공식)\s*연간\s*(?:총\s*)?배출량|연간\s*공표\s*(?:총\s*)?배출량',r'(?:kg|㎏|톤|t)(?:\s*/\s*년)?'),
    'production': (r'연간\s*(?:실제\s*)?생산량',r'(?:톤|t)(?:\s*/\s*년)?'),
}
TONNE = re.compile(r'(?<![\dA-Za-z])\d[\d,.]*\s*(?:톤|t\b)',re.I)
CONFIRMATIONS = (SAME,SAME_INTENSITY)
AFFIRM = re.compile(r'(?:네|예|맞아요|같아요|네[, ]+맞아요|네[, ]+같아요)[.!]?$')
UNKNOWN_LIMIT = re.compile(r'(?:미관측|결측)\s*(?:구간\s*)?배출률(?:\s*(?:범위|상한))?\s*(?:은|는|을|를|이|가)?\s*'
                           r'(?:모르겠|모릅|알\s*수\s*없|확인\s*못|빼고|빼줘|제외)')


def _inputs(text,pending,place,quote):
    rows,spans = {},[]

    def put(key,value,span,label):
        if key in rows and rows[key]['value']!=value:
            raise ValueError(f'{label}의 기준을 하나로 알려주세요.')
        rows[key] = dict(key=key,value=value,quote=text[span[0]:span[1]],label=label)
        spans.append(span)

    if place:
        start = text.find(quote)
        put('place',place,(start,start+len(quote)),'검토 지역')
    sites = list(SIDE.finditer(text))
    parse_period_fields(text,pending,sites,FACILITIES,put,extra_rules=EXTRA,field_labels=LABELS)
    for index,site in enumerate(sites):
        end = sites[index+1].start() if index+1<len(sites) else len(text)
        if match:=UNKNOWN_LIMIT.search(text,site.end(),end):
            put(site.lastgroup+'_clear_limit',True,match.span(),FACILITIES[site.lastgroup]+' 미관측 가정 해제')
    for key,pattern in SCORING.items():
        for match in re.finditer(pattern,text):
            if not re.match(NEG,text[match.end():]) and not any(lo<=match.start() and match.end()<=hi for lo,hi in spans):
                put('basis',key,match.span(),'순위 기준')
    for name,pattern in ALIASES.items():
        if (match:=re.search(pattern,text,re.I)) and not re.match(NEG,text[match.end():]):
            put('pollutant',name,match.span(),'배출물질')
    if 'pollutant' not in rows and (match:=re.search(GENERAL_DUST,text)) and not re.match(NEG,text[match.end():]):
        put('pollutant','입경 미지정 먼지',match.span(),'배출물질')
    for match in YEAR.finditer(text):
        if not re.match(NEG,text[match.end():]):
            put('year',int(match['year']),match.span(),'공통 기준연도')
    for option in CONFIRMATIONS:
        if (start:=text.find(option))>=0 and not re.match(NEG,text[start+len(option):]):
            put('matched',option,(start,start+len(option)),'비교 범위 확인')
    for patterns in (NUMERIC,TONNE):
        if any(not any(lo<=match.start() and match.end()<=hi for lo,hi in spans) for match in patterns.finditer(text)):
            raise ValueError('각 값에 A 공장 또는 B 공장과 항목 이름, 단위를 붙여주세요. 관측 합계와 공표 연간값을 구분합니다.')
    if not rows and (match:=re.search(ORDER,text)):
        put('review',True,match.span(),'공장 순위 비교')
    return list(rows.values())


def _merge(fields,changes):
    retained = fields.copy()
    if any(key in changes and fields.get(key) not in (None,changes[key]) for key in ('place','pollutant','year')):
        retained = {key:value for key,value in retained.items() if key in ('place','pollutant','year','basis')}
    if 'basis' in changes and retained.get('basis') not in (None,changes['basis']):
        retained.pop('matched',None)
    for side in FACILITIES:
        if changes.get(side+'_clear_limit'):
            for item in ('bounds','upper'):
                if side+'_'+item in changes:
                    raise ValueError(f'{FACILITIES[side]} 미관측 범위를 적용할지 해제할지 골라주세요.')
                retained.pop(side+'_'+item,None)
        for left,right in (('bounds','upper'),('mass','rate')):
            left,right = side+'_'+left,side+'_'+right
            if left in changes and right not in changes:
                retained.pop(right,None)
            elif right in changes and left not in changes:
                retained.pop(left,None)
        key = side+'_observed'
        if key in changes and changes[key]!=retained.get(key):
            for item in ('mass','rate'):
                if side+'_'+item not in changes:
                    retained.pop(side+'_'+item,None)
    return retained|{key:value for key,value in changes.items() if not key.endswith('_clear_limit')}


def try_respond(previous,text,regions,*,config=None):
    last = previous or {}
    active = last.get('route')==KIND and not re.search(r'새\s*질문|처음부터|다른\s*정책',text)
    explicitly_rank = re.search(FACILITY,text) and re.search(ORDER,text)
    opening = explicitly_rank and re.search(MISSING_RECORDS,text)
    if not (opening or active):
        return None
    pending = (last.get('pending_recheck') or {}).get('keys',[]) if active else []
    choices = (last.get('clarification') or {}).get('choices',[])
    affirmation = pending==['matched'] and len(choices)==1 and choices[0] in CONFIRMATIONS and AFFIRM.fullmatch(text)
    code,issue = resolve(text,regions)
    city = city_label(text,regions) if not code else None
    place = (dict(code=code,name=next(row['name'] for row in regions if row['code']==code)) if code else
             dict(name=city[0],whole=True) if city else None)
    place_reply = code and is_region_reply(text,code,regions) or city and re.fullmatch(rf'{re.escape(city[1])}(?:입니다|으로\s*바꿔줘)?[.!]?',text)
    year_reply = YEAR.search(text) and ('year' in pending or re.search(r'기준\s*연도|비교\s*연도',text) or YEAR.fullmatch(text.rstrip('.')))
    follow = (place_reply or SIDE.search(text) or POLLUTANT_REPLY.fullmatch(text) or year_reply or affirmation or
              any(re.search(pattern,text) for pattern in (*SCORING.values(),*CONFIRMATIONS,POLICY_PRIORITY)))
    if not (opening or follow) or (not explicitly_rank and re.search(OTHER_TOPIC,text)):
        return None
    from .conversation import new_state

    saved = deepcopy(last or new_state())
    archive_result(saved)
    fields = deepcopy(saved['fields']) if active else {}
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],question=question,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(note,prompt,keys=(),choices=()):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='집계 기준과 미관측 배출의 영향을 확인합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(note,prompt)))))
        return state

    def hold(prompt,choices=()):
        if active and last.get('result'):
            state.update(result=last['result'],result_revision=result_revision(last))
        return reply('기존 계산은 유지했습니다.' if active else '',prompt,pending,choices)

    if issue and not city:
        return hold(str(issue))
    try:
        parsed = ([dict(key='matched',value=choices[0],quote=text,label='직전에 제시한 비교 범위 확인')] if affirmation else
                  _inputs(text,pending,place,city[1] if city else text))
        changes = {row['key']:row['value'] for row in parsed}
        if re.search(POLICY_PRIORITY,text) and not ('basis' in changes):
            return hold('정책 우선순위에는 공장별 기준 배출량, 정책별 감축 가능량과 비용이 필요합니다. 먼저 배출량 비교 기준을 선택해 주세요.',CHOICES.values())
        proposed = _merge(fields,changes)
        expected = SAME_INTENSITY if proposed.get('basis')=='intensity' else SAME
        if 'matched' in changes and (not proposed.get('basis') or changes['matched']!=expected):
            return hold('현재 비교 기준에 맞는 집계 범위 확인을 선택해 주세요.',(expected,) if proposed.get('basis') else CHOICES.values())
        chosen = select(text,parsed,'사업장 A와 B를 구분해 순위 기준, 공통연도, 관측과 가정의 수치를 원문으로 확인하세요.',
                        config) if config and parsed and text not in (*CONFIRMATIONS,*CHOICES.values()) else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 입력을 확인하지 못했습니다. 공장 이름과 단위를 붙여 변경할 값을 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if chosen:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=changes,applied_fields=changes,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문 공장·단위 확인') for row in chosen])
    keys,prompt,choices = missing(proposed,result['document']['work'])
    return reply(result['summary'],prompt,keys,choices)
