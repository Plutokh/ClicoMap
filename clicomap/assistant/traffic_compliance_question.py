"""Bind changes to the two compliance cases and their shared traffic conditions."""

from copy import deepcopy
from datetime import date
import re

from clicomap.reporting.traffic_compliance import KIND, PHYSICAL, SCHEMES, START_PROMPT, WEEKS, build, inventory_reference, missing

from .conversation_state import archive_result, result_revision, retain_turn
from .extraction_grounding import ALIASES, NEG, find_money, money_amounts
from .policy_dates import DATE_ATTACH, START_LABEL, date_roles
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select
from .traffic_intake import PARAMS, extract, short_period


PCT = r'(-?(?:\d+(?:\.\d+)?|\.\d+))\s*(?:[%％]|퍼센트)'
PAIR = re.compile(r'준수율(?:은|이|을|을\s*각각|의)?\s*(?:각각\s*)?'+PCT+
                  r'\s*(?:일\s*때|인\s*경우)?\s*(?:와|과|대비|vs\.?|,|그리고|/)\s*'+PCT,re.I)
REGULATION = re.compile(r'(?:차량|승용차|자동차|통행|운행).{0,15}(?:규제|제한)|(?:2|이)부제')
DAY = re.compile(r'(?<!\d)(20\d\d)(?:\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일|[-./](\d{1,2})[-./](\d{1,2}))(?!\d)')
YEAR = re.compile(r'(?:배출\s*(?:기준|자료)\s*연도|CAPSS\s*기준|기준\s*연도)\s*(?:를|는|은|:)?\s*(20\d\d)\s*년',re.I)
YEAR_REPLY = re.compile(r'(20\d\d)\s*년(?:으로|입니다|이요)?[.!]?$')
RESTRICTED = r'(?:규제\s*대상\s*중\s*)?제한\s*(?:하는\s*)?(?:차량\s*|배출\s*)?비중'
BUCKETS = {'budget':r'(?:공통\s*)?예산(?:\s*한도)?',
           'spend':r'(?:각\s*대안의\s*|공통\s*)?(?:집행액|지출(?:\s*가정)?|집행비)'}
OTHER_POLICY = re.compile(r'다른\s*정책|(?:사업장|공장).{0,15}(?:가동|방지시설)|도로.{0,6}청소|육상전력|친환경\s*보일러|실내\s*정화|내일.{0,20}(?:농도|예보)')
DATE_TERM = re.compile(r'(?:시행|시작|기간|동안|개월|주말|평일|매일|휴일|격주|시간대)')
PARTIAL_START = re.compile(rf'{START_LABEL}{DATE_ATTACH}(?:\d{{4}}\s*년\s*)?\d{{1,2}}\s*월(?:\s*\d{{1,2}}\s*일)?'
                           rf'|{START_LABEL}{DATE_ATTACH}20\d\d[-./]\d{{1,2}}(?![\d./-])'
                           r'|(?<!\d)\d{1,2}\s*월(?:\s*\d{1,2}\s*일)?\s*부터')
SOURCE_DATE_NOTE = '자료 날짜는 참고 정보로 구분했습니다. 차량 규제 일정은 시행 시작일과 기간으로 계산합니다.'


def _start_date(text):
    """Find the policy start and preserve any source date as context only."""
    incomplete = PARTIAL_START.search(DAY.sub(' ',text)) is not None
    roles = {}
    for match,before,after in date_roles(text,DAY):
        if before and after and before.lastgroup != after.lastgroup:
            raise ValueError(START_PROMPT)
        label = before or after
        roles[match] = label.lastgroup if label else None
    source_date = 'source' in roles.values()
    candidates = [match for match,role in roles.items() if role != 'source']
    if incomplete:
        if candidates:
            raise ValueError(START_PROMPT)
        return None, None, source_date, True
    if len(candidates)==2:
        first, second = candidates
        link = text[first.end():second.start()]
        correction = re.fullmatch(r'\s*(?:(?:은|는|이|가)\s*)?(?:말고|아니라|대신)\s*',link)
        moved = re.fullmatch(r'\s*에서\s*',link) and re.match(r'\s*(?:으로|로)',text[second.end():])
        if correction or moved:
            candidates = [second]
    if len(candidates)>1:
        raise ValueError(START_PROMPT)
    if not candidates:
        return None, None, source_date, False
    match = candidates[0]
    if re.match(NEG,text[match.end():]):
        raise ValueError(START_PROMPT)
    year,m1,d1,m2,d2 = match.groups()
    try:
        start = date(int(year),int(m1 or m2),int(d1 or d2)).isoformat()
    except ValueError as error:
        raise ValueError('달력에 없는 시작일입니다. 시행할 날짜를 다시 알려주세요.') from error
    return start, match, source_date, False


