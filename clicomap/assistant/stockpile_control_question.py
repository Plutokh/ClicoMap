"""Read site, project cost and activity edits for covered or watered stockpiles."""

from copy import deepcopy
import re

from clicomap.planning.stockpile_control import INTEGERS, SPECS, WET_SCHEDULE, in_pohang, missing, wet_schedule
from clicomap.reporting.stockpile_control import KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, TAIL
from .source_draft import SourceDraft, add_input, numeric_replies
from .source_selection import select


UNITS = {'년':r'년','%':r'%|퍼센트','원':r'원(?!\s*/)',
         'kg/년':r'kg\s*/\s*년','회/년':r'회(?:\s*/\s*년)?(?!\s*/)',
         '원/년':r'원(?:\s*/\s*년)?(?!\s*/)','원/회':r'원(?:\s*/\s*회)?(?!\s*/)',
         '원/m³':r'원\s*/\s*(?:m[³3]|㎥)','m³/회':r'(?:m[³3]|㎥)(?:\s*/\s*회)?(?!\s*/)',
         'm²':r'm[²2]|㎡','g/m²/년':r'g\s*/\s*(?:m[²2]|㎡)\s*/\s*년'}
DRY = r'건조기|건기|비가\s*적은\s*(?:달|기간)'
WET = r'다우기|우기|비(?:가)?\s*(?:자주\s*)?(?:오는|잦은|많은)\s*(?:달|기간)'
REDUCED = r'감회\s*후|줄인\s*뒤|새\s*일정(?:의|에서)?'
ALIASES = {
    'years':r'평가\s*기간|비교\s*기간|기간',
    'area':r'먼지\s*노출\s*면적|실제\s*노출\s*면적|야적장\s*먼지\s*면적',
    'dry_passes':rf'(?:{DRY})(?:의)?\s*(?:연간\s*)?살수\s*(?:횟수)?',
    'wet_passes':rf'(?:{WET})(?:의)?\s*(?:연간\s*)?살수\s*(?:횟수)?',
    'wet_cut':rf'(?:{WET})\s*살수\s*(?:감회|감축)율',
    'wet_target':rf'(?:감회\s*후\s*(?:{WET})|(?:{WET})(?:의)?\s*감회\s*후)\s*(?:연간\s*)?살수\s*(?:횟수)?',
    'reduced_effect':rf'(?:{REDUCED})\s*(?:(?:{WET})\s*)?(?:살수\s*)?(?:PM\s*10\s*)?저감률',
    'operation':r'회당\s*(?:차량\s*[·ㆍ+및과와]\s*인력비|운영비)',
    'water_price':r'(?:용수|물)\s*(?:이용\s*)?단가',
    'runoff_share':r'(?:살수량\s*중\s*)?배수\s*처리\s*(?:비율|분율)',
    'runoff_price':r'(?:배수|폐수)\s*처리\s*단가',
}
CHOICES = {
    'city_water':'포항시 전용공업용 상수도 2026년 10월 단가 적용',
    'city_sewer':'포항시 전용공업용 공공하수도 2026년 단가 적용',
}
SITE = r'야적|적치'
CARGO = r'고철|철\s*스크랩'
PORT = r'항만|항구|포항항|부두|터미널'
RESET = r'새\s*(?:대화|질문)|처음부터|별개의\s*(?:사례|정책)'
SITE_CHANGE = r'다른\s*(?:야적장|적치장|터미널|부두)|(?:야적장|적치장)을?\s*(?:바꿔|옮겨)'
MULTIPLE = r'(?:항만|포항항|포항시)\s*전체|모든\s*(?:야적장|적치장)|야적장\s*(?:여러|두|세|[2-9])\s*곳'
SCOPE = r'(?:한|1)\s*곳|단일\s*(?:야적장|적치장)|한\s*야적장'
RELEVANT = r'야적|적치|살수|덮개|강수|건조기|다우기|배수|공업용|노출면적|저감률|평가기간'
EVIDENCE = r'어떤\s*자료가\s*우선|자료\s*우선|관측.{0,24}(?:배출량|우선)|강수일수|기후\s*평년'
STEPS = r'계산\s*(?:순서|과정)|(?:차이|조건).{0,30}(?:반영|들어가).{0,10}순서'
WET_WORK = rf'(?:{WET})(?:의|에는|에|는)?\s*(?:연간\s*)?살수\s*(?:횟수)?\s*(?:를|는|을|은)?\s*'
COUNT = r'회(?:\s*/\s*년)?(?!\s*/)'
AFTER_COUNT = re.compile(rf'{WET_WORK}(?:(?P<before>{NUM})\s*{COUNT}\s*(?:에서|부터)\s*)?'
                         rf'(?P<after>{NUM})\s*{COUNT}\s*(?:으로|로)\s*(?:줄|낮|감회)')
