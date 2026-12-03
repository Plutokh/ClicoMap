"""Ground public-parking questions and later edits in their current scenario."""

from copy import deepcopy
import re

from clicomap.planning.parking_demand import FIELDS, MODES, SCOPE, snapshot
from clicomap.reporting.parking_demand import KIND, NEED_LABEL, build

from .conversation_state import archive_result
from .extraction_grounding import ALIASES, MONEY_NUM, number_value
from .policy_navigation import PARKING_DEMAND
from .provider import ProviderError
from .region_intake import is_region_reply, normalized, resolve
from .source_selection import select


AREA = re.compile(r'(?<![가-힣])(?:대구(?:광역시)?\s*)?수성구(?!청)')
RESET = re.compile(r'새\s*질문|처음부터|다른\s*정책')
PLAN = re.compile(r'가동률|주차면|월별\s*(?:사용|가동)|공개\s*(?:자료|현황)|무료\s*환승\s*주차')
COMPARISON_METHOD = re.compile(r'(?:비교|평가)\s*(?:할\s*)?기준(?:을|은|는|이)?\s*(?:어떻|잡아|정해|정리|알려)')
MODE_WORDS = {
    'economics':re.compile(r'수입|징수액|귀속|대기\s*편익|경제성|재정'),
    'displacement':re.compile(r'골목|이면도로|전가|공회전|이동\s*배출'),
    'verification':re.compile(r'회전율|정책\s*전후|전후\s*검증|도로.{0,7}교통량'),
}
COUNT = re.compile(r'주차장\s*(?:은|는|:)?\s*([1-9]|1\d|20)\s*(?:곳|개소|개)')
MONTH = re.compile(r'(?<!\d)(20\d{2})\s*(?:년\s*(0?[1-9]|1[0-2])\s*월|[-./](0?[1-9]|1[0-2])(?!\d))')
YEAR = re.compile(r'(?<!\d)(20\d{2})\s*년(?!\s*\d+\s*월)')
PERIOD = re.compile(r'(?<![\d.])(?:\d{1,3}\s*(?:주|개월|일)|[1-9]\s*년)\s*(?:동안|간)|한\s*달|같은\s*(?:한\s*)?달')
COMMON = re.compile(r'같은\s*(?:시설|주차장|도로)[^.!?\n]{0,35}(?:요일|시간대)[^.!?\n]{0,20}(?:일치|같|동일|맞췄)')
DIFFERENT = re.compile(r'(?:시설|주차장|도로|요일|시간대)[^.!?\n]{0,24}(?:다르|다릅|달라|같지\s*않|일치하지\s*않|맞추지\s*않)')
NUM = r'-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
SEP = r'\s*(?:은|는|을|를|이|가|:)?\s*'
DISPLACE_PATTERNS = {
    'entries':(r'(?:이동\s*비율의\s*)?(?:기준\s*입차|기존\s*입차|전체\s*입차)',r'건|대'),
    'distance':(r'(?:대당\s*|차량당\s*|차량\s*1대당\s*)?추가\s*(?:주행(?:거리)?|이동거리)',r'km(?:\s*/\s*대)?'),
    'idle':(r'(?:대당\s*|차량당\s*|차량\s*1대당\s*)?추가\s*공회전(?:\s*시간)?',r'분(?:\s*/\s*대)?'),
    'moving_factor':(r'(?:추가\s*)?주행\s*(?:배출\s*)?계수',r'g\s*/\s*km'),
    'idle_factor':(r'공회전\s*(?:배출\s*)?계수',r'g\s*/\s*(?:h|시간)'),
}
VERIFY_PATTERNS = {side+'_'+key:(rf'(?:시행\s*)?{prefix}\s*(?:의\s*)?'+label,unit)
                   for side,prefix in (('before',r'전(?!후|체)'),('after','후'))
                   for key,(label,unit) in {'spaces':(r'(?:운영\s*)?주차면(?:수)?','면'),
                                           'days':(r'(?:관측|집계)\s*(?:일수|기간)','일'),
                                           'entries':(r'(?:실제\s*)?입차(?:\s*건수)?','건|대'),
                                           'road':(r'(?:같은\s*(?:도로|시간대)[·\s]*)?(?:도로\s*)?교통량','대')}.items()}
