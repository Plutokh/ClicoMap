"""Resolve seasonal load and cost inputs without filling unconfirmed bills."""

from copy import deepcopy
import re

from clicomap.planning.port_ice_load import PEAK_COMPONENTS, PEAK_SOURCES, PLANS, SPECS, missing, peak_source
from clicomap.reporting.port_ice_load import KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, NUM, number_value
from .policy_dates import NEXT_YEAR, YEAR_HINT, named_bounds
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, TAIL
from .source_draft import SourceDraft, add_input, covers_packet, numeric_replies
from .source_selection import select


TYPES = {'flake':'FAO 온대 조각 얼음 제빙 참고값', 'tube':'FAO 온대 관형 얼음 제빙 참고값', 'block':'FAO 온대 블록 얼음 제빙 참고값'}
UNITS = {'년':r'년','%':r'%|퍼센트','원':r'원(?!\s*/)','원/월':r'원(?:\s*/\s*월)?(?!\s*/)',
         '원/년':r'원(?:\s*/\s*년)?(?!\s*/)','원/L':r'원\s*/\s*(?:l|ℓ|리터)',
         'L/kWh':r'(?:l|ℓ|리터)\s*/\s*kWh','kWh/월':r'kWh(?:\s*/\s*월)?(?!\s*/)',
         'kWh/톤':r'kWh\s*/\s*(?:톤|t)','톤/월':r'(?:톤|t)(?:\s*/\s*월)?(?!\s*/)',
         'kW':r'kW(?![a-z]|\s*/)','원/kWh':r'원\s*/\s*kWh'}
ALIASES = {
    'peak_energy':r'성수기\s*(?:월평균|월|매달)\s*(?:공통\s*)?(?:전력량|사용량|전기\s*사용량)',
    'quiet_energy':r'비수기\s*(?:월평균|월|매달)\s*(?:공통\s*)?(?:전력량|사용량|전기\s*사용량)',
    'demand':r'(?:공통|전체)\s*동시\s*최대\s*(?:부하|전력)',
    'project_capital':r'(?<!교체안\s)(?<!보강안\s)대상\s*투자비|(?<!교체안\s)(?<!보강안\s)분담할\s*투자비',
    'user_share':r'항만\s*사용자(?:\s*(?:분담률|부담률|부담|분담))?|사용자\s*(?:분담률|부담률|부담|분담)',
    'city_share':r'(?:지자체|지방자치단체|지방비)(?:\s*(?:분담률|부담률|부담|분담))?',
    'grant_share':r'(?:국비|국가|정부)(?:\s*(?:분담률|부담률|부담|분담))?',
}
PORT = r'항만|북항|목포시|어선|부두|접안|수협'
ICE = r'제빙|얼음\s*(?:제조|생산)|제빙기'
LOAD = r'하역|냉장|전력|전기|디젤|가동'
SEASON = re.compile(
    r'(?P<start_quote>성수기(?:는|가|를)?\s*(?P<start>\d{1,2})\s*월)(?P<start_day>\s*\d{1,2}\s*일)?'
    r'\s*(?:부터|~|∼|→|에서|-)\s*'
    rf'(?P<end_quote>(?P<hint>{YEAR_HINT})?\s*(?P<end>\d{{1,2}})\s*월)(?P<end_day>\s*\d{{1,2}}\s*일)?')
MONTH_LABELS = {'start':'성수기 시작 월','end':'성수기 종료 월'}
MONTH_PRECISION = '성수기 대안 비교는 달 전체를 계산합니다. 적용할 시작 월과 종료 월을 알려주세요.'
RESET = r'새\s*(?:질문|대화)|처음부터'
SITE_CHANGE = r'다른\s*(?:부두|항만|제빙\s*시설|공장)(?:로|으로|을|를)\s*(?:바꿔|변경|검토|비교)'
RELEVANT = r'성수기|비수기|부하|제빙|하역|고지서|전력|가동시간|투자비|분담|부담|유지비|경유|계통|계량값|원단위'
SOURCE_PHRASES = {
    'components':r'계량(?:값|치)\s*(?:은\s*)?대신\s*(?:얼음\s*생산량|제빙(?:량|\s*생산량)).{0,18}?원단위로\s*(?:다시\s*)?계산',
    'meter':r'(?:이전|기존|처음)\s*(?:의\s*)?계량(?:값|치)으로\s*(?:되돌|돌아|다시\s*계산|계산)',
}