CUT_SHARE = re.compile(rf'{WET_WORK}(?P<share>{NUM})\s*(?:%|퍼센트)\s*(?:만큼\s*)?(?:줄|낮|감회)')


def wet_halving(text):
    match = re.search(rf'(?:{WET}).{{0,32}}살수.{{0,20}}절반(?:으로)?\s*(?:줄|감|낮|만)',text)
    return match if match and not re.match(r'(?:이지|회하지|추지|지)\s*않',text[match.end():]) else None


def wet_edits(text):
    """Ground a proposed wet-season schedule separately from the control effect."""
    edits = []
    for pattern,key,group in ((AFTER_COUNT,'wet_target','after'),(CUT_SHARE,'wet_cut','share')):
        for match in pattern.finditer(text):
            if re.match(r'(?:이지|하지|추지|지)\s*(?:않|말)',text[match.end():]):
                continue
            edits.append((key,number_value(match[group]),match[0]))
            if key=='wet_target' and match['before'] is not None:
                edits.append(('wet_passes',number_value(match['before']),match[0]))
    if match:=wet_halving(text):
        edits.append(('wet_cut',50,match[0]))
    return edits


def _items(text,pending):
    rows = {}
    issues = {}

    def add(key,value,quote,label=None):
        add_input(rows,issues,key,value,quote,label or SPECS[key][0])

    for key,value,quote in wet_edits(text):
        add(key,int(value) if key in INTEGERS and float(value).is_integer() else value,quote)
    reduced_phrase = rf'(?:{REDUCED})\s*'
    for key,(name,unit) in SPECS.items():
        pattern = ALIASES.get(key,re.escape(name).replace(r'\ ',r'\s*'))
        expr = rf'(?P<value>{MONEY_NUM if unit.startswith("원") else NUM})\s*(?:{UNITS[unit]})'
        matches = list(re.finditer(rf'(?:{pattern}){ATTACH}{expr}',text,re.I))
        if not matches and pending==(key,):
            matches = numeric_replies(expr,text)
        if not matches and re.search(rf'(?:{pattern}){ATTACH}[+-]?\d',text,re.I):
            issues[key] = f'{name}의 값을 {unit} 단위로 알려주세요.'
        for match in matches:
            if re.match(NEG,text[match.end():]) or key=='wet_effect' and re.search(reduced_phrase+'$',text[:match.start()]):
                continue
            if key=='wet_passes' and (re.search(reduced_phrase+'$',text[:match.start()]) or
                                     re.search(r'(?:감회\s*후|줄인\s*뒤)',match[0])):
                continue
            if key=='wet_passes' and match[0] in rows.get('wet_target',{}).get('quote',''):
                continue
            if key=='years' and re.match(rf'\s*{NUM}\s*(?:개월|일)',text[match.end():]):
                issues[key] = '평가기간을 연 단위로 확인해 주세요. 개월·일이 포함된 기간은 별도 비교가 필요합니다.'
                continue
            if re.match(TAIL,text[match.end():]):
                issues[key] = name+'을 한 값으로 알려주세요.'
                continue
            value = number_value(match['value'])
            add(key,int(value) if key in INTEGERS and value.is_integer() else value,match[0])
    if 'years' not in rows:
        periods = list(re.finditer(rf'(?P<value>{NUM})\s*년\s*(?:간|동안|총\s*사업비|으로\s*(?:바꿔|변경))',text))
        if len(periods)==1:
            match = periods[0]
            add('years',number_value(match['value']),match[0])
        elif periods:
            issues['years'] = '두 대안에 공통으로 적용할 평가기간을 하나로 알려주세요.'
    if match:=re.search(r'배수\s*처리\s*(?:비(?:용)?|요금)(?!\s*율).{0,18}?(?P<action>넣|포함|반영|빼|제외)',text):
        add('runoff',match['action'] not in ('빼','제외'),match[0],'배수처리비 포함 여부')
    for key,phrase in CHOICES.items():
        if match:=re.search(re.escape(phrase),text):
            negated = re.match(r'\s*(?:하지\s*말|안\s*함|제외|하지\s*않)',text[match.end():])
            add(key,not bool(negated),match[0]+(negated[0] if negated else ''),phrase)
    if any(key in rows for key in ('runoff_share','runoff_price','city_sewer')) and 'runoff' not in rows:
        affirm = next(rows[key] for key in ('runoff_share','runoff_price','city_sewer') if key in rows)
        if affirm['value'] is not False:
            add('runoff',True,affirm['quote'],'배수처리비 포함 여부')
    return list(rows.values()),issues


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = all(re.search(pattern,text,re.I) for pattern in (SITE,CARGO,PORT,r'덮|살수|비산\s*먼지|PM10'))
    if not (opening or active):
        return None
    if active and not opening and re.search(r'보일러|육상전력|지게차|연마\s*작업|내일.{0,12}농도',text):
        return None
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    fields = deepcopy(saved['fields']) if active else {}
    draft = SourceDraft(old,KIND,active)
    pending = draft.keys
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    archive_result(saved)
    state = new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(content,keys=(),prompt=''):
        if prompt:
            choices = []
            for price,choice in (('water_price','city_water'),('runoff_price','city_sewer')):
                if price in keys and in_pohang(state['fields']):
                    choices.append(CHOICES[choice])
            state['clarification'] = dict(prompt=prompt,choices=choices,reason='같은 야적장과 기간의 비용·직접 배출을 맞춥니다.')
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(content,prompt)))))
        return state

    def hold(message,keys=pending):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return reply('',keys,message)

    try:
        items,issues = _items(text,pending)
        region,issue = resolve(text,regions)
        region_reply = region and is_region_reply(text,region,regions)
        pohang = re.search(r'(?<![가-힣])포항(?:시|(?:신|구)?항)',text)
        if region and (opening or region_reply or '지역은' in text):
            name = next(row['name'] for row in regions if row['code']==region)
            items.append(dict(key='region',value=name,quote=text,label='대상 지역'))
        elif (opening or re.fullmatch(r'(?:지역은\s*)?(?:경북\s*)?포항시?(?:입니다|요)?[.\s]*',text)) and pohang:
            if not in_pohang(fields):
                items.append(dict(key='region',value='포항시',quote=pohang[0],label='대상 지역'))
        elif issue and '지역은' in text:
            return draft.keep_on_hold(hold(str(issue)))
        if match:=re.search(MULTIPLE,text):
            items.append(dict(key='scope_pending',value=True,quote=match[0],label='여러 야적장 범위'))
        elif match:=re.search(SCOPE,text):
            items.append(dict(key='scope_pending',value=False,quote=match[0],label='한 야적장 범위'))
        if match:=re.search(SITE_CHANGE,text):
            items.append(dict(key='new_site',value=True,quote=match[0],label='야적장 변경'))
        mode = 'evidence' if re.search(EVIDENCE,text) else 'steps' if re.search(STEPS,text) else 'compare'
        if mode!=fields.get('mode') and (items or issues or opening or mode!='compare'):
            items.append(dict(key='mode',value=mode,quote=text,label='야적장 검토 항목'))
        if not (items or issues):
            if re.search(RELEVANT,text):
                return draft.keep_on_hold(hold(draft.prompt if draft.saved else '바꾸려는 야적장 조건과 수치·단위를 함께 알려주세요.'))
            return None
        changes = {item['key']:item['value'] for item in items}
        def scope_changed(updates, region):
            return (updates.get('new_site') or updates.get('scope_pending') and not fields.get('scope_pending')
                    or 'region' in updates and region not in (None,updates['region'])
                    and not (region=='포항시' and in_pohang(updates)))

        same_scope = not scope_changed(changes,draft.prior_value('region',fields.get('region'))) and mode==draft.saved.get('mode',mode)
        items,issues = draft.combine(items,issues,same_scope=same_scope)
        if issues:
            return draft.store(hold(' '.join(issues.values()),tuple(issues)),items,issues,mode=mode)
        selection_text = draft.with_sources(text,items)
        changes = {item['key']:item['value'] for item in items}
        if scope_changed(changes,fields.get('region')):
            fields = {'region':fields['region']} if 'region' in fields else {}
        changes.pop('new_site',None)
        supplied_schedule = [key for key in WET_SCHEDULE if key in changes]
        before_schedule = wet_schedule(fields)
        if len(supplied_schedule)==1:
            fields.pop(next(key for key in WET_SCHEDULE if key!=supplied_schedule[0]),None)
        proposed = {'mode':'compare',**fields,**changes}
        if proposed.get('scope_pending'):
            proposed = {k:v for k,v in proposed.items() if k in ('mode','region','scope_pending')}
        if not in_pohang(proposed) and any(changes.get(key) for key in CHOICES):
            return draft.keep_on_hold(hold('포항시 공시 요금입니다. 대상 야적장의 지역과 실제 급수·배수 단가를 알려주세요.'))
        revised = (('dry_effect',fields.get('dry_passes'),proposed.get('dry_passes')),
                   ('wet_effect',fields.get('wet_passes'),proposed.get('wet_passes')),
                   ('reduced_effect',before_schedule,wet_schedule(proposed)))
        removed = []
        for key,before,after in revised:
            if before is not None and before!=after and key not in changes and key in proposed:
                proposed.pop(key)
                removed.append(SPECS[key][0])
        confirmed = select(selection_text,items,'한 고철 야적장의 덮개와 살수 대안입니다. 배수처리비 포함과 배수처리 비율은 별개입니다. '
                           '다우기 기준 횟수, 감회 후 횟수, 감회율과 배출 저감률을 구분하세요.',config) if config is not None else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return draft.keep_on_hold(hold('이번 조건을 AI가 확인하지 못했습니다. 바꾸려는 야적장 조건과 단위를 알려주세요.'))
    except (ValueError,OverflowError) as error:
        return draft.keep_on_hold(hold(str(error)))
    state.update(fields=proposed,result=result)
    if confirmed:
        updates = {item['key']:item['value'] for item in confirmed}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
                                   proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],
                                                   status='accepted',reason='원문의 조건·값·단위를 대조') for item in confirmed])
    if proposed.get('scope_pending'):
        return reply(result['summary'],('scope_pending',),'먼저 계산할 한 야적장이나 동일한 관리 범위를 알려주세요.')
    content = result['summary']
    if removed:
        content += '\n\n살수 횟수가 바뀌어 이전 '+', '.join(removed)+'은 보류했습니다.'
    return reply(content,*missing(proposed,result['document']['work'])) if proposed['mode']=='compare' else reply(content)