ECON_PATTERNS = {'before_revenue':r'(?:시행\s*)?전\s*(?:지자체\s*)?(?:귀속\s*(?:징수액|수입)|(?:징수액|수입)의\s*귀속분)',
                 'after_revenue':r'(?:시행\s*)?후\s*(?:지자체\s*)?(?:귀속\s*(?:징수액|수입)|(?:징수액|수입)의\s*귀속분)',
                 'public_cost':r'(?:지자체\s*)?추가\s*(?:사업·운영비|운영비|사업비|비용)',
                 'air_benefit':r'(?:별도로\s*산정한\s*)?대기\s*편익'}
SHARE = re.compile(rf'(?:골목(?:으로)?\s*이동\s*비율|이동\s*비율|그중|골목으로\s*(?:주차가\s*)?){SEP}({NUM})\s*%|'
                   rf'({NUM})\s*%\s*(?:(?:가|를)\s*)?(?:골목|이면도로)\s*(?:으로)?\s*(?:이동|옮)')
SIDE_ALIAS = {'만촌역 제1공영주차장':('만촌역 제1','만촌역 1번','만촌역 1주차장'),
              '만촌역 제2공영주차장':('만촌역 제2','만촌역 2번','만촌역 2주차장'),
              '만촌역 공영주차장':('만촌역공영',), '울루루광장공영주차장':('울루루광장',),
              '범어공영주차장':('범어공영',), '수성못공영주차장':('수성못공영',)}


def _sites(text,data):
    found = []
    for name in dict.fromkeys((*data['directory'],*data['observations'])):
        for label in (name,*SIDE_ALIAS.get(name,())):
            key = normalized(label)
            pattern = r'(?<![가-힣])'+r'\s*'.join(map(re.escape,key))+r'(?!\d)'
            if match:=re.search(pattern,text):
                found.append((match.start(),name,match[0]))
                break
    if pair:=re.search(r'만촌역\s*(?:제\s*)?1\s*(?:번|공영|주차장)*\s*(?:[·,와과/및]|하고)\s*(?:제\s*)?2\s*(?:번|공영|주차장)*',text):
        found.extend((pair.start(),name,pair[0]) for name in ('만촌역 제1공영주차장','만촌역 제2공영주차장') if name not in {row[1] for row in found})
    return [(name,quote) for _,name,quote in sorted(found)]


def _window(text):
    months = list(MONTH.finditer(text))
    if months:
        values = [f'{match[1]}-{int(match[2] or match[3]):02}' for match in months]
        if len(values)==2 and not re.search(r'부터|[~∼–]|\s-\s',text[months[0].end():months[1].start()]):
            raise ValueError('두 달 중 원하는 조회 월, 또는 “2025년 3월부터 2025년 6월까지”처럼 조회 범위를 알려주세요.')
        if len(values)>2 or values[0]>values[-1]:
            raise ValueError('조회 시작 월과 끝 월을 순서대로 알려주세요.')
        return [values[0],values[-1]],text[months[0].start():months[-1].end()]
    years = list(YEAR.finditer(text))
    if len(years)==1:
        return [years[0][1]+'-01',years[0][1]+'-12'],years[0][0]
    if len(years)>1:
        raise ValueError('조회할 연도를 하나 지정하거나 시작·종료 월을 알려주세요.')
    return None