def _season_prompt(keys):
    if len(keys)==1:
        return f'성수기 대안 비교는 달 전체를 계산합니다. 적용할 {MONTH_LABELS[keys[0]]}을 알려주세요.'
    return MONTH_PRECISION


def _items(text,pending,*,season_followup=False):
    found = {}
    issues = {}
    partial = set()
    rollover = ''

    def add(key,value,quote,label=None):
        add_input(found,issues,key,value,quote,label or SPECS[key][0])

    if (match:=SEASON.search(text)) and not re.match(NEG,text[match.end():]):
        start,end = int(match['start']),int(match['end'])
        partial.update(key for key in MONTH_LABELS if match[key+'_day'])
        if match['hint']:
            rollover = match[0]
        for key,value in (('start',start),('end',end)):
            if key not in partial:
                add(key,value,match[key+'_quote'].strip() if partial else match[0],MONTH_LABELS[key])
    named = tuple(named_bounds(text,scope='성수기',contextual=season_followup or bool(partial)))
    if not named and len(pending)==1 and pending[0] in MONTH_LABELS:
        key = pending[0]
        hint = rf'(?P<hint>{YEAR_HINT})?\s*' if key=='end' else ''
        for bare in numeric_replies(hint+r'(?P<month>\d{1,2})\s*월',text):
            add(key,int(bare['month']),bare[0],MONTH_LABELS[key])
            if key=='end' and bare['hint']:
                rollover = bare[0]
    for bound in named:
        key = bound.role
        if key=='end' and bound.year_offset is not None:
            rollover = bound.quote
        if bound.day is not None or bound.year is not None or not 1<=bound.month<=12 or key=='start' and bound.year_offset is not None:
            partial.add(key)
        else:
            add(key,bound.month,bound.quote,MONTH_LABELS[key])
    if re.search(r'성수기(?:는|가|를)?\s*\d{1,2}\s*월\s*\d{1,2}\s*일',text):
        partial.add('start')
    for key in partial:
        found.pop(key,None)

    for key,(label,unit) in SPECS.items():
        pattern = ALIASES.get(key,re.escape(label).replace(r'\ ',r'\s*'))
        if key.startswith(('equipment_','grid_')):
            if key.startswith('equipment_'):
                pattern = pattern.replace(r'장비\s*교체안',r'(?:장비\s*)?교체(?:안| 대안)')
            else:
                pattern = pattern.replace(r'전력\s*보강안',r'(?:전력\s*)?보강(?:안| 대안)')
        expr = rf'(?P<value>{MONEY_NUM if unit.startswith("원") else NUM})\s*(?:{UNITS[unit]})'
        # Each unit belongs to a full named field or a single pending prompt.
        matches = list(re.finditer(rf'(?:{pattern}){ATTACH}{expr}',text,re.I))
        if not matches and pending==(key,):
            matches = numeric_replies(expr,text)
        if not matches and re.search(rf'(?:{pattern}){ATTACH}[+-]?\d',text,re.I):
            issues[key] = f'{label}의 값을 {unit} 단위로 알려주세요.'
        for match in matches:
            tail = text[match.end():]
            if re.match(NEG,tail):
                continue
            if unit=='년' and re.match(rf'\s*{NUM}\s*(?:개월|일)',tail) or re.match(TAIL,tail):
                issues[key] = label+'을 하나의 기준값으로 알려주세요.'
                continue
            add(key,number_value(match['value']),match[0])
    for key,phrase in TYPES.items():
        if match := re.search(re.escape(phrase),text):
            tail = re.match(r'\s*(?:제외|취소|쓰지\s*않|쓰지\s*말|적용하지\s*않)',text[match.end():])
            add('ice_type',None if tail else key,match[0]+(tail[0] if tail else ''),'FAO 온대 제빙 방식')
    for key,label in PEAK_SOURCES.items():
        match = re.search(rf'{re.escape(label)}|{SOURCE_PHRASES[key]}',text)
        if match and not re.match(rf'{NEG}|(?:하지|가지|지)\s*(?:않|말)',text[match.end():]):
            add('peak_basis',key,match[0],'성수기 전력량 산정 기준')
    issues.update((key,_season_prompt((key,))) for key in MONTH_LABELS if key in partial)
    return found,issues,rollover