def _patch(text, region, pending):
    rows = {}

    def put(key,value,match,label):
        if key in rows and value!=rows[key]['value']:
            raise ValueError(f'{label}은 두 준수율 시나리오에 공통으로 적용할 값 하나를 알려주세요.')
        rows[key] = dict(key=key,value=value,quote=match[0] if hasattr(match,'group') else match,label=label)

    if region:
        put('region',region,text,'대상 지역')
    pair = PAIR.search(text)
    if pair:
        put('rates',sorted(float(value) for value in pair.groups()),pair,'낮은 준수율과 높은 준수율')
        if re.search(r'^\s*(?:,|와|과|및)\s*'+PCT,text[pair.end():]):
            raise ValueError('한 비교에서 준수율 두 개를 선택해 주세요.')
    elif '준수율' in text and re.search(PCT,text):
        raise ValueError('바꿀 준수율은 두 값을 함께 알려주세요. 예를 들어 준수율 30%와 80%입니다.')

    rule = re.search(r'(?:홀짝|짝홀)(?:제|로)?|(?<!\d)(?:2|이)\s*부제',text)
    custom = re.search(SCHEMES['custom']+'|'+RESTRICTED+r'\s*(?:은|는|이|가|:|를|을)?\s*'+PCT,text)
    if custom and (not rule or '직접 입력' in custom[0]):
        put('scheme','custom',custom,'규제 방식')
    if rule and not re.match(NEG,text[rule.end():]):
        put('scheme','plate',rule,'규제 방식')
    for key,label in (*PHYSICAL.items(),('restricted','제한 비중')):
        pattern = RESTRICTED if key=='restricted' else PARAMS[key][0]+r'|'+re.escape(label)
        for match in re.finditer(r'(?:'+pattern+r')\s*(?:은|는|이|가|:|를|을)?\s*'+PCT,text):
            if re.match(NEG,text[match.end():]):
                correction = re.match(r'\s*(?:은|는|이|가)?\s*(?:말고|아니라|대신)\s*'+PCT,text[match.end():])
                if correction:
                    put(key,float(correction[1]),match[0]+correction[0],label)
                continue
            if re.match(r'\s*(?:~|∼|또는|에서|부터)\s*'+PCT,text[match.end():]):
                raise ValueError(f'{label}은 범위 대신 두 경우에 공통인 비율을 알려주세요.')
            put(key,float(match[1]),match,label)

    start, match, source_date, incomplete_start = _start_date(text)
    if start:
        put('start',start,match,'시행 시작일')
    schedule = extract(text,context=True)
    if re.search(r'\d+\.\d+\s*(?:개월|달|일|주)(?=간|동안|로|부터|[.,\s]|$)',text):
        raise ValueError('시행 기간은 정수 일수 또는 달력 개월 수로 알려주세요.')
    if re.search(r'(?<!\d)\d+\s*(?:개월|달)\s*(?:에서|~|∼|또는)\s*\d+',text):
        raise ValueError('시행 기간을 범위가 아닌 값 하나로 알려주세요.')
    period_text = PARTIAL_START.sub(' ',DAY.sub(' ',text)) if incomplete_start else text
    days, issue = short_period(period_text)
    if issue:
        raise ValueError(str(issue))
    if days is not None and 'traffic_months' in schedule or schedule.get('traffic_recheck')=='ambiguous_period':
        raise ValueError('시행 기간은 일수 또는 달력 개월 수 하나로 알려주세요.')
    if days is not None:
        put('days',days,text,'달력 기간 일수')
    for key,label in (('traffic_week','시행 요일'),('traffic_months','달력 기간 개월 수')):
        if key in schedule:
            put(key,schedule[key],text,label)
    if schedule.get('traffic_recheck')=='unsupported_schedule':
        put('traffic_recheck','unsupported_schedule',text,'미지원 요일·시간대·휴일 조건')
    year_match = YEAR.search(text) or ('year' in pending and YEAR_REPLY.fullmatch(text))
    if year_match:
        put('year',int(year_match[1]),year_match,'CAPSS 기준연도')
    for key,pattern in BUCKETS.items():
        value = find_money(text,pattern)
        if value is not None:
            put(key,round(value*1_000_000),text,'공통 예산' if key=='budget' else '공통 지출 가정')
    if len(money_amounts(text))>len([key for key in BUCKETS if key in rows]):
        if not re.search(r'원\s*에서.{0,18}원\s*(?:으로|로)',text) or not {'budget','spend'} & rows.keys():
            raise ValueError('금액이 공통 예산 한도인지 각 대안의 공통 지출 가정인지 이름을 붙여 알려주세요.')
    pollutants = [(name,match) for name,pattern in ALIASES.items()
                  if (match:=re.search(pattern,text,re.I)) and not re.match(NEG,text[match.end():])]
    if len(pollutants)==1:
        put('pollutant',*pollutants[0],'먼저 볼 배출물질')
    return list(rows.values()), source_date, incomplete_start


