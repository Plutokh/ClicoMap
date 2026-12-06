"""Ground the two operating conditions and the evidence for their emissions."""

from copy import deepcopy
import re

from clicomap.reporting.industrial_load import KIND, LABELS, MODE, build, next_input, period_conflict, same_window, valid_input

from .conversation_state import archive_result, result_revision
from .extraction_grounding import ALIASES, NEG, NUM, number_value
from .input_dependencies import merge_inputs
from .provider import ProviderError
from .region_intake import classify_region
from .source_draft import SourceDraft, add_input, flag_input, numeric_replies
from .source_selection import select


LOAD = r'(?:생산\s*)?(?:가동률|부하율|조업률)'
EFF = r'(?:방지시설(?:의)?\s*)?(?:질량\s*)?(?:제거율|포집률|저감\s*효율|방지\s*효율)'
UNCONTROLLED_SPECIES = '|'.join(ALIASES.values())
MASS = (rf'(?:무처리\s*(?:배출(?:량)?|(?:{UNCONTROLLED_SPECIES})(?:\s*배출량)?)'
        rf'|(?:{UNCONTROLLED_SPECIES})\s*무처리(?:\s*배출량)?'
        r'|방지시설\s*(?:전단|유입)(?:의)?\s*(?:배출량|질량|유입량))')
ELEMENTS = {'load':LOAD, 'eff':EFF, 'mass':MASS}
FACILITY = re.compile(r'사업장|산단|공장|제조\s*시설|소각시설|발전소')
CONTROL = re.compile(r'방지\s*시설|방지\s*장치|집진기|집진\s*(?:시설|장치)|저감\s*시설|\bRTO\b|\bSCR\b',re.I)
CONTROL_UPTIME = re.compile(r'(?:방지\s*시설|방지\s*장치|집진기|저감\s*시설)(?:의)?\s*'+LOAD)
RESET = re.compile(r'새\s*질문|처음부터|새로운\s*사업장|다른\s*사업장')
BEFORE = r'기준|기존|회복\s*전|변경\s*전|증산\s*전'
AFTER = r'변경\s*후|변경|대안|신규|회복\s*후|증산\s*후|가동률을\s*높인\s*후'
ATTACH = r'\s*(?:(?:의|은|는|이|가|을|를|:|=)\s*)?'
UNITS = {'load':r'%|퍼센트', 'eff':r'%|퍼센트', 'mass':r'kg|㎏|톤|t(?![A-Za-z])'}
PERIOD_TAGS = {'연간':'annual','년':'annual','월간':'monthly','월':'monthly'}
POSITIVE_SAME = re.compile(r'같은\s*(?:길이의\s*)?기간|동일한\s*(?:길이의\s*)?기간|기간(?:은|이|도)?\s*(?:같|동일)|각각\s*(?:연간|1\s*년)|(?:둘\s*다|양쪽\s*모두)\s*연간')
NOT_SAME = re.compile(r'기간.{0,8}(?:같지\s*않|다르|동일하지)|같은\s*(?:길이의\s*)?기간.{0,6}(?:아니|아닌|아닙|말고)')
PROPORTIONAL = re.compile(rf'(?:{LOAD})(?:에|과|와|대로)?\s*(?:{MASS})(?:이|가|은|는)?\s*(?:직접\s*)?비례|'
                          rf'(?:{MASS})(?:은|는|이|가)?\s*(?:{LOAD})(?:에|과|와|대로)?\s*(?:직접\s*)?비례')
NEGATED = re.compile(r'\s*(?:하지\s*않|가정하지|하는\s*건\s*아니|는\s*건\s*아니|하지\s*말|는\s*아니|관계는\s*없)')
BARE_VALUE = rf'(?P<value>{NUM})\s*(?P<unit>%|퍼센트|kg|㎏|톤|t)'
BARE = re.compile(rf'\s*{BARE_VALUE}(?:\s*(?:입니다|이에요|예요|이요|요|로))?[.!]?\s*',re.I)
BOUND = re.compile(r'\s*(?:이상|이하|미만|초과|(?:~|∼|–|-|또는|혹은|이나|에서|부터|와|과|및)\s*\d)')
ALTERNATIVE_RATE = re.compile(rf'\s*(?:와|과|및|또는|혹은)\s*(?P<amount>{NUM})\s*(?:%|퍼센트)')
RELATIVE_CHANGE = re.compile(r'\s*(?:p\b|포인트|증가|감소|낮|높|늘|줄)', re.I)
AFFIRM = re.compile(r'\s*(?:네|예|맞아요|그렇게\s*해\s*주세요)[.!]?\s*')
PERIOD_REPLY = re.compile(r'\s*(연간|월간)(?:\s*(?:입니다|이에요|예요|이요|으로요|요))?[.!]?\s*')


