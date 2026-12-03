"""Bind a joint vehicle regulation to both districts and the user's activity conditions."""

from copy import deepcopy
from datetime import date
import re

from clicomap.reporting.regional_traffic import KIND, WEEKS, build, inventory, missing

from .boundary_traffic_intake import NEW, places, starts as asks_boundary
from .conversation_state import archive_result, result_revision
from .extraction_grounding import ALIASES, NEG, positive_species
from .provider import ProviderError
from .region_intake import _belongs, _declared_provinces, is_region_reply
from .source_selection import select
from .traffic_intake import extract, short_period
from .vehicle_policy_intake import explicit_restriction


JOINT = re.compile(r'공동|함께|같이|동시|둘\s*다|두\s*(?:구(?!역)|지역|시군구|자치구)\s*모두')
REGULATION = re.compile(r'(?:차량|자동차|통행|운행).{0,9}(?:규제|제한)|(?:2|이)\s*부제')
GEOGRAPHY = re.compile(r'(?:대상|비교|규제)\s*지역|(?:[구군시])(?:와|과|랑|이랑|하고)\s*')
AREA_PAIR = re.compile(r'(?:[구군시])(?:와|과|랑|이랑|하고)|두\s*(?:구(?!역)|곳|지역|시군구|자치구|지자체)')
OTHER = re.compile(r'보일러|산업\s*방지시설|육상전력|실내\s*정화|(?:내일|모레).{0,24}(?:농도|예보)')
SPILLOVER = re.compile(r'재비산|우회|정체|경계\s*(?:도로|통행)|대체\s*(?:교통|통행)')
CORRIDOR = re.compile(r'인접한\s*(?:통행로|도로)|방향별|검지기')
ENDPOINT = re.compile(r'농도|건강편익|주민\s*노출|집행비|사업비|예산|비용|경제성')
COMPARISON = re.compile(r'단독|한\s*(?:쪽|곳|지역|구)만|대비|차이|비교|얼마나|효과')
DATE = re.compile(r'(?<!\d)(20\d{2})(?:\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일|-(\d{1,2})-(\d{1,2}))(?!\d)')
YEAR = re.compile(r'(?:배출\s*기준\s*연도|기준\s*연도|CAPSS\s*기준)\s*(?:으로|를|은|는|:)?\s*(20\d{2})\s*년',re.I)
BARE_YEAR = re.compile(r'(20\d{2})\s*년(?:으로|입니다|이요)?[.!?]?$')
BARE_DAYS = re.compile(r'(\d+)\s*일(?:입니다|이요|이에요|로)?[.!?]?$')
PCT = r'(?P<pct>-?(?:\d+(?:\.\d+)?|\.\d+))\s*(?:[%％]|퍼센트)'
ACTIVITY = r'(?:도로\s*(?:차량\s*)?|차량\s*|교통\s*)(?:활동(?:량)?|순주행(?:량)?|통행량|주행량)'
RATE = re.compile(ACTIVITY+r'\s*(?:을|를|은|는|이|가|의|:)?\s*(?P<drop>감소율|감축률|감소|감축)?\s*'
                  r'(?P<common>(?:두\s*(?:구|지역)\s*모두|각각|공통으로)\s*)?'+PCT)
PCT_END = r'(?:입니다|이요|로|으로|로\s*바꿔줘|였어요)?[.!?]?$'


def _places(text, regions, *, strict=True):
    # Separate names with their province qualifiers before resolving shared aliases.
    parts = re.split(r'(?<=[구시군])(?:와|과|이랑|랑|하고)\s*|[,·]\s*',text)
    if len(parts)==1:
        return places(text,regions,opening=strict)
    provinces = _declared_provinces(text)
    shared = [row for row in regions if _belongs(row['name'].split()[0],provinces)] if len(provinces)==1 else regions
    found = {}
    for part in parts:
        for area,quote in places(part,shared if not _declared_provinces(part) else regions,opening=strict):
            found[area['code']] = area,quote
    return list(found.values())


