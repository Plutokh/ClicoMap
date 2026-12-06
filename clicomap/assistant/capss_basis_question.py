"""Resolve a reference-year question without forcing a new policy calculation."""

from copy import deepcopy
from datetime import date
import re

from clicomap.data_access.capss_reference import select_reference
from clicomap.reporting.capss_basis import KIND, SCOPES, build, missing, source_snapshot

from .conversation_state import archive_result, result_revision
from .extraction_grounding import ALIASES, NEG
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


BASE = r'(?:배출\s*(?:자료|재고|산정)?\s*기준\s*연도|(?:CAPSS|캡스)\s*(?:자료\s*)?(?:기준\s*)?연도|자료\s*(?:의\s*)?(?:기준\s*)?연도|배출량\s*(?:의\s*)?산정\s*연도)'
SHORT_BASE = r'기준\s*연도(?:만)?'
APPLY = r'(?:(?:정책\s*)?(?:적용|시행|평가)\s*연도|정책\s*시행\s*시점)'
SOURCE = re.compile(r'CAPSS|캡스|배출\s*(?:자료|재고|량|원장|기준)',re.I)
PUBLICATION = re.compile(r'공표\s*(?:연도|일|시점)|(?:언제|몇\s*년에).{0,10}(?:공개|공표)')
QUESTION = re.compile(r'차이|다른|달라|왜|이유|뜻|무슨|무엇|뭐|어떤|어느|몇\s*년|언제|보여|알려|구분|확인|원문|출처|[?？]')
TARGETS = {'industrial':r'사업장|산업|제조업|공장|굴뚝',
           'road':r'도로\s*이동(?:오염원)?|차량|자동차|버스|운행\s*제한|도로\s*교통'}
YEAR = r'(?<!\d)(20\d{2}|19\d{2})\s*년'
APP_YEAR = re.compile(YEAR+r'\s*(?:부터\s*)?(?:정책\s*)?(?:시행|적용)(?=할|하는|합니다|이에요|이요|이라고|이라면|을|에|으로|[.,\s!?]|$)')
ISO = re.compile(r'(?<!\d)(?:19|20)\d{2}-\d{2}-\d{2}(?!\d)')
NOUN_FORM = r'\s*(?:을|를|은|는|이|가|:|=)?\s*'
SHORT_YEAR = re.compile(YEAR+r'(?:으로|이요|입니다|으로\s*볼게요)?[.!?]?$')
NEW_ANALYSIS = re.compile(r'새\s*(?:질문|계산|분석)|(?:정책|감축량|운영비).{0,15}(?:다시\s*계산|견적|최적화)')
OTHER_TOPIC = re.compile(r'건강편익|가치평가|가격\s*기준연도|청소차\s*계약|실내|(?:내일|모레).{0,20}(?:농도|예보)')


def _inputs(text, region, pending, active):
    rows = {}

    def put(key, value, label, quote):
        if key in rows and rows[key]['value']!=value:
            raise ValueError(f'{label}에 사용할 값을 하나로 알려주세요.')
        rows[key] = dict(key=key,value=value,label=label,quote=quote)

    if region:
        put('region',region,'검토 지역',text)
    scopes = [key for key,words in TARGETS.items()
              if (match:=re.search(words,text)) and not re.match(NEG,text[match.end():])]
    if scopes:
        put('scopes',scopes,'공표 배출원 범위',text)
    base_noun = f'(?:{BASE}|{SHORT_BASE})' if active else BASE
    for key,noun,label in (('base_year',base_noun,'배출 기준연도'),('application_year',APPLY,'정책 시행연도')):
        for match in re.finditer(noun+NOUN_FORM+YEAR,text,re.I):
            if not re.match(NEG,text[match.end():]):
                put(key,int(match[1]),label,match[0])
    for match in APP_YEAR.finditer(text):
        put('application_year',int(match[1]),'정책 시행연도',match[0])
    if ISO.search(text) and (re.search(r'시행|적용',text) or 'application_start' in pending or 'application_year' in pending):
        dates = list(ISO.finditer(text))
        if len(dates)!=1:
            raise ValueError('공표일과 대조할 시행 시작일을 하나로 알려주세요.')
        try:
            intended = date.fromisoformat(dates[0][0])
        except ValueError as error:
            raise ValueError('달력에 있는 시행일을 다시 알려주세요.') from error
        put('application_year',intended.year,'정책 시행연도',dates[0][0])
        put('application_start',intended.isoformat(),'정책 시행 시작일',dates[0][0])
    if not any(key in rows for key in ('base_year','application_year')) and (bare:=SHORT_YEAR.fullmatch(text)):
        if len(pending)==1 and pending[0] in ('base_year','application_year'):
            key = pending[0]
            put(key,int(bare[1]),'배출 기준연도' if key=='base_year' else '정책 시행연도',bare[0])
    pollutants = [(name,match) for name,pattern in ALIASES.items()
                  if (match:=re.search(pattern,text,re.I)) and not re.match(NEG,text[match.end():])]
    if len(pollutants)==1:
        name,match = pollutants[0]
        put('pollutant',name,'상세 확인 물질',match[0])
    if not rows and (cue:=QUESTION.search(text) or PUBLICATION.search(text)):
        put('review',True,'배출 기준과 시행 및 공표 시점 확인',cue[0])
    return list(rows.values())