def _dependencies(fields):
    dependents = {}
    if 'species' in fields:
        dependents['species'] = ('eff_before','eff_after','mass_before','mass_after',
                                 'mass_before_period','mass_after_period','proportional')
    for side in ('before','after'):
        mass, period, load = f'mass_{side}',f'mass_{side}_period',f'load_{side}'
        dependents[mass] = (period,)
        if load in fields:
            dependents[load] = (f'eff_{side}',mass,period)
    return dependents


def explicit_inputs(text):
    return BARE.fullmatch(text) or any(re.search(rf'{word}{ATTACH}(?:(?:연간|월간)\s*)?{NUM}', text) for word in ELEMENTS.values())


def _quantity(match, part):
    value, unit = number_value(match[part]), match.groupdict().get(part+'_unit')
    return value*1000 if unit and unit.lower() in ('톤','t') else value


def _inputs(text, pending):
    candidates, issues = {}, {}
    alternatives = {}

    def put(key,value,quote,label=None):
        if key in LABELS and not valid_input(key,value):
            flag_input(candidates,issues,key,LABELS[key][0]+'의 값과 단위를 확인해 주세요.')
        else:
            add_input(candidates,issues,key,value,quote,label or LABELS[key][0])

    def ambiguous(key):
        flag_input(candidates,issues,key,LABELS[key][0]+'에 적용할 값 하나를 알려주세요.')

    def put_quantity(kind, side, match):
        key = kind+'_'+side
        put(key,_quantity(match,side),match[0])
        if kind=='mass':
            period = key+'_period'
            periods = {PERIOD_TAGS[value] for key in (side+'_period',side+'_denominator') if (value:=match[key])}
            if len(periods)>1:
                flag_input(candidates,issues,period,LABELS[key][0]+'의 집계 기간을 연간 또는 월간으로 알려주세요.')
            elif periods:
                put(period,periods.pop(),match[0],LABELS[key][0]+' 집계 기간')

    species = [(key,match[0]) for key, pattern in {**ALIASES,'TSP':r'총\s*먼지|\bTSP\b'}.items()
               if (match:=re.search(pattern,text,re.I)) and not re.match(NEG,text[match.end():])]
    if len(species)>1:
        flag_input(candidates,issues,'species','같은 단위로 비교할 오염물질을 하나 알려주세요.')
    elif species:
        put('species',*species[0],'대상 물질')
    for kind, word in ELEMENTS.items():
        unit = UNITS[kind]
        patterns = {side:rf'(?P<{side}>{NUM})\s*(?P<{side}_unit>{unit})' for side in ('before','after')}
        if kind=='mass':
            patterns = {side:rf'(?:(?P<{side}_period>연간|월간)\s*)?'+pattern+
                        rf'(?:\s*/\s*(?P<{side}_denominator>년|월))?(?!\s*/)' for side,pattern in patterns.items()}
        first = patterns['before']+('?' if kind!='mass' else '')
        pair = re.compile(rf'{word}{ATTACH}{first}\s*(?:에서|→|->|대비)\s*{patterns["after"]}',re.I)
        for match in pair.finditer(text):
            put_quantity(kind,'before',match)
            if re.match(NEG,text[match.end():]) or BOUND.match(text[match.end():]):
                ambiguous(kind+'_after')
            else:
                put_quantity(kind,'after',match)
        prefix = rf'{word}{ATTACH}(?:{BEFORE}){ATTACH}'
        if kind == 'mass':
            prefix = rf'(?:{prefix}|(?:{BEFORE}){ATTACH}{word}{ATTACH})'
        paired = re.compile(rf'{prefix}{first}\s*[,，]\s*(?:{AFTER}){ATTACH}{patterns["after"]}', re.I)
        for match in paired.finditer(text):
            put_quantity(kind, 'before', match)
            if re.match(NEG, text[match.end():]) or BOUND.match(text[match.end():]):
                ambiguous(kind+'_after')
            else:
                put_quantity(kind, 'after', match)
        for side, role in (('before',BEFORE),('after',AFTER)):
            key = kind+'_'+side
            prefix = rf'(?:{role}){ATTACH}{word}{ATTACH}'
            role_value = re.compile(prefix+patterns[side],re.I)
            for match in re.finditer(prefix+rf'(?:(?:연간|월간)\s*)?{NUM}',text,re.I):
                if not role_value.match(text,match.start()):
                    flag_input(candidates,issues,key,f'{LABELS[key][0]} 값을 {LABELS[key][1]} 단위로 알려주세요.')
            for match in role_value.finditer(text):
                tail = text[match.end():]
                if kind in ('load','eff') and (alternate := ALTERNATIVE_RATE.match(tail)):
                    values = (_quantity(match, side), number_value(alternate['amount']))
                    if not BOUND.match(tail[alternate.end():]) and not re.match(NEG,tail[alternate.end():]):
                        if all(valid_input(key, value) for value in values) and values[0] != values[1]:
                            alternatives[key] = [dict(key=key, value=value, label=LABELS[key][0],
                                                      quote=text[match.start():match.end()+alternate.end()])
                                                 for value in values]
                    ambiguous(key)
                elif re.match(NEG,tail) or BOUND.match(tail) or kind!='mass' and RELATIVE_CHANGE.match(tail):
                    ambiguous(key)
                else:
                    put_quantity(kind,side,match)
    if both:=re.search(rf'(?:두\s*조건|양쪽|전후|둘\s*다){ATTACH}{EFF}{ATTACH}(?:둘\s*다\s*|모두\s*)?(?P<value>{NUM})\s*(?:%|퍼센트)',text):
        if not re.match(NEG,text[both.end():]) and not BOUND.match(text[both.end():]):
            for side in ('before','after'):
                put('eff_'+side,number_value(both['value']),both[0])
    if len(pending)==1 and pending[0] in LABELS:
        key = pending[0]
        for match in numeric_replies(BARE_VALUE,text):
            value, unit = number_value(match['value']), match['unit']
            if (unit in ('%','퍼센트')) != (LABELS[key][1]=='%'):
                flag_input(candidates,issues,key,f'{LABELS[key][0]} 값을 {LABELS[key][1]} 단위로 알려주세요.')
            else:
                put(key,value*(1000 if unit.lower() in ('톤','t') else 1),match[0])
    if len(pending)==1 and pending[0] in ('mass_before_period','mass_after_period'):
        for match in numeric_replies(r'(연간|월간)(?:으로)?',text):
            put(pending[0],PERIOD_TAGS[match[1]],match[0],LABELS[pending[0].removesuffix('_period')][0]+' 집계 기간')
    for side, role in (('before',BEFORE),('after',AFTER)):
        for match in re.finditer(rf'(?:{role}){ATTACH}{MASS}(?:의)?\s*(?:집계\s*)?기간{ATTACH}(연간|월간)',text,re.I):
            if not re.match(NEG,text[match.end():]):
                put('mass_'+side+'_period',PERIOD_TAGS[match[1]],match[0],LABELS['mass_'+side][0]+' 집계 기간')
    if match:=NOT_SAME.search(text):
        put('same_period',False,match[0],'비교기간 불일치')
    elif match:=POSITIVE_SAME.search(text) or (AFFIRM.fullmatch(text) if pending==('same_period',) else None):
        if not re.search(r'인가요|어떨까요|인지',text[match.end():match.end()+6]):
            put('same_period',True,match[0],'같은 길이의 기간으로 비교')
    if match:=PROPORTIONAL.search(text):
        tail = text[match.end():]
        if NEGATED.match(tail) or re.match(NEG,tail) or re.match(r'\s*한다고\s*가정하지',tail):
            put('proportional',False,match[0],'무처리 배출 비례 가정 제외')
        elif re.match(r'\s*(?:한다고|한다고\s*가정|하는\s*것으로|하면|해요|합니다|로\s*가정|라고\s*가정|하는\s*가정|조건으로)',tail):
            put('proportional',True,match[0],'무처리 배출이 가동률에 비례한다는 사용자 가정')
    for key in ('mass_before','mass_after'):
        if key in issues:
            candidates.pop(key+'_period',None)
            issues.pop(key+'_period',None)
    return list(candidates.values()),issues,alternatives


