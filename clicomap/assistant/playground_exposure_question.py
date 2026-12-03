"""Bind schoolyard capacity, exposure and measurement inputs to the current dialogue."""

from copy import deepcopy
import re

from clicomap.planning.playground_exposure import (
    CONCENTRATIONS, COUNTS, MINUTES, PAIR, POLLUTANTS, RELOCATE, SAME_DRY, SPECS, missing,
)
from clicomap.reporting.playground_exposure import KIND, build
from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, TAIL
from .source_selection import select


YARD = r'운동장|학교\s*마당'
POLICY = r'표면\s*(?:개선|교체|변경)|다른\s*마감|흙.{0,12}(?:마감|잔디|포장)|방과\s*후|(?:이용|사용)\s*시간\s*제한|이용\s*감소|정문\s*(?:센서|측정)'
DRY_ONLY = r'건조(?:한)?\s*(?:날|일)(?:에)?만|마른\s*날(?:에)?만'
MONITOR = r'(?:센서|측정(?:기|값)).{0,22}정문|정문.{0,12}(?:센서|측정)'
RESET = r'새\s*(?:질문|대화)|처음부터'
SCALAR = r'-?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[영공일이삼사오육칠팔구십백천]+)'
KEEP = (r'(?:전면|전부|아예)\s*(?:이용\s*)?(?:금지|중단|폐쇄)(?:할\s*수는?\s*없|는?\s*(?:어렵|불가|하지\s*않|제외|빼))'
        r'|금지할\s*수는?\s*없|전면\s*이용\s*금지\s*제외')
NAMES = {
    'dry_days':r'건조일\s*(?:이용\s*일수)?|건조한\s*날(?:은|이)?',
    'other_days':r'(?:기타|그\s*외|나머지|비건조)\s*(?:이용일수|이용일|등교일|날|일)?',
    'students':r'(?:일평균\s*)?(?:참여\s*학생\s*수|하루\s*평균\s*(?:참여\s*)?학생(?:이|은)?|학생\s*수)',
    'base_minutes':r'(?:기준|기존)\s*(?:하루\s*)?(?:운동장\s*)?(?:이용시간|활동시간|하루)',
    'restricted_minutes':r'제한\s*후\s*(?:건조일\s*)?(?:하루\s*)?(?:운동장\s*)?(?:이용시간|활동시간|하루)|건조일\s*남는\s*이용시간',
    'min_minutes':r'(?:건조일\s*)?최소\s*(?:하루\s*)?(?:이용시간|활동시간|이용)',
    'dry_base':r'(?:기준|기존)\s*건조일\s*(?:운동장\s*)?농도',
    'other_base':r'(?:기준|기존)\s*(?:기타일|비건조일)\s*(?:운동장\s*)?농도',
    'dry_surface':r'표면\s*개선\s*후\s*건조일\s*(?:운동장\s*)?농도',
    'other_surface':r'표면\s*개선\s*후\s*(?:기타일|비건조일)\s*(?:운동장\s*)?농도',
    'dry_restriction':r'(?:시간\s*)?제한\s*후\s*건조일\s*(?:운동장\s*)?농도',
    'replacement':r'대체\s*(?:장소|활동)(?:\s*활동시간)?\s*농도',
    'yard_sensor':r'운동장\s*(?:센서|측정)(?:\s*(?:평균\s*)?농도)?',
    'gate_sensor':r'(?:학교\s*)?정문\s*(?:센서|측정)(?:\s*(?:평균\s*)?농도)?',
}
FLAGS = {
    'same_dry':(SAME_DRY,r'(?:시간\s*)?제한\s*후\s*건조일\s*농도는?\s*기준과\s*(?:같다고\s*가정|동일하다고\s*가정)'),
    'pair':(PAIR,r'두\s*센서를?\s*같은\s*날[·,ㆍ\s]+시간대[·,ㆍ\s]+입경[·,ㆍ\s]+평균시간(?:으로)?\s*(?:대조|맞춤|확인)'),
    'relocate':(RELOCATE,r'줄인\s*운동장\s*이용시간\s*전부를?\s*대체활동으로\s*(?:이동|옮김|옮겨)'),
}