def try_respond(previous, text, resources, *, config=None):
    last = previous or {}
    if NEW_ANALYSIS.search(text) or OTHER_TOPIC.search(text):
        return None
    active = last.get('route')==KIND
    has_base = re.search(BASE,text,re.I)
    has_dates = re.search(APPLY,text) or PUBLICATION.search(text)
    if not (active or has_base or PUBLICATION.search(text)):
        return None
    saved = source_snapshot(last.get('result'),result_revision(last)) if last.get('result') else None
    opening = (has_base and QUESTION.search(text) and (SOURCE.search(text) or has_dates or saved)
               or SOURCE.search(text) and PUBLICATION.search(text))
    if not (opening or active):
        return None
    regions = resources.get('regions',())
    region, issue = resolve(text,regions)
    pending = (last.get('pending_recheck') or {}).get('keys',[]) if active else []
    scope_reply = (text=='사업장·도로이동오염원' or
                   any(re.fullmatch('(?:'+words+r')(?:으로|로|만| 부문|으로 볼게요)?[.!]?',text) for words in TARGETS.values()))
    pollutant_reply = any(re.fullmatch('(?:'+words+r')(?:으로|로|만|도)?[.!?]?',text,re.I) for words in ALIASES.values())
    active_reply = (has_base or has_dates or re.search(SHORT_BASE+NOUN_FORM+YEAR,text) or SOURCE.search(text) and QUESTION.search(text) or
                    region and is_region_reply(text,region,regions) or 'region' in pending and issue or
                    SHORT_YEAR.fullmatch(text) and pending or scope_reply or pollutant_reply or APP_YEAR.search(text) or
                    ISO.search(text) and (re.search(r'시행|적용',text) or {'application_start','application_year'}&set(pending)))
    if not (opening or active_reply):
        return None
    from .conversation import new_state

    old = deepcopy(last or new_state())
    archive_result(old)
    old_snapshot = ((last.get('result') or {}).get('adapter_request') or {}) if active else {}
    fields = deepcopy(old['fields']) if active else deepcopy(saved['fields']) if saved else {}
    question = ((old['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=fields,question=question,revision=old['revision']+1,history=old['history'],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])

    def reply(note, keys=(), prompt=None):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=[],reason='같은 지역과 부문의 공표 자료를 확인합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(note,prompt)))))
        return state

    def hold(prompt, keys=pending):
        if (active or saved) and last.get('result'):
            state.update(result=last['result'],result_revision=result_revision(last))
        return reply('',keys,prompt)

    try:
        parsed = _inputs(text,region,pending,active)
        if not parsed:
            return hold('배출 기준연도인지 정책 시행연도인지 함께 알려주세요.')
        chosen = select(text,parsed,'질문의 배출 자료연도와 정책 시행연도, 지역, 부문의 원문을 구분하세요. 공표일은 여기에서 새로 추정하지 않습니다.',config) if config else []
        patch = {row['key']:row['value'] for row in parsed if row['key']!='review'}
        proposed = dict(fields)
        if 'region' in patch and proposed.get('region') not in (None,patch['region']) and 'base_year' not in patch:
            proposed.pop('base_year',None)
        if 'application_year' in patch and patch['application_year']!=fields.get('application_year'):
            proposed.pop('application_start',None)
        proposed.update(patch)
        if 'region' in patch:
            proposed['region_name'] = next(row['name'] for row in regions if row['code']==region)
        saved_meta = None
        anchors = ('region','scopes','base_year','application_year','application_start')
        if saved and all(proposed.get(key)==saved['fields'][key] for key in anchors):
            saved_meta = {key:saved[key] for key in ('revision','start')}
            reference = saved['reference']
        elif old_snapshot.get('saved') and all(proposed.get(key)==fields.get(key) for key in anchors):
            saved_meta = old_snapshot['saved']
            reference = old_snapshot['reference']
        else:
            sectors = [sector for scope in proposed.get('scopes',[]) for sector in SCOPES[scope][1]]
            reference = select_reference(resources,proposed.get('region'),sectors,proposed.get('base_year'))
        if issue:
            if not active and not saved:
                state['fields'] = {k:v for k,v in proposed.items() if k not in ('region','region_name')}
            return hold(str(issue),['region'])
        result = build(proposed,reference,question,saved_meta)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 입력을 확인하지 못했습니다. 지역이나 수정할 연도의 이름을 붙여 다시 적어주세요.')
    except ValueError as error:
        return hold(str(error))
    if chosen:
        values = {row['key']:row['value'] for row in chosen}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문 질문과 적용 범위 확인') for row in chosen])
    state.update(fields=proposed,result=result)
    return reply(result['summary'],*missing(proposed,reference,saved_meta))