def _rates(text, areas, pending):
    items = []
    previous = 0
    regime = 'solo_pct'
    for match in RATE.finditer(text):
        tail = text[match.end():]
        if re.match(NEG,tail) or re.match(r'\s*(?:증가|늘|~|∼|에서|또는)',tail):
            raise ValueError('적용할 도로 활동 감소율 한 개를 지역 이름과 함께 알려주세요.')
        if not match['drop'] and not re.match(r'\s*(?:씩\s*)?(?:감소|감축|줄)',tail):
            raise ValueError('이 비율이 전체 도로 활동의 감소율인지 확인해 주세요.')
        prefix = re.split(r'[,;.\n]',text[previous:match.start()])[-1]
        previous = match.end()
        targets = _places(prefix,areas)
        common = match['common'] or re.search(r'각각|공통|두\s*(?:곳|구|지역)|둘\s*다|모두|같은',prefix)
        if len(targets)>1 and not common:
            raise ValueError('한 비율을 두 지역에 공통으로 적용하나요? 지역별 비율을 적거나 두 지역 공통이라고 알려주세요.')
        code = targets[0][0]['code'] if len(targets)==1 and not common else 'all'
        criteria = list(re.finditer(r'단독|(?:공동|동시)(?=\s*(?:시행|때|인|으로는|만|$))|함께\s*(?=시행할\s*때)',prefix))
        if criteria:
            regime = 'solo_pct' if criteria[-1][0]=='단독' else 'joint_pct'
        items.append((regime,code,float(match['pct']),prefix+match[0]))
    pending_area = next((key.split('_',1)[1] for key in pending if key.startswith('activity_')),None)
    if not items and ('activity' in pending or pending_area):
        match = re.fullmatch(r'(?:(?:두\s*(?:구|지역)\s*모두|같은|공통)\s*)?'+PCT+PCT_END,text)
        if match:
            common = re.search(r'모두|같은|공통',match[0])
            items.append(('solo_pct','all' if common else pending_area or 'all',float(match['pct']),match[0]))
    return items


