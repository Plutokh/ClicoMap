"""Resolve city-wide industrial screening and its follow-up assumptions."""

from copy import deepcopy
import re

from clicomap.reporting.industrial_city import CHOICES, KIND, build, inventory, missing

from .conversation_state import archive_result, result_revision
from .extraction_grounding import ALIASES, NEG, positive_species
from .provider import ProviderError
from .region_intake import city_districts, resolve
from .source_selection import select


CITY_SCOPE = re.compile(r'구별|각\s*구|도시\s*(?:합계|전체)|시\s*전체|구\s*단위')
INDUSTRY = re.compile(r'(?:사업장|산업|공장|제조업).{0,15}(?:방지|저감|집진|저녹스)|(?:배출\s*)?방지시설')
NEW = re.compile(r'새\s*질문|처음부터|다른\s*정책')
OUTSIDE = re.compile(r'내일.{0,24}(?:예보|농도)|차량\s*(?:운행|통행)?\s*규제|보일러\s*지원|육상전력')
SCOPES = {'all':r'산업\s*(?:3\s*개\s*)?부문\s*전체|배출원\s*3\s*개\s*모두',
          'manufacturing':r'제조업\s*연소','energy':r'에너지산업\s*연소|에너지\s*산업\s*연소',
          'process':r'생산\s*공정'}
YEAR = re.compile(r'(?:배출\s*기준\s*연도|기준\s*연도|CAPSS(?:\s*기준)?)\s*(?:만|는|를|은|:)?\s*(20\d{2})\s*년',re.I)
BARE_YEAR = re.compile(r'(20\d{2})\s*년(?:으로|입니다|이요)?[.!?]?$')
HORIZON = re.compile(r'(?<![\d.])(-?\d{1,3})\s*년\s*(?:동안|간)(?!\d)')
SUBANNUAL = re.compile(r'\d+\.\d+\s*년\s*(?:간|동안)|\d+\s*(?:개월|일)\s*(?:간|동안)')
RATE_LABELS = {
    'direct':(r'(?:부문\s*전체|전체\s*부문|선택\s*부문)\s*(?:의\s*)?(?:직접\s*)?순\s*감축률','부문 전체 순감축률'),
    'coverage':(r'(?:(?:현재|기존)\s*배출\s*중\s*)?(?:방지시설\s*)?대상\s*(?:배출\s*)?(?:비중|비율)','현재 배출 중 대상 비중'),
    'net':(r'(?:(?:대상(?:\s*배출)?(?:의|에서)?\s*)+(?:추가\s*)?순\s*감축률|추가\s*(?:순\s*)?감축률)','대상 배출에서 추가 순감축률'),
}
PCT = r'(-?(?:\d+(?:\.\d+)?|\.\d+))\s*(?:[%％]|퍼센트)'
BARE_PCT = re.compile(r'\s*'+PCT+r'\s*(?:입니다|이에요|이요|로|로요)?[.!?]?$')
PAIR = re.compile(r'(?:'+RATE_LABELS['coverage'][0]+r')\s*(?:과|와|및|,)\s*(?:'+RATE_LABELS['net'][0]+
                  r')\s*(?:을|를|은|는)?\s*각각\s*'+PCT+r'\s*(?:,|와|과|및|/)\s*'+PCT)
EDIT = re.compile(r'바꿔|변경|대신|제외|만\s*(?:볼|보여|사용)|검토|적용')


def _inputs(text,city,pending,active):
    rows = {}
    covered = []

    def put(key,value,quote,label):
        if key in rows and rows[key]['value']!=value:
            raise ValueError(label+'에 적용할 값을 하나로 알려주세요.')
        rows[key] = dict(key=key,value=value,quote=quote,label=label)

    if city:
        put('city',city,text,'구별 합계를 낼 도시')
    for key,pattern in SCOPES.items():
        if (match:=re.search(pattern,text)) and not re.match(NEG,text[match.end():]):
            put('scope',key,match[0],'CAPSS 배출원 부문')
    for match in YEAR.finditer(text):
        if not re.match(NEG,text[match.end():]):
            put('year',int(match[1]),match[0],'공통 배출 기준연도')
    if 'year' in pending and (match:=BARE_YEAR.fullmatch(text)):
        put('year',int(match[1]),match[0],'공통 배출 기준연도')
    for match in HORIZON.finditer(text):
        put('years',int(match[1]),match[0],'같은 조건이 유지되는 평가기간')
    if SUBANNUAL.search(text):
        raise ValueError('이 결과는 연간 공표값을 사용합니다. 같은 조건으로 적용할 평가기간은 온전한 연수로 알려주세요.')
    species = list(dict.fromkeys(positive_species(text)))
    if len(species)==1:
        put('pollutant',species[0],text,'검토 물질')
    if len(species)>1 and (re.search(PCT,text) or active):
        raise ValueError('감축 가정을 적용할 물질을 하나씩 선택해 주세요. 물질을 합산하거나 같은 효율을 자동 전용하지 않습니다.')
    if pair:=PAIR.search(text):
        if re.match(r'\s*(?:~|∼|에서|또는|말고|아니라)',text[pair.end():]):
            raise ValueError('대상 비중과 추가 순감축률을 각각 하나씩 알려주세요.')
        for key,value in zip(('coverage','net'),pair.groups()):
            put(key,float(value),pair[0],RATE_LABELS[key][1])
        covered.append(pair.span())
    for key,(pattern,label) in RATE_LABELS.items():
        for match in re.finditer(r'(?:'+pattern+r')\s*(?:은|는|이|가|를|:)?\s*'+PCT,text):
            tail = text[match.end():]
            correction = re.match(r'\s*(?:가|이|는|은)?\s*(?:말고|아니라|대신)\s*'+PCT,tail)
            if correction:
                put(key,float(correction[1]),match[0]+correction[0],label)
                covered.append((match.start(),match.end()+correction.end()))
            elif not re.match(NEG,tail):
                if re.match(r'\s*(?:~|∼|에서|또는|이상|이하)',tail):
                    raise ValueError(label+'은 적용할 값 하나를 알려주세요.')
                put(key,float(match[1]),match[0],label)
                covered.append(match.span())
    open_rate = [key for key in pending if key in RATE_LABELS]
    if len(open_rate)==1 and (match:=BARE_PCT.fullmatch(text)):
        key = open_rate[0]
        put(key,float(match[1]),match[0],RATE_LABELS[key][1])
        covered.append(match.span())
    if any(not any(start<=match.start() and match.end()<=end for start,end in covered) for match in re.finditer(PCT,text)):
        raise ValueError('장치 설계 효율이나 업체 비중은 현재 배출 감축률로 바로 적용할 수 없습니다. 현재 배출 기준 대상 비중과 추가 순감축률을 구분해 주세요.')
    return list(rows.values())


