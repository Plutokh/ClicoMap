"""Ground paddy fertilizer scenarios in explicit units and the user's reference choice."""

from copy import deepcopy
import re

from clicomap.planning.rice_ammonia import LABELS, UNITS, valid_input
from clicomap.reporting.rice_ammonia import KIND, REFERENCE_CHOICE, build
from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG, NUM, number_value
from .input_dependencies import merge_inputs
from .region_intake import classify_region
from .source_draft import SourceDraft, add_input, flag_input, numeric_replies
from .source_selection import select
from .provider import ProviderError


RATE_UNIT = r'(?:kg|㎏)\s*-?\s*N\s*/\s*ha'
N_FACTOR = r'(?:NH[₃3]\s*[-–]\s*N|암모니아태\s*질소)\s*(?:배출\s*)?(?:분율|비율|계수)'
AREA = re.compile(rf'(?<![.\d])({NUM})\s*ha(?![A-Za-z/]|당)', re.I)
NAMED_AREA = re.compile(rf'(?:대상\s*)?면적\s*(?:은|는|을|이|가|:)?\s*({NUM})', re.I)
PAIR = re.compile(rf'(?<![.\d])({NUM})\s*(?:{RATE_UNIT})?\s*에서\s*({NUM})\s*{RATE_UNIT}', re.I)
PROFILE = re.compile(r'국내\s*담수\s*논\s*(?:요소\s*)?시험(?:과\s*같은\s*조건을\s*가정해)?(?:\s*(?:계수|값|조건|결과|을))?\s*(?:을|를|대로)?\s*(?:적용|사용|기준|참고|대용)')
PUBLIC_REFERENCE = re.compile(r'공개\s*(?:시험|참고|대용)\s*값\s*(?:으로|로|을|을\s*써서)?\s*(?:계산|적용|사용|써)')
WITHOUT = re.compile(r'(?:현장\s*실측|사용자\s*계수)만|실측만|(?:시험|참고|대용)\s*(?:계수|값|자료)?(?:은|는|을)?\s*(?:제외|빼|쓰지\s*마|적용하지\s*마)')
OTHER = re.compile(r'논(?:이|은)?\s*(?:아니라|아니고)\s*밭|밭작물|요소\s*(?:대신|말고)|'
                   r'황산\s*암모늄|완효성\s*비료|저휘발\s*비료|분할\s*(?:횟수|일정)|'
                   r'(?:깊이|수확량|살포\s*시점|토양\s*pH).{0,12}(?:변경|바꿔|바뀌|유지|제약|달라)', re.I)
RESET = re.compile(r'새\s*질문|처음부터|다른\s*정책')
PADDY = re.compile(r'담수\s*논|논\s*(?:벼|에|의|에서|이|은|과|만|\d)|벼\s*(?:재배|작기)')
AMMONIA = re.compile(r'암모니아|NH[₃3]', re.I)
RATE_REQUEST = re.compile(rf'{RATE_UNIT}|시비량|질소량|질소\s*(?:투입량|살포량|사용량)', re.I)
SIDES = {'before': r'기준|기존|변경\s*전', 'after': r'대안|변경\s*후'}
EDIT = r'\s*(?:은|는|으로|로|을)?\s*(?::|=)?\s*'
DEPENDENTS = {side+'_rate':(side+'_factor',) for side in SIDES}
BARE_AMOUNT = rf'({NUM})\s*({RATE_UNIT}|ha|%)'
BARE = re.compile(rf'\s*{BARE_AMOUNT}\s*(?:요|입니다|이에요|예요)?[.!]?', re.I)
BOUND = re.compile(r'\s*(?:이상|이하|미만|초과|(?:~|∼|–|-|또는|아니면)\s*\d)')