def _changes(text, places_found, fields, pending, opening):
    values = {}

    def put(key,value,quote,label):
        if key in values and values[key]['value']!=value:
            raise ValueError(label+'은 적용할 값 하나를 알려주세요.')
        values[key] = dict(key=key,value=value,quote=quote,label=label)

    current = fields.get('areas',[])
    if len(places_found)>2:
        raise ValueError('한 번에 비교할 서로 다른 두 시군구를 알려주세요.')
    mentioned = [area for area,_ in places_found]
    if len(mentioned)==2:
        codes = {area['code'] for area in mentioned}
        if not current or (codes!={area['code'] for area in current} and (opening or GEOGRAPHY.search(text) or 'regions' in pending)):
            put('areas',mentioned,text,'함께 비교할 두 지역')
    elif len(mentioned)==1 and len(current)<2 and (opening or 'regions' in pending):
        combined = list({area['code']:area for area in [*current,*mentioned]}.values())
        put('areas',combined,places_found[0][1],'검토 지역')
    elif len(mentioned)==1 and GEOGRAPHY.search(text) and mentioned[0] not in current:
        raise ValueError('대상 지역을 바꾸려면 새로 비교할 두 시군구를 함께 알려주세요.')
    targets = values.get('areas',{}).get('value',current)
    if re.search(ACTIVITY,text) and {area['code'] for area in mentioned}-{area['code'] for area in targets}:
        raise ValueError('현재 비교할 두 지역과 다른 곳의 활동 조건입니다. 대상 지역 두 곳을 먼저 확인해 주세요.')
    for regime,code,pct,quote in _rates(text,targets,pending):
        label = next((area['name'] for area in targets if area['code']==code),'두 지역 공통')
        put(regime+':'+code,pct,quote,label+(' 공동 시행' if regime=='joint_pct' else ' 단독 기준')+' 활동 감소율')

    days,issue = short_period(text)
    if issue:
        raise ValueError(str(issue))
    if days is None and (bare:=BARE_DAYS.fullmatch(text)):
        days = int(bare[1])
    if re.search(r'\d+\.\d+\s*일|\d+\s*(?:개월|달)\s*(?:간|동안)',text):
        raise ValueError('여기서는 두 지역에 같은 단기 시행 일수를 적용합니다. 1~366일 정수로 알려주세요.')
    if days is not None:
        put('days',days,text,'공통 시행 일수')
    if dates:=list(DATE.finditer(text)):
        if len(dates)!=1:
            raise ValueError('두 지역의 공통 시작일 하나와 시행 일수를 알려주세요.')
        when = dates[0]
        year,m1,d1,m2,d2 = when.groups()
        try:
            start = date(int(year),int(m1 or m2),int(d1 or d2)).isoformat()
        except ValueError as error:
            raise ValueError('달력에 있는 시행 시작일을 알려주세요.') from error
        put('start',start,when[0],'공통 시작일')
    schedule = extract(text,context=True)
    if week:=schedule.get('traffic_week'):
        put('week',week,text,'공통 시행 요일')
    if schedule.get('traffic_recheck')=='unsupported_schedule':
        put('schedule_issue',True,text,'추가 일정 근거가 필요한 조건')
    for match in YEAR.finditer(text):
        if not re.match(NEG,text[match.end():]):
            put('year',int(match[1]),match[0],'공통 배출 기준연도')
    if 'year' in pending and (match:=BARE_YEAR.fullmatch(text)):
        put('year',int(match[1]),match[0],'공통 배출 기준연도')
    if len(species:=list(dict.fromkeys(positive_species(text))))==1:
        put('pollutant',species[0],text,'먼저 볼 배출물질')
    if re.search(r'공동.{0,12}(?:단독과\s*같|효과\s*가정\s*(?:해제|삭제)|같은\s*강도)',text):
        put('clear_joint',True,text,'공동 시행 강도를 단독과 같게 두기')
    if not values and (opening or len(mentioned)==2):
        put('review',True,text,'두 지역 차량 규제 검토')
    return list(values.values())