def _quantities(text,mode):
    patterns = DISPLACE_PATTERNS if mode=='displacement' else VERIFY_PATTERNS if mode=='verification' else {}
    found = [(key,match[1],match[0]) for key,(label,unit) in patterns.items()
             for match in re.finditer(rf'{label}{SEP}({NUM})\s*(?:{unit})(?![A-Za-z\d/]|\.\d)',text,re.I)]
    if mode=='displacement':
        found.extend(('share',match[1] or match[2],match[0]) for match in SHARE.finditer(text))
        for key,label in (('idle',r'공회전(?:은|을)?'),('distance',r'(?:추가\s*)?주행(?:은|을)?')):
            if key not in {row[0] for row in found} and (zero:=re.search(label+r'\s*(?:없(?:어[요]?|습니다)|발생하지\s*않)',text)):
                found.append((key,'0',zero[0]))
    if mode=='economics':
        found.extend((key,match[1]+match[2],match[0]) for key,label in ECON_PATTERNS.items()
                     for match in re.finditer(rf'{label}{SEP}({MONEY_NUM})\s*(억\s*원|만\s*원|원)',text))
    return found


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old = previous or new_state()
    active = old.get('route')==KIND and not RESET.search(text)
    if not (active or PARKING_DEMAND.search(text) or PLAN.search(text)):
        return None
    place,_ = resolve(text,regions)
    if place and any(row['code']==place and normalized(row['name'])!=normalized(SCOPE) for row in regions):
        return None
    if not (active or AREA.search(text) or re.search(r'범어공영|수성못공영|만촌역|울루루광장',text)):
        return None
    try:
        names = _sites(text,snapshot())
    except (OSError,ValueError):
        names = []
    if not (active or PARKING_DEMAND.search(text) or PLAN.search(text) and names):
        return None
    existing = deepcopy(old['fields']) if active else {}
    mode_hit = next(((key,match[0]) for key,pattern in MODE_WORDS.items() if (match:=pattern.search(text))),None)
    if not (active or names or mode_hit) and COMPARISON_METHOD.search(text) and not re.search(r'공개\s*(?:자료|현황)|가동률|주차면',text):
        return None
    if mode_hit and mode_hit[0]=='displacement' and not PARKING_DEMAND.search(text) and not existing and not names:
        return None
    if not mode_hit and (match:=PLAN.search(text)) and ('mode' not in existing or re.search(r'가동률|월별|공개',match[0])):
        mode_hit = 'inventory',match[0]
    mode = mode_hit[0] if mode_hit else existing.get('mode','inventory')
    scope_count = COUNT.search(text)
    quantities = _quantities(text,mode)
    mode_changed = mode!=existing.get('mode',mode)
    period = PERIOD.search(text) if mode in ('displacement','economics') else None
    short_period = re.fullmatch(r'\s*(\d{1,3}\s*(?:일|주|개월)|[1-9]\s*년|한\s*달)(?:이에요|입니다|로|간)?[.!?]?\s*',text) if active and not period and mode in ('displacement','economics') else None
    period = period or short_period
    pollutant = [(key,match[0]) for key,pattern in ALIASES.items() if (match:=re.search(pattern,text,re.I))] if mode=='displacement' else []
    negated = DIFFERENT.search(text) if mode=='verification' else None
    matched = (negated or COMMON.search(text)) if mode=='verification' else None
    window_request = mode=='inventory' and active and (MONTH.search(text) or YEAR.search(text))
    if (active and not (names or scope_count or quantities or mode_hit or period or pollutant or matched or window_request
                       or PARKING_DEMAND.search(text) or is_region_reply(text,place,regions))):
        return None
    state = deepcopy(old)
    archive_result(state)
    state.update(route=KIND,fields=existing,revision=old['revision']+1,result=None,clarification=None,
                 interpreter='local',extraction={},question=(((old.get('question') or '')+'\n추가 조건: ' if active else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])
    state.pop('view_request',None)
    state.pop('pending_recheck',None)

    def reply(note,prompt=None):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=[],reason='같은 시설·기간의 입력을 확인합니다.')
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(note,prompt)))))
        return state

    items=[]

    def propose(key,value,quote,label):
        items.append(dict(key=key,value=value,quote=quote,label=label))

    if area:=AREA.search(text):
        propose('region_name',SCOPE,area[0],'대상 지역')
    if mode_hit:
        propose('mode',mode,mode_hit[1],'보고 싶은 결과')
    for index,(name,quote) in enumerate(names):
        propose('site_'+str(index),name,quote,'대상 주차장')
    if scope_count:
        propose('site_count',int(scope_count[1]),scope_count[0],'대상 주차장 수')
    if period:
        propose('period',re.sub(r'\s*(?:동안|간)$','',period[0]).strip(),period[0],'공통 비교 기간')
    if len(pollutant)>1:
        return reply('', '골목 주행·공회전 계수를 적용할 물질을 하나 알려주세요.')
    if pollutant:
        propose('species',pollutant[0][0],pollutant[0][1],'배출 물질')
    if matched:
        propose('matched',negated is None,matched[0],'시설·도로·요일·시간대 일치')
    try:
        if mode=='inventory' and (window:=_window(text)):
            propose('window',window[0],window[1],'조회 월')
        seen=set()
        for key,token,quote in quantities:
            value=number_value(token.replace('원','').replace(' ',''))
            if key in seen or re.match(r'\s*(?:~|–|∼|이상|이하|말고|(?:이|가)?\s*아니라|에서\s*\d)',text[text.index(quote)+len(quote):]):
                raise ValueError(NEED_LABEL[key]+'에 적용할 최종 값 하나를 알려주세요.')
            if not (0<=value<=(100 if key=='share' else 1e15)) or key.endswith(('_days','_spaces')) and value==0:
                raise ValueError(NEED_LABEL[key]+'의 범위를 확인해 주세요.')
            if key.endswith(('_days','_spaces','_entries','_road')) or key=='entries':
                if int(value)!=value:
                    raise ValueError(NEED_LABEL[key]+'은 정수로 알려주세요.')
                value=int(value)
            propose(key,value,quote,FIELDS[key][0])
            seen.add(key)
        selected = select(text,items,'주차장 질문의 실제 범위와 이번에 명시한 조건만 확인하세요.',config) if items and config is not None else []
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply(str(error),'이번에 변경할 조건을 다시 적거나 입력 체크리스트에서 적용해 주세요.')
    except (ValueError, OverflowError) as error:
        return reply('',str(error))
    updates = {row['key']:row['value'] for row in items if not row['key'].removeprefix('site_').isdigit()}
    if names:
        stated = [name for name,_ in names]
        keeps_old = bool(re.search(r'추가|포함',text)) and not re.search(r'대신|말고',text)
        updates['sites'] = list(dict.fromkeys([*(existing.get('sites',[]) if keeps_old else []),*stated]))
    changed_site = 'sites' in updates and existing.get('sites')!=updates['sites']
    changed_period = 'period' in updates and 'period' in existing and updates['period']!=existing['period']
    if mode_changed or changed_site or changed_period:
        existing={key:value for key,value in existing.items() if key not in FIELDS and key!='matched'}
        if mode_changed:
            existing.pop('period',None)
        state['fields']=existing
    if 'species' in updates and 'species' in existing and existing['species']!=updates['species']:
        for key in ('moving_factor','idle_factor'):
            existing.pop(key,None)
    existing.update(region_name=SCOPE,mode=mode,**{key:value for key,value in updates.items() if key not in ('region_name','mode')})
    if selected:
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
                                   proposals=[dict(key=row['label'],value=row['value'],quote=row['quote'],status='accepted',
                                                   reason='원문과 검토 범위를 확인') for row in selected])
    names = existing.get('sites',[])
    count = existing.get('site_count')
    if names and count and len(names)!=count:
        return reply(f'현재 지정한 주차장은 {", ".join(names)}입니다.',f'대상 {count}곳의 전체 이름이나 수정할 대상 수를 알려주세요.')
    if count and not names and mode!='inventory':
        return reply(f'공영주차장 {count}곳의 비교로 유지합니다.','대상 시설 이름을 먼저 알려주세요.')
    try:
        state['result'] = result = build(existing,state['question'])
    except (OSError,ValueError) as error:
        return reply('',str(error))
    if mode=='inventory' and not names:
        prompt = f'대상 {count}곳의 주차장 이름을 알려주세요.' if count else '어느 공영주차장을 비교할까요? 주차장 이름이나 위치를 알려주세요.'
    elif missing:=result['document']['missing']:
        prompt = '이동 비율의 기준이 되는 입차 건수를 알려주세요. 기존 전체 입차 중 이동한 비율인지 확인합니다.' if mode=='displacement' and 'entries' in missing else (
            '시행 전후의 주차장과 도로 구간, 요일·시간대를 같은 기준으로 맞췄나요?' if missing[0]=='matched' else
            ', '.join(NEED_LABEL[key] for key in missing[:2])+'을 알려주세요.')
    else:
        prompt=None
    return reply(result['summary'],prompt)