def _explicit(text,pending):
    items = {}

    def add(key,value,quote,label):
        if key in items and items[key]['value']!=value:
            raise ValueError(label+'을(를) 한 값으로 알려주세요.')
        items[key] = dict(key=key,value=value,quote=quote,label=label)

    for key,(label,unit) in SPECS.items():
        unit_pattern = (r'(?P<time>분|시간)(?:\s*/\s*일)?' if key in MINUTES
                        else r'(?:µ|μ|u)\s*g\s*/\s*m[³3]|마이크로그램\s*/\s*세제곱미터' if key in CONCENTRATIONS
                        else unit)
        expr = rf'(?P<n>{SCALAR})\s*(?:{unit_pattern})'
        matches = list(re.finditer(rf'(?:{NAMES[key]}){ATTACH}{expr}',text,re.I))
        if not matches and pending==(key,) and (match:=re.fullmatch(expr+r'\s*(?:입니다|이요|요)?[.!?]?',text,re.I)):
            matches.append(match)
        for match in matches:
            tail = text[match.end():]
            if re.match(NEG,tail) or re.match(r'\s*(?:이|가)?\s*(?:아니라|말고|대신)',tail):
                continue
            if re.match(TAIL,tail):
                raise ValueError(label+'의 단일 값을 알려주세요.')
            value = number_value(match['n']) * (60 if match.groupdict().get('time')=='시간' else 1)
            add(key,int(value) if key in COUNTS and value.is_integer() else value,match[0],label)
    selections = [match for match in re.finditer(r'PM\s*(?:2\.5|10)(?!\d|\.\d)',text,re.I)
                  if not re.match(r'\s*(?:이|가)?\s*(?:아니라|말고|대신)',text[match.end():])]
    for match in selections:
        add('pollutant',re.sub(r'\s+','',match[0]).upper(),match[0],'적용 입경')
    if match:=re.search(KEEP,text):
        add('keep_open',True,match[0],'전면 이용 금지 제외')
    if match:=re.search(r'전면\s*(?:이용\s*)?금지(?:도|를)?\s*(?:허용|포함)',text):
        if not re.match(r'\s*(?:하지\s*않|하지\s*말)',text[match.end():]):
            add('keep_open',False,match[0],'전면 이용 금지 포함')
    for key,(label,pattern) in FLAGS.items():
        for match in re.finditer(pattern,text):
            negative = re.match(r'\s*(?:(?:하지|으로\s*보지|지)\s*(?:않|말)|취소|제외)',text[match.end():])
            add(key,not bool(negative),match[0]+(negative[0] if negative else ''),label)
    if pending==('pair',) and 'pair' not in items:
        if match:=re.fullmatch(r'(?:네[,\s]*)?(?:모두\s*)?(?:맞아요|맞습니다|동일합니다|같아요|같습니다|예|네)[.!]?',text):
            add('pair',True,match[0],PAIR)
    if pending==('dry_restriction',) and 'same_dry' not in items:
        if match:=re.fullmatch(r'(?:기준과\s*)?(?:같다고|동일하다고)\s*가정(?:해\s*(?:줘|주세요)|할게요)?[.!]?',text):
            add('same_dry',True,match[0],SAME_DRY)
    return items


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = bool(re.search(YARD,text) and re.search(rf'{POLICY}|{DRY_ONLY}',text))
    if not (opening or active):
        return None
    if active and not opening and re.search(r'보일러|항만|선박|실내\s*공기청정|내일.{0,15}농도|굴착|터파기',text):
        return None
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    fields = saved['fields'].copy() if active else {}
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    archive_result(saved)
    state = new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],question=question,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(summary,keys=(),prompt=''):
        if prompt:
            choices = (list(POLLUTANTS) if keys==('pollutant',) else [SAME_DRY] if keys==('dry_restriction',)
                       else [PAIR] if keys==('pair',) else [])
            state['clarification'] = dict(prompt=prompt,choices=choices,reason='같은 평가기간과 활동 범위의 이용량·농도를 확인합니다.')
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return reply('',pending,prompt)

    try:
        code,issue = resolve(text,regions)
        region = next((region['name'] for region in regions if region['code']==code),None)
        region = region if opening or '지역은' in text or code and is_region_reply(text,code,regions) else None
        if issue and '지역은' in text:
            return hold(str(issue))
        reset_site = bool(region and fields.get('region') not in (None,region) or re.search(r'(?:다른|새)\s*운동장',text))
        items = _explicit(text,() if reset_site else pending)
        if region:
            items['region'] = dict(key='region',value=region,quote=text,label='대상 지역')
        mode = fields.get('mode','compare')
        if re.search(MONITOR,text) or {'yard_sensor','gate_sensor','pair'} & items.keys():
            mode = 'monitor'
        elif re.search(DRY_ONLY,text):
            mode = 'dry_rule'
        elif opening or {'dry_surface','other_surface','other_days'} & items.keys() or mode=='monitor' and MINUTES & items.keys():
            mode = 'compare'
        if mode!=fields.get('mode'):
            items['mode'] = dict(key='mode',value=mode,quote=text,label='비교 목적')
        if not items:
            return None
        edits = {key:item['value'] for key,item in items.items()}
        proposed = {} if reset_site else fields.copy()
        if 'pollutant' in edits and proposed.get('pollutant') not in (None,edits['pollutant']):
            for key in {'pair','same_dry',*CONCENTRATIONS}:
                proposed.pop(key,None)
        if edits.get('pair') is not True and {'yard_sensor','gate_sensor'} & edits.keys():
            proposed.pop('pair',None)
        proposed.update(edits,mode=mode)
        accepted = select(text,list(items.values()),'운동장 표면 대안, 건조일 이용시간 대안과 두 센서 대조를 구분해 주세요. '
                          '활동시간은 분, 농도는 µg/m³이며 이번 문장에 명시된 조건만 확인합니다.',config) if config is not None else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 변경 조건을 확인하지 못했습니다. 바꿀 항목과 수치·단위를 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if accepted:
        applied = {item['key']:item['value'] for item in accepted}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=applied,applied_fields=applied,
                                   proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],status='accepted',
                                                   reason='원문 조건 및 단위 대조') for item in accepted])
    return reply(result['summary'],*missing(proposed,result['document']['work']))