def binds_explicit_packet(state,text,parts):
    draft = SourceDraft(state,KIND,True)
    try:
        found,_,_ = _items(text,draft.keys,season_followup=True)
        quotes = [row['quote'] for row in found.values()]
        quotes.extend(bound.quote for bound in named_bounds(text,scope='성수기',contextual=True))
    except (ValueError,OverflowError):
        return False
    return covers_packet(parts,quotes)


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = all(re.search(pattern,text,re.I) for pattern in (PORT,ICE,LOAD))
    if not (active or opening):
        return None
    if not opening and re.search(r'보일러|야적|연마|하역\s*트럭\s*예약|대기\s*차량|선내\s*발전|내일.{0,12}농도',text):
        return None
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    fields = saved['fields'].copy() if active else {}
    draft = SourceDraft(old,KIND,active)
    pending = draft.keys
    if active and not draft.saved and (legacy := (old.get('pending_recheck') or {}).get('season_draft')):
        if legacy['seal']==draft.seal:
            draft.saved = {**legacy,'issues':{key:_season_prompt((key,)) for key in pending}}
        else:
            pending = ()
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    archive_result(saved)
    state = new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(content,keys=(),prompt=''):
        if prompt:
            choices = list(TYPES.values()) if keys==('peak_energy',) and 'ice_tonnes' in state['fields'] else []
            if keys==('peak_basis',):
                choices = list(PEAK_SOURCES.values())
            state['clarification'] = dict(prompt=prompt,choices=choices,reason='같은 서비스와 기간에서 서로 다른 전력·비용 항목을 확인합니다.')
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(content,prompt)))))
        return state

    def hold(message,keys=pending):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return reply('',keys,message)

    try:
        candidates,issues,rollover = _items(text,pending,season_followup=active)
        items = list(candidates.values())
        region,issue = resolve(text,regions)
        if region and (opening or is_region_reply(text,region,regions) or '지역은' in text):
            name = next(row['name'] for row in regions if row['code']==region)
            items.append(dict(key='region',value=name,quote=text,label='대상 지역'))
        elif issue and '지역은' in text:
            return hold(str(issue))
        if match := re.search(SITE_CHANGE,text):
            items.append(dict(key='new_site',value=True,quote=match[0],label='시설 변경'))
        incoming = {item['key']:item['value'] for item in items}
        last_region = draft.prior_value('region',fields.get('region'))
        changed_site = incoming.get('new_site') or ('region' in incoming and last_region not in (None,incoming['region']))
        mode = fields.get('mode','compare') if changed_site else draft.prior_value('mode',fields.get('mode','compare'))
        previous_mode = mode
        keys = incoming.keys()
        if re.search(r'(?:공개|실적|과거).{0,20}(?:목포\s*북항|지원단지|사업비)|지원단지.{0,18}(?:공개|총사업비)',text):
            mode = 'public'
        elif re.search(r'고지서.{0,26}(?:확인|가동시간|무엇|자료)|어떤.{0,12}자료.{0,12}(?:확인|필요)',text) and not (keys & SPECS.keys()):
            mode = 'evidence'
        elif re.search(r'투자비.{0,34}(?:나눠|분담|배분|부담)|(?:사용자|지자체).{0,25}(?:분담|부담)',text) or keys & {'project_capital','user_share','city_share','grant_share'}:
            mode = 'funding'
        elif re.search(r'(?:비수기|하역이\s*없는).{0,26}유지비.{0,30}(?:계속|경제성|떨어|부담|비교)',text):
            mode = 'idle_cost'
        elif opening and re.search(r'교체.{0,25}보강.{0,40}비교',text) or active and re.search(r'(?:두\s*(?:안|대안)|두\s*사업).{0,20}총\s*비용.{0,20}(?:비교|대조)',text):
            mode = 'compare'
        elif mode in ('evidence','public') and keys & (SPECS.keys() | {'start','end','ice_type','peak_basis'}):
            mode = 'compare'
        if mode=='funding':
            for plan,pattern in (('equipment',r'(?:장비\s*)?교체안'),('grid',r'(?:전력\s*)?보강안')):
                if match := re.search(rf'{pattern}(?:의)?\s*투자비',text):
                    items.append(dict(key='fund_plan',value=plan,quote=match[0],label='분담할 대안'))
                    break
        using_draft = bool(draft.saved and not changed_site and mode==previous_mode)
        if not using_draft and (mode!=fields.get('mode') or draft.saved and mode!=previous_mode):
            items.append(dict(key='mode',value=mode,quote=text,label='질문의 계산 또는 근거 목적'))
        if not (items or issues):
            if re.search(RELEVANT,text):
                return draft.keep_on_hold(hold(draft.prompt if using_draft else '바꾸려는 제빙·하역 조건과 수치 단위를 알려주세요.'))
            return None
        items,issues = draft.combine(items,issues,same_scope=using_draft)
        if not rollover and using_draft and not MONTH_LABELS.keys()<=candidates.keys():
            rollover = draft.saved.get('rollover','')
        staged = {item['key']:item['value'] for item in items}
        bounds = {**({} if changed_site else fields),**staged}
        next_year = bool(re.search(NEXT_YEAR,rollover))
        if rollover and MONTH_LABELS.keys()<=bounds.keys() and next_year!=(bounds['start']>bounds['end']):
            keys = (tuple(key for key in MONTH_LABELS if key in pending) if using_draft else ()) or (
                ('end',) if 'end' in staged else ('start',))
            detail = ('이듬해까지 이어지는 성수기는 시작 월보다 앞선 월에 끝납니다.' if next_year else
                      '같은 해에 끝나는 성수기의 종료 월은 시작 월과 같거나 그 뒤여야 합니다.')
            issues.update((key,detail+' '+_season_prompt((key,))) for key in keys)
            items = [item for item in items if item['key'] not in keys]
        if issues:
            months = tuple(key for key in MONTH_LABELS if key in issues)
            prompts = list(dict.fromkeys(issues[key] for key in issues if key not in MONTH_LABELS))
            if months:
                prompts.insert(0,_season_prompt(months) if len(months)>1 else issues[months[0]])
            return draft.store(hold(' '.join(prompts),(*months,*(key for key in issues if key not in months))),items,issues,rollover=rollover)
        selection_text = draft.with_sources(text,items)
        edits = staged
        if edits.pop('new_site',False) or ('region' in edits and fields.get('region') not in (None,edits['region'])):
            fields = {k:v for k,v in fields.items() if k in ('region','mode')}
        if 'project_capital' in edits and 'fund_plan' not in edits and fields.get('fund_plan'):
            fields.pop('fund_plan',None)
            fields = {k:v for k,v in fields.items() if k not in ('user_share','city_share','grant_share')}
        if edits.get('fund_plan') and fields.get('fund_plan')!=edits['fund_plan']:
            fields = {k:v for k,v in fields.items() if k not in ('user_share','city_share','grant_share')}
        if 'ice_type' in edits and edits['ice_type']!=fields.get('ice_type') and 'ice_rate' not in edits:
            fields.pop('ice_rate',None)
        if 'ice_type' in edits and edits['ice_type'] is None:
            fields.pop('ice_type',None)
            edits.pop('ice_type')
        if 'peak_energy' in edits and 'peak_basis' not in edits and fields.get('peak_basis')=='components':
            fields['peak_basis'] = 'meter'
        proposed = {'mode':mode,**fields,**edits}
        instructions = ('항만 제빙·하역 자료입니다. 성수기 시작과 종료 월, 월 사용량 kWh와 동시 최대 kW, '
                        '계통 비중과 비수기 유지비, 투자비 분담을 구분하세요. 계량값과 제빙량·원단위는 서로 다른 계산 기준입니다.')
        if using_draft:
            instructions += (' 확인 답변에서 바뀐 항목과 함께 쓸 앞선 입력의 ID를 모두 선택하세요. '
                             '시작·종료 월은 해당 후보의 인용을 근거로 확인하세요.')
        accepted = select(selection_text,items,instructions,config) if config is not None else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,read_only=True,
                                   ai_updates={},applied_fields={})
        return draft.keep_on_hold(hold('이번 입력은 AI 확인을 통과하지 못했습니다. 바꿀 항목과 수치·단위를 알려주세요.'))
    except (ValueError,OverflowError) as error:
        return draft.keep_on_hold(hold(str(error)))
    state.update(fields=proposed,result=result)
    if accepted:
        state['interpreter'] = 'compatible_llm'
        changes = {item['key']:item['value'] for item in accepted}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=changes,applied_fields=changes,
                                   proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],
                                                   status='accepted',reason='원문의 조건·값·단위를 대조') for item in accepted])
    if (mode=='compare' and peak_source(proposed)=='meter' and 'peak_energy' in proposed
            and set(PEAK_COMPONENTS) & edits.keys() and not {'peak_basis','peak_energy'} & edits.keys()):
        return reply(result['summary'],('peak_basis',),'제빙 조건을 저장했습니다. 지금은 월 계량값을 쓰고 있어요. 어떤 기준으로 다시 계산할까요?')
    return reply(result['summary'],*missing(proposed,result['document']['work']))