def try_respond(previous,text,resources,*,config=None):
    last = previous or {}
    if NEW.search(text) or OUTSIDE.search(text):
        return None
    active = last.get('route')==KIND
    opening = bool(CITY_SCOPE.search(text) and INDUSTRY.search(text))
    if not (active or opening):
        return None
    pending = (last.get('pending_recheck') or {}).get('keys',[]) if active else []
    prior = last['fields'] if active else {}
    regions = resources.get('regions',())
    city = city_districts(text,regions)
    if opening and not active and city is None and resolve(text,regions)[0]:
        return None
    scope = any(re.search(pattern,text) for pattern in SCOPES.values())
    single_species = any(re.fullmatch(r'(?:'+words+r')(?:으로|로|만|도|로\s*봐줘|으로\s*봐줘)?[.!?]?',text,re.I) for words in ALIASES.values())
    rate = any(re.search(pattern,text) for pattern,_ in RATE_LABELS.values())
    follow = (scope or rate or YEAR.search(text) or HORIZON.search(text) or SUBANNUAL.search(text) or
              'year' in pending and BARE_YEAR.fullmatch(text) or city and (EDIT.search(text) or 'city' in pending) or
              single_species or BARE_PCT.fullmatch(text) or re.search(r'제거\s*효율|장치\s*효율|설비\s*효율',text) or
              CITY_SCOPE.search(text) and re.search(r'합계|근거|자료',text))
    if not opening and not follow:
        return None
    from .conversation import new_state

    old = deepcopy(last or new_state())
    archive_result(old)
    question = ((old['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=deepcopy(prior),revision=old['revision']+1,history=old['history'],question=question,
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])

    def reply(note,prompt=None,keys=(),choices=()):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='동일한 구별 범위·물질과 현재 배출 기준을 확인합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(note,prompt)))))
        return state

    def hold(prompt):
        if active and last.get('result'):
            state.update(result=last['result'],result_revision=result_revision(last),question=last['question'])
        return reply('직전 조건을 유지했습니다.' if active else '',prompt,pending)

    try:
        parsed = _inputs(text,city,pending,active)
        if not parsed and (opening or CITY_SCOPE.search(text)):
            parsed = [dict(key='review',value=True,quote=text,label='시 전체와 각 구의 공표 배출 확인')]
        if not parsed:
            return hold('바꾸려는 배출물질, 부문 또는 대상 비중과 추가 순감축률을 함께 알려주세요.')
        patch = {row['key']:row['value'] for row in parsed if row['key']!='review'}
        if 'direct' in patch and patch.keys()&{'coverage','net'}:
            raise ValueError('부문 전체 순감축률 또는 대상 비중×대상 순감축률 중 한 가지를 적용해 주세요.')
        proposed = deepcopy(prior)
        city_changed = 'city' in patch and prior.get('city') not in (None,patch['city'])
        scope_changed = 'scope' in patch and prior.get('scope') not in (None,patch['scope'])
        species_changed = 'pollutant' in patch and patch['pollutant']!=prior.get('pollutant','NOx')
        year_changed = 'year' in patch and patch['year']!=prior.get('year',(last.get('result') or {}).get('adapter_request',{}).get('reference',{}).get('year'))
        if city_changed:
            proposed.pop('year',None)
        if city_changed or scope_changed or species_changed or year_changed:
            for key in RATE_LABELS:
                proposed.pop(key,None)
        if 'direct' in patch:
            proposed.pop('coverage',None)
            proposed.pop('net',None)
        elif patch.keys()&{'coverage','net'}:
            proposed.pop('direct',None)
        proposed.update(patch)
        reference = inventory(resources,proposed)
        chosen = select(text,parsed,'시 전체의 구별 집계, CAPSS 부문과 물질, 대상 배출 비중과 추가 순감축률을 원문의 조건으로만 확인하세요.',
                        config) if config and text not in CHOICES.values() else []
        result = build(proposed,reference,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 입력을 확인하지 못했습니다. 도시·부문 이름이나 바꿀 비율의 의미를 다시 적어주세요.')
    except ValueError as error:
        return hold(str(error))
    if chosen:
        confirmed = {row['key']:row['value'] for row in chosen}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=confirmed,applied_fields=confirmed,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='지역·부문·비율의 원문 확인') for row in chosen])
    state.update(fields=proposed,result=result)
    keys,prompt,choices = missing(proposed,reference,result['document']['work'])
    return reply(result['summary'],prompt,keys,choices)