def _values(text, pending):
    choices, issues = {}, {}

    def add(key, value, quote, *, tail=''):
        if BOUND.match(tail):
            flag_input(choices, issues, key, f'{LABELS[key]}에 적용할 값 하나를 알려주세요.')
        elif not valid_input(key, value):
            flag_input(choices, issues, key, f'{LABELS[key]}의 수치와 단위를 확인해 주세요.')
        else:
            add_input(choices, issues, key, value, quote, LABELS[key])

    for match in AREA.finditer(text):
        if not re.match(NEG, text[match.end():]):
            add('area', number_value(match[1]), match[0], tail=text[match.end():])
    for match in NAMED_AREA.finditer(text):
        if not AREA.match(text,match.start(1)):
            flag_input(choices,issues,'area','대상 면적을 ha 단위로 알려주세요.')
    pairs = list(PAIR.finditer(text))
    for match in pairs:
        if not re.match(NEG, text[match.end():]):
            add('before_rate', number_value(match[1]), match[0])
            add('after_rate', number_value(match[2]), match[0], tail=text[match.end():])
    for side, roles in SIDES.items():
        for name, description, unit in (('rate', r'(?:질소\s*)?시비량|질소\s*투입량', RATE_UNIT),
                                         ('factor', N_FACTOR, '%')):
            role = rf'(?:{description}){EDIT}'
            if name == 'rate':
                role = rf'(?:{role})?'
            prefix = rf'(?:{roles}){EDIT}{role}'
            pattern = re.compile(prefix+rf'({NUM})\s*{unit}', re.I)
            key = side+'_'+name
            for match in re.finditer(prefix+rf'({NUM})',text,re.I):
                if any(pair.start() <= match.start(1) < pair.end() for pair in pairs):
                    continue
                typed = pattern.match(text,match.start())
                if not typed:
                    flag_input(choices,issues,key,f'{LABELS[key]} 값을 {UNITS[key]} 단위로 알려주세요.')
                elif not re.match(NEG,text[typed.end():]):
                    add(key,number_value(typed[1]),typed[0],tail=text[typed.end():])
    if len(pending) == 1 and pending[0] in UNITS:
        key = pending[0]
        for match in numeric_replies(BARE_AMOUNT,text):
            unit = 'kg N/ha' if re.fullmatch(RATE_UNIT, match[2], re.I) else match[2].lower()
            if UNITS[key] == unit:
                add(key, number_value(match[1]), match[0])
            elif unit != 'ha':
                flag_input(choices, issues, key, f'{LABELS[key]} 값을 {UNITS[key]} 단위로 알려주세요.')
    if (match := WITHOUT.search(text)):
        add('reference', False, match[0])
    elif (match := PROFILE.search(text) or PUBLIC_REFERENCE.search(text)) and not re.search(r'적용하지|사용하지|계산하지|기준이\s*아니', text[match.start():]):
        add('reference', True, match[0])
    elif 'reference' in pending and re.fullmatch(r'(?:네[,. ]+)?(?:공개\s*)?(?:참고값|시험값|대용값)(?:을|으로)?\s*(?:써|적용해|사용해)\s*(?:줘|주세요|요)?[.!]?',text):
        add('reference', True, text)
    return list(choices.values()), issues


def try_respond(previous, text, regions, *, config=None):
    old = previous or {}
    active = old.get('route') == KIND and not RESET.search(text)
    draft = SourceDraft(old,KIND,active)
    pending = draft.keys
    opening = bool((PADDY.search(text) or PROFILE.search(text)) and AMMONIA.search(text) and RATE_REQUEST.search(text))
    if not opening and not active:
        return None
    code, problem, region_reply = classify_region(text,regions)
    if active and not (opening or region_reply or OTHER.search(text) or NAMED_AREA.search(text) or AREA.search(text)
                       or pending and BARE.fullmatch(text) or re.search(
                           rf'{N_FACTOR}|시비량|참고값|시험값|대용값|담수\s*논|실측만|논.*밭|수확량',text,re.I)):
        return None
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    state = new_state()
    fields = deepcopy(saved['fields']) if active else {}
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(content='',keys=(),prompt='',choices=()):
        if prompt:
            state['clarification'] = dict(prompt=prompt, choices=list(choices), reason='같은 작기·면적에서 시비량별 NH₃-N 분율을 확인합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(content,prompt)))))
        return state

    def hold(prompt, keys=pending):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return draft.keep_on_hold(reply(prompt=prompt,keys=keys))

    try:
        items,issues = _values(text, pending)
        if OTHER.search(text):
            return hold('이 비교는 담수 논에서 같은 요소와 시비 일정을 쓰며 투입량만 바꿉니다. 다른 비료·작물·시비 방법은 두 안의 현장 배출분율과 재배 조건을 따로 확인해 주세요.')
        if problem and (opening or region_reply or '지역' in text):
            prompt = str(problem)
            return draft.wait_for_region(hold(prompt,('region',)),items,issues,prompt)
        if code and (opening or region_reply or '지역' in text):
            items.append(dict(key='region',value=code,quote=text,label='평가 지역'))
        if active and not (items or issues) and not opening:
            if draft.saved:
                return hold(draft.prompt)
            if re.search(r'수확량|수량',text):
                return hold('수확량 조건을 판정하려면 대상 필지의 시비량별 수확량이나 현장과 조건이 일치하는 시험이 필요합니다.')
            return hold('바꿀 값과 단위를 알려주세요. 예를 들어 “대안 시비량 45 kg N/ha” 또는 “대상 면적 20ha”로 입력할 수 있습니다.')
        region = next((row['value'] for row in items if row['key']=='region'),None)
        same_scope = draft.same_region(region,fields.get('region'),scope_reply=region_reply or 'region' in pending and not opening)
        items,issues = draft.combine(items,issues,same_scope=same_scope,dependents=DEPENDENTS)
        if issues:
            return draft.store(hold(' '.join(issues.values()),tuple(issues)),items,issues)
        updates = {row['key']:row['value'] for row in items}
        regional_change = 'region' in updates and fields.get('region') not in (None,updates['region'])
        proposed = merge_inputs({} if regional_change else fields,updates,DEPENDENTS)
        selection_text = draft.with_sources(text,items)
        confirmed = select(selection_text,items,'시비량은 kg N/ha, 면적은 ha, 배출분율은 투입 질소 대비 NH₃-N의 %입니다. 시험의 숫자는 생성하지 마세요.',config) if config is not None and items else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 문장의 값과 단위를 AI가 확인하지 못했습니다. 바꿀 조건만 다시 알려주세요.')
    except (ValueError, OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if confirmed:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문과 단위가 일치') for row in confirmed])
    return reply(result['summary'],**result['document']['pending'])