def try_respond(previous,text,resources,*,config=None):
    last = previous or {}
    active = last.get('route')==KIND and not NEW.search(text)
    regions = resources.get('regions',())
    corridor = asks_boundary(text) and (CORRIDOR.search(text) or SPILLOVER.search(text))
    opening = (not NEW.search(text) and not OTHER.search(text) and REGULATION.search(text) and JOINT.search(text)
               and COMPARISON.search(text) and (explicit_restriction(text) or re.search(r'차량을\s*(?:규제|제한)',text))
               and not corridor and (AREA_PAIR.search(text) or len(_places(text,regions,strict=False))>=2))
    if not (opening or active) or OTHER.search(text):
        return None
    pending = (last.get('pending_recheck') or {}).get('keys',[]) if active else []
    prior = last['fields'] if active else {}
    region_reply = any(is_region_reply(text,area['code'],regions) for area in prior.get('areas',()))
    species_reply = any(re.fullmatch(r'(?:'+pattern+r')(?:으로|로|도|만)?[.!?]?',text,re.I) for pattern in ALIASES.values())
    percent_reply = any(key.startswith('activity') for key in pending) and re.search(PCT,text)
    follow = ('regions' in pending and _places(text,regions,strict=False) or percent_reply or
              GEOGRAPHY.search(text) or region_reply or re.search(ACTIVITY,text) or YEAR.search(text) or
              'year' in pending and BARE_YEAR.fullmatch(text) or
              DATE.search(text) or BARE_DAYS.fullmatch(text) or re.search(r'이틀|사흘|기간|동안|평일|매일|공휴일|격주|시간대',text)
              or species_reply or SPILLOVER.search(text) or ENDPOINT.search(text) or re.search(r'준수율|면제율|대상\s*비중',text)
              or (JOINT.search(text) and COMPARISON.search(text)))
    if not opening and not follow:
        return None
    if corridor:
        return None
    from .conversation import new_state

    old = deepcopy(last or new_state())
    archive_result(old)
    question = ((old['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=prior.copy(),revision=old['revision']+1,history=old['history'],question=question,
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])

    def reply(note,prompt=None,keys=(),choices=()):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='두 지역에 같은 평가기간과 배출 범위를 적용합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(note,prompt)))))
        return state

    def hold(prompt):
        if active and last.get('result'):
            state.update(result=last['result'],result_revision=result_revision(last),question=last['question'])
        return reply('직전 조건을 유지했습니다.' if active else '',prompt,pending)

    try:
        pairs = _places(text,regions,strict=bool(opening or 'regions' in pending or GEOGRAPHY.search(text)))
        parsed = _changes(text,pairs,prior,pending,opening)
        if not parsed:
            if SPILLOVER.search(text):
                return hold('우회·정체를 포함하려면 구간별 기준·시행 교통량, 속도와 우회 경로가 필요합니다. 두 지역 경계 통행 비교로 검토할 수 있습니다.')
            if ENDPOINT.search(text):
                return hold('이 기록은 직접 배출을 비교합니다. 농도에는 지역별 배출-농도 반응, 비용에는 지역별 집행비와 공동비가 필요합니다.')
            return hold('바꿀 지역·시행 일수·도로 활동 감소율 중 하나를 이름과 단위로 알려주세요.')
        patch = {row['key']:row['value'] for row in parsed}
        proposed = deepcopy(prior)
        if 'areas' in patch and prior.get('areas') and len(prior['areas'])==2 and patch['areas']!=prior['areas']:
            for key in ('solo_pct','joint_pct','year'):
                proposed.pop(key,None)
        for regime in ('solo_pct','joint_pct'):
            if regime=='joint_pct' and patch.get('clear_joint'):
                proposed.pop(regime,None)
            rates = {key.split(':',1)[1]:value for key,value in patch.items() if key.startswith(regime+':')}
            if rates:
                proposed[regime] = ({} if 'all' in rates else proposed.get(regime,{})) | rates
        if 'week' in patch:
            proposed.pop('schedule_issue',None)
        proposed.update({key:value for key,value in patch.items() if ':' not in key and key not in ('review','clear_joint')})
        reference = inventory(resources,proposed)
        chosen = select(text,parsed,'두 자치구 이름, 공통 일정, 지역별 단독 혹은 공동 시행의 도로 활동 감소율을 구분하고 원문만 확인하세요.',config) if config and text not in WEEKS.values() else []
        result = build(proposed,reference,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 입력을 확인하지 못했습니다. 대상 지역, 일수 또는 도로 활동 감소율의 이름을 붙여 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    if chosen:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=patch,applied_fields=patch,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='지역·시행안·단위의 원문 확인') for row in chosen])
    state.update(fields=proposed,result=result)
    keys,prompt,choices = missing(proposed,reference,result['document']['work'])
    notes = result['summary']
    if SPILLOVER.search(text):
        notes += ' 우회·정체 배출을 함께 평가하려면 구간별 기준·시행 교통량, 속도와 경로가 필요합니다.'
    if ENDPOINT.search(text):
        notes += ' 농도에는 배출-농도 반응, 비용에는 지역별 집행비와 공동비가 별도로 필요합니다.'
    if re.search(r'준수율|면제율|대상\s*비중',text):
        notes += ' 준수율이나 제한 대상 비율을 전체 도로 활동 감소율로 바로 적용할 수는 없습니다.'
    return reply(notes,prompt,keys,choices)