def _pending(fields, work):
    for keys in (('load_before','load_after'), ('species',), ('eff_before','eff_after')):
        missing = [key for key in keys if key not in fields]
        if missing:
            return missing
    if period_conflict(fields):
        return ['mass_before','mass_after']
    if not same_window(fields):
        return ['same_period']
    return [key for key in ('mass_before','mass_after') if key not in fields] if 'mass_basis' not in work else []


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    fresh = bool(RESET.search(text))
    active = old.get('route')==KIND and old.get('fields',{}).get('mode')==MODE and not fresh
    draft = SourceDraft(old,KIND,active)
    held = draft.keys
    selected = draft.choose_value(text)
    control_scope = CONTROL.search(text) or re.search(MASS, text, re.I) and re.search(EFF, text)
    opening = FACILITY.search(text) and control_scope and re.search(rf'{LOAD}{ATTACH}{NUM}',text)
    if not (opening or active):
        return None
    code, region_issue, region_only = classify_region(text,regions)
    if not (opening or active and (any(re.search(value,text) for value in ELEMENTS.values()) or BARE.fullmatch(text)
                                   or POSITIVE_SAME.search(text) or NOT_SAME.search(text) or PROPORTIONAL.search(text)
                                   or AFFIRM.fullmatch(text) or held and PERIOD_REPLY.fullmatch(text)
                                   or any(re.search(pattern,text,re.I) for pattern in ALIASES.values()) or region_only or selected)):
        return None
    if re.search(r'mg\s*/\s*(?:[NS]?m[³3]|[NS]?㎥)|(?:차량|항만|도로 먼지|보일러)\s*(?:와|과|등과)\s*(?:함께|비교)|건강\s*편익',text,re.I):
        return None

    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    fields = deepcopy(saved['fields']) if active else dict(mode=MODE)
    state = new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],
                 question=((saved['question']+'\n' if active else '')+text)[-4000:],
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(summary,prompt=None,pending=()):
        if prompt:
            state['clarification'] = dict(prompt=prompt, choices=[],reason='가동률과 제거 성능, 배출량의 조건을 각각 확인합니다.')
            if pending:
                state['pending_recheck'] = dict(keys=list(pending),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt, keys=held, *, summary=''):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return draft.keep_on_hold(reply(summary,prompt,keys))

    try:
        if CONTROL_UPTIME.search(text):
            raise ValueError('공정 가동률과 방지시설이 실제로 작동한 시간 비중을 구분해 주세요. 이번 비교에는 기준·변경 공정 가동률을 입력합니다.')
        candidates,issues,alternatives = _inputs(text,held)
        if selected:
            candidates.append(selected)
        if region_issue:
            prompt = str(region_issue)
            return draft.wait_for_region(hold(prompt,('region',)),candidates,issues,prompt)
        if code:
            name = next(row['name'] for row in regions if row['code']==code)
            candidates.append(dict(key='region',value=dict(code=code,name=name),quote=text,label='지역'))
        if draft.saved and not (candidates or issues):
            return hold(draft.prompt)
        region = next((item['value'] for item in candidates if item['key']=='region'),None)
        same_scope = draft.same_region(region,fields.get('region'),scope_reply=region_only or 'region' in held and not opening)
        draft_values = {item['key']:item['value'] for item in draft.saved.get('items',())}
        revised_conflicts = set(issues)
        candidates,issues = draft.combine(candidates,issues,same_scope=same_scope,dependents=_dependencies({**fields,**draft_values}))
        if issues:
            prior_options = draft.saved.get('alternatives',{}) if same_scope else {}
            options = {key: choices for key, choices in prior_options.items() if key in issues and key not in revised_conflicts}
            options.update({key: choices for key, choices in alternatives.items() if key in issues})
            waiting = hold(' '.join(issues.values()),tuple(issues))
            if len(issues)==1 and (offered:=options.get(next(iter(issues)))):
                waiting['clarification']['choices'] = [f"{row['label']} {row['value']:g}%" for row in offered]
            return draft.store(waiting,candidates,issues,alternatives=options)
        updates = {item['key']:item['value'] for item in candidates}
        if active and not updates and (re.search(LOAD,text) or re.search(EFF,text) or re.search(MASS,text) or BARE.fullmatch(text)):
            raise ValueError('어느 조건에 적용할 값인지 기준·변경을 붙여 알려주세요. 예를 들어 변경 제거율 85%입니다. 배출량은 같은 기간의 kg 또는 톤 합계를 입력해 주세요.')
        kept = fields.copy()
        if 'region' in updates and 'region' in fields and updates['region']!=fields['region']:
            kept = dict(mode=MODE)
        proposed = merge_inputs(kept,updates,_dependencies(kept))
        measured = {'mass_before','mass_after'}
        if (measured<=proposed.keys() and 'proportional' not in updates
                and any(key in updates and updates[key]!=kept.get(key) for key in measured)):
            proposed.pop('proportional',None)
        selection_text = draft.with_sources(text,candidates)
        confirmed = select(selection_text,candidates,'공장 가동률, 방지시설의 질량 제거율, 방지시설 전단의 무처리 배출량을 구분하세요. '
                           '기준·변경 상태와 동일 기간 및 사용자 가정의 원문만 확인하세요.',config) if config and candidates else []
        result = build(proposed,state['question'])
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력의 AI 확인에 실패했습니다. 바꿀 값과 단위를 다시 알려주세요.',summary='기존 조건을 유지했습니다.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if confirmed:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
                                  proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                  reason='원문에서 단계, 항목과 단위를 확인함') for row in confirmed])
    work = result['document']['work']
    return reply(result['summary'],next_input(proposed,work),_pending(proposed,work))