def try_respond(previous, text, resources, *, config=None, inherited=None):
    last = previous or {}
    active = last.get('route')==KIND and not re.search(r'새\s*질문|처음부터',text)
    opening = bool((inherited is not None or REGULATION.search(text)) and PAIR.search(text) and not OTHER_POLICY.search(text))
    if not (active or opening):
        return None
    regions = resources.get('regions',())
    region, region_issue = resolve(text,regions)
    pending = (last.get('pending_recheck') or {}).get('keys',[]) if active else []
    choice = text in (*SCHEMES.values(),*WEEKS.values())
    followup = (choice or PAIR.search(text) or REGULATION.search(text) or
                region and (is_region_reply(text,region,regions) or DATE_TERM.search(text)) or
                region_issue and re.search(r'지역|시군구|으로\s*바꿔',text) or
                any(re.search(pattern,text) for pattern in (*[PARAMS[key][0] for key in PHYSICAL],RESTRICTED,*BUCKETS.values())) or
                DAY.search(text) or YEAR.search(text) or 'year' in pending and YEAR_REPLY.fullmatch(text) or
                DATE_TERM.search(text) and not re.search(r'농도|건강|공장|다른',text) or
                any(re.fullmatch(pattern+r'(?:으로|로)?[.!?]?',text,re.I) for pattern in ALIASES.values()))
    if not opening and (not followup or OTHER_POLICY.search(text)):
        return None
    from .conversation import new_state

    saved = deepcopy(last or new_state())
    archive_result(saved)
    fields = deepcopy(saved['fields']) if active else dict(inherited or {})
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],question=question,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(note,prompt=None,keys=(),choices=()):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='두 경우를 같은 규제·지역·기간 조건으로 비교합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(note,prompt)))))
        return state

    def hold(prompt,keys=pending):
        state['question'] = saved['question'] if active else question
        if active and last.get('result'):
            state.update(result=last['result'],result_revision=result_revision(last))
        return reply('기존 계산을 유지했습니다.' if active else '',prompt,keys)

    try:
        parsed, source_date, incomplete_start = _patch(text,region,pending)
        changes = {row['key']:row['value'] for row in parsed}
        if region_issue:
            if opening and 'rates' in changes and not active:
                if inherited is not None:
                    proposed = {**fields,**changes}
                    proposed.pop('region',None)
                    proposed.pop('region_name',None)
                    if config:
                        chosen = select(text,parsed,'비교할 준수율과 사용자가 새로 명시한 공통 조건을 확인하세요.',config)
                        state['interpreter'] = 'compatible_llm'
                        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=changes,
                            applied_fields=changes,proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],
                                status='accepted',reason='원문 값과 단위 확인') for row in chosen])
                    state['fields'] = proposed
                    state['carried_calendar'] = {key:value for key,value in inherited.items()
                                                 if proposed.get(key)==value and key not in changes}
                else:
                    state['fields'] = {'rates':changes['rates']}
            return hold(str(region_issue),['region'])
        if not changes and not incomplete_start:
            if source_date and active:
                return retain_turn(last,text,SOURCE_DATE_NOTE)
            return hold('바꿀 조건의 종류와 값, 단위를 알려주세요.')
        proposed = dict(fields)
        if incomplete_start:
            proposed.pop('start',None)
        if changes.get('region') and fields.get('region') not in (None,changes['region']):
            for key in (*PHYSICAL,'year'):
                proposed.pop(key,None)
        if changes.get('scheme') and fields.get('scheme') not in (None,changes['scheme']):
            for key in (*PHYSICAL,'restricted'):
                proposed.pop(key,None)
        if 'traffic_months' in changes:
            proposed.pop('days',None)
        if 'days' in changes:
            proposed.pop('traffic_months',None)
        if 'traffic_week' in changes:
            proposed.pop('traffic_recheck',None)
        proposed.update(changes)
        if 'region' in changes:
            proposed['region_name'] = next(row['name'] for row in regions if row['code']==region)
        policy_year = int(proposed['start'][:4]) if 'start' in proposed else None
        reference = inventory_reference(resources,proposed.get('region'),proposed.get('year'),as_of_year=policy_year)
        chosen = select(text,parsed,'차량 운행규제의 두 준수율과 공통 조건을 구분하고, 예산과 실제 지출 가정은 별개로 확인하세요.',config) if config and parsed and not choice else []
        result = build(proposed,question,reference)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,read_only=True,
                                   ai_updates={},applied_fields={})
        return hold('AI가 입력을 확인하지 못했습니다. 조건 이름과 값을 붙여 다시 적거나 입력 양식에서 확인해 주세요.')
    except ValueError as error:
        return hold(str(error))
    if chosen:
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=changes,applied_fields=changes,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문 값과 단위 확인') for row in chosen])
    state.update(fields=proposed,result=result)
    if inherited is not None or 'carried_calendar' in last:
        prior_calendar = inherited if inherited is not None else last['carried_calendar']
        state['carried_calendar'] = {key:value for key,value in prior_calendar.items()
                                     if proposed.get(key)==value and key not in changes}
    keys,prompt,choices = missing(proposed,result['document']['work'],reference)
    note = SOURCE_DATE_NOTE+'\n\n'+result['summary'] if source_date else result['summary']
    return reply(note,prompt,keys,choices)
