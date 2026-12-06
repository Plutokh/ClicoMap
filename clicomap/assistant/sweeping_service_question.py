"""Interpret sweeping operations and keep source-grounded changes in the current plan."""

from copy import deepcopy
import re

from clicomap.planning.sweeping_service import MATCHED, SPECS, STRIPS, WINDOWS, missing
from clicomap.reporting.sweeping_service import KIND, build

from .construction_dust_question import WINDOW, _window
from .conversation_state import archive_result, result_revision
from .extraction_grounding import FOLLOWUP_CLAUSE, MONEY_NUM, NEG, VALUE_ATTACHMENT, number_value
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select


SCHOOL = r'학교\s*(?:우선\s*)?안'
MARKET = r'상업(?:가로)?\s*(?:우선\s*)?안'
ATTACH = VALUE_ATTACHMENT
SCALAR = r'-?\d+(?:,\d{3})*(?:\.\d+)?'
NUMERIC = r'(?:(?:\d+(?:,\d{3})*(?:\.\d+)?)|(?:[영공일이삼사오육칠팔구십백]+))'
RANGE = r'\s*(?:이상|이하|미만|초과|(?:~|∼|에서|부터|또는)\s*\d)'
CONCENTRATION = r'(?:[µμu]g\s*/\s*m[³3]|㎍\s*/\s*㎥|마이크로그램\s*/\s*세제곱미터)'
WEEK_PAIR = rf'(?:평일\s*|주(?:당|간)?\s*)?(?P<before>{NUMERIC})\s*일\s*(?:대신|에서|→|->)\s*(?:주(?:당|간)?\s*)?(?P<after>{NUMERIC})\s*일'
REVISED_WEEK = (rf'{FOLLOWUP_CLAUSE}(?:바뀐\s*(?:건|조건|(?:운행\s*)?일정)|(?:변경|조정)(?:된)?\s*(?:후|조건|(?:운행\s*)?일정)'
                r'|줄이는\s*안|대안)(?:은|는|만)?\s*주(?:당|간)?')
DAILY_COST_REPLY = (rf'{FOLLOWUP_CLAUSE}하루(?:에|당)\s*(?P<number>{MONEY_NUM})\s*원'
                    r'(?=\s*(?:(?:이|가)\s*)?(?:들|든다면|이면|이라면|으로|로))')
RESET = r'새\s*(?:질문|대화)|처음부터|별개\s*사업'
SWEEPING = r'노면\s*청소|도로\s*청소|청소\s*(?:장비|차)'
RUSH = r'(?:아침\s*)?출근\s*시간(?:대)?(?:에는|은|을)?\s*(?:운행할\s*수\s*없|운행\s*금지|피하|제외|못\s*다니)'
VEHICLE = r'(?:(?:노면|도로)\s*)?청소\s*(?:장비|차(?:량)?)'
PAIR = r'동일\s*구간\s*[·,、/]\s*차로\s*[·,、/]\s*속도\s*[·,、/]\s*기상\s*[·,、/]\s*평균시간\s*조건\s*확인|같은\s*구간\s*같은\s*차로\s*같은\s*속도와\s*기상\s*같은\s*평균시간'
YES = r'(?:네|예|맞아요|같아요|동일해요|맞습니다|동일합니다)[.!]?'
NO = r'(?:아니요|아닙니다|달라요|같지 않아요|달랐어요)[.!]?'
ALTERNATIVES = {'routes':r'학교\s*주변.*상업\s*가로|상업\s*가로.*학교\s*주변',
                'annual':rf'{WEEK_PAIR}|연간\s*(?:비용|운행일)|운행주|휴무',
                'verification':r'수거(?:한\s*먼지|물|량)|배경\s*PM\s*10|재비산.*(?:검증|관측)',
                'geometry':r'왕복|청소\s*면적|편도\s*(?:거리|길이)'}
LABELS = {
    'vehicles':VEHICLE, 'total_km':r'(?:하루\s*)?(?:차량군\s*)?(?:공통\s*)?총\s*주행\s*거리|하루\s*(?:총\s*)?주행거리',
    'school_school':SCHOOL+r'\s*학교\s*(?:청소\s*)?(?:거리)?',
    'school_market':SCHOOL+r'\s*상업(?:가로)?\s*(?:청소\s*)?(?:거리)?',
    'school_move':SCHOOL+r'\s*공차\s*(?:이동\s*)?(?:거리)?',
    'market_school':MARKET+r'\s*학교\s*(?:청소\s*)?(?:거리)?',
    'market_market':MARKET+r'\s*상업(?:가로)?\s*(?:청소\s*)?(?:거리)?',
    'market_move':MARKET+r'\s*공차\s*(?:이동\s*)?(?:거리)?',
    'school_rate':r'학교(?:\s*주변)?\s*(?:추가\s*청소\s*)?(?:PM\s*10\s*)?(?:감축\s*)?계수',
    'market_rate':r'상업(?:가로)?\s*(?:추가\s*청소\s*)?(?:PM\s*10\s*)?(?:감축\s*)?계수',
    'before_days':r'기존\s*주(?:간|당)?\s*운행일|기존\s*주\s*', 'after_days':r'(?:변경|조정)\s*주(?:간|당)?\s*운행일|(?:변경|조정)\s*주\s*',
    'weeks':r'(?:연간\s*)?(?:실제\s*)?(?:운행|가동)\s*(?:주수|주)|(?:연\s*간?)',
    'day_cost':r'(?:차량군\s*)?하루\s*변동비|차량군\s*일당|일당\s*변동비',
    'fixed':r'(?:공통\s*)?고정비', 'collection':r'(?:현장\s*)?(?:수거량|수거\s*먼지)',
    'cleanup_km':r'(?:수거\s*기록의\s*)?(?:실제\s*)?청소거리',
    'before_tire':r'(?:청소\s*)?전\s*타이어(?:\s*좌우\s*평균)?', 'before_bg':r'(?:청소\s*)?전\s*배경(?:\s*PM\s*10)?',
    'after_tire':r'(?:청소\s*)?후\s*타이어(?:\s*좌우\s*평균)?', 'after_bg':r'(?:청소\s*)?후\s*배경(?:\s*PM\s*10)?',
    **{f'{side}_{channel}':rf'(?:청소\s*)?{when}\s*(?:{direction})\s*(?:타이어\s*)?(?:PM\s*10)?'
       for side,when in (('before','전'),('after','후')) for channel,direction in (('left',r'왼쪽|좌측'),('right',r'오른쪽|우측'))},
    'segment':r'(?:같은\s*구간\s*)?편도\s*(?:거리|길이)?', 'roundtrips':r'(?:같은\s*구간\s*)?왕복',
    'passes':r'(?:실제\s*)?청소\s*(?:통과|횟수)|(?:실제\s*)?쓸기', 'swath':r'(?:한\s*번\s*)?청소\s*폭|1회\s*폭',
    'unique_width':r'중복\s*(?:제거|제외)\s*(?:실제\s*)?청소\s*폭|겹침\s*제외\s*폭',
}
TIME_LABELS = {'blocked_window':r'(?:출근|운행\s*금지|제한)\s*시간(?:대)?',
               'school_window':SCHOOL+r'\s*(?:운행\s*시간)?','market_window':MARKET+r'\s*(?:운행\s*시간)?'}
STRIP_PATTERNS = {'same':r'같은\s*(?:청소\s*)?띠(?:를\s*반복\s*청소)?|동일\s*궤적',
                  'separate':r'서로\s*겹치지\s*않는\s*(?:청소\s*)?띠(?:를?\s*청소)?|겹치지\s*않는\s*두\s*차로'}


def _mode(text):
    for mode in ('geometry','verification','annual','routes'):
        if re.search(ALTERNATIVES[mode],text,re.I|re.S):
            return mode
    return None


def _candidates(text,mode,pending,place,quote,*,prior):
    from clicomap.planning.sweeping_service import KEYS

    rows = {}

    def put(key,value,word,label):
        if key in rows and rows[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값을 하나로 알려주세요.')
        rows[key] = dict(key=key,value=value,quote=word,label=label)

    def raw(key,value,word):
        put(key,value,word,SPECS[key][0])

    if place:
        put('place',place,quote,'대상 지역')
    if mode=='annual' and (pair:=re.search(WEEK_PAIR,text)):
        for key in ('before','after'):
            raw(key+'_days',number_value(pair[key]),pair[0])
    annual_followup = mode=='annual' and prior.get('mode')=='annual'
    if annual_followup and ('day_cost' in prior or pending==('day_cost',)) and (cost:=re.search(DAILY_COST_REPLY,text)):
        raw('day_cost',number_value(cost['number']),cost[0])

    for key in ('vehicles',*KEYS[mode]):
        unit = SPECS[key][1]
        tokens = {'day_cost':r'원(?:\s*/\s*일)?','fixed':r'원(?:\s*/\s*년)?'}
        token = tokens.get(key, {'kg/km':r'(?:kg|g)\s*/\s*km','µg/m³':CONCENTRATION,'m':r'm(?![a-z²2])|미터'}.get(unit,re.escape(unit)))
        value = MONEY_NUM if unit=='원' else SCALAR
        pattern = rf'(?P<number>{value})\s*(?P<unit>{token})(?![A-Za-z]|\s*/)'
        label = LABELS[key]
        if annual_followup and key=='after_days':
            label = f'{label}|{REVISED_WEEK}'
        if key=='swath':
            label = r'(?<!중복 제거 실제 )(?<!실제 )'+label
        if key=='cleanup_km':
            label = r'(?<!상업가로 )(?<!학교 )'+label
        prefix = rf'(?:{label}){ATTACH}'
        if key=='fixed':
            year = r'(?:연간|연)\s*'
            prefix = rf'(?:{year}{prefix}|{prefix}{year})'
        matches = list(re.finditer(prefix+pattern,text,re.I))
        if not matches and pending==(key,) and (bare:=re.fullmatch(pattern+r'\s*(?:입니다|이요|예요|요)?[.!]?',text,re.I)):
            matches.append(bare)
        for match in matches:
            tail = text[match.end():]
            if re.match(NEG,tail):
                continue
            if re.match(RANGE,tail):
                raise ValueError(f'{SPECS[key][0]}에 적용할 값을 하나로 알려주세요.')
            amount = number_value(match['number'])
            if unit=='kg/km' and match['unit'].casefold().startswith('g'):
                amount /= 1000
            raw(key,amount,match[0])

    if mode=='routes':
        for key,label in TIME_LABELS.items():
            matches = list(re.finditer(rf'(?:{label}){ATTACH}{WINDOW}',text))
            if not matches and pending==(key,) and (bare:=re.fullmatch(WINDOW+r'\s*(?:입니다|이요|예요|요)?[.!]?',text)):
                matches.append(bare)
            for match in matches:
                if not re.match(NEG,text[match.end():]):
                    put(key,_window(match),match[0],WINDOWS[key])
                    if key=='blocked_window':
                        put('rush',True,match[0],'운행 금지 시간 적용')
        if (rush:=re.search(RUSH,text)) and not re.match(NEG,text[rush.end():]):
            put('rush',True,rush[0],'출근시간 운행 금지')
    if mode=='geometry':
        for key,label in STRIP_PATTERNS.items():
            if (match:=re.search(label,text)) and not re.match(NEG,text[match.end():]):
                put('strips',key,match[0],STRIPS[key])
        if (match:=re.search(r'양방향(?:\s*모두)?\s*청소|왕복\s*모두\s*청소',text)) and not re.match(NEG,text[match.end():]):
            put('both_legs',True,match[0],'왕복 양방향에서 청소')
        if (match:=re.search(r'(?:한쪽|한\s*방향|편도(?:만))\s*(?:만\s*)?청소',text)) and not re.match(NEG,text[match.end():]):
            put('both_legs',False,match[0],'왕복 한 방향에서만 청소')
    if mode=='verification':
        if match:=re.search(PAIR,text):
            put('matched',not bool(re.match(NEG,text[match.end():])),match[0],MATCHED)
        elif pending==('matched',) and (re.fullmatch(YES,text) or re.fullmatch(NO,text)):
            put('matched',bool(re.fullmatch(YES,text)),text,MATCHED)
    return list(rows.values())


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    local = re.search(VEHICLE,text)
    new_mode = _mode(text)
    opening = bool(local and new_mode) or bool(re.search(SWEEPING,text) and new_mode=='routes')
    if not opening and not active:
        return None
    if active and not opening and re.search(r'보일러|경유버스|방지시설|육상전력|소각장',text):
        return None
    if new_mode == 'annual' and not re.search(WEEK_PAIR,text):
        from .policy_explanations import classify, explain_only, mixed

        if not mixed(text) and classify(text) == 'activity_log_gaps':
            return explain_only(previous,text,'activity_log_gaps',regions)
    fields = deepcopy(old['fields']) if active else {}
    # Corrections like “청소거리” and “왕복 2회” belong to the current task.
    explicit_switch = re.search(r'연간\s*(?:운행일|비용).*\?|수거량으로.*검증|왕복.*(?:면적|거리)|학교\s*주변.*상업가로',text)
    mode = new_mode if opening or active and explicit_switch and new_mode else fields['mode']
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active and mode==fields.get('mode') else ()
    place,quote,issue = _place(text,regions)
    region_reply = place and (place.get('code') and is_region_reply(text,place['code'],regions)
                              or re.fullmatch(rf'(?:(?:대상\s*)?지역은\s*)?{re.escape(quote)}\s*(?:입니다|로\s*변경)?[.!]?',text))
    relevant = any(re.search(label,text,re.I) for label in (*LABELS.values(),*TIME_LABELS.values(),*STRIP_PATTERNS.values()))
    relevant = relevant or active and mode=='annual' and (re.search(REVISED_WEEK,text) or re.search(DAILY_COST_REPLY,text))
    if not (opening or active and (explicit_switch or region_reply or relevant or re.search(rf'{RUSH}|{PAIR}|양방향|왕복\s*모두',text)
                                   or pending and (re.match(SCALAR,text) or re.fullmatch(YES,text) or re.fullmatch(NO,text)))):
        return None
    if not (opening or region_reply):
        place,quote = None,None
        issue = None

    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    if opening and not active:
        question = text
    else:
        question = (saved['question']+'\n추가 조건: '+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=fields or {'mode':mode},revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def finish(summary,keys=(),prompt=''):
        if prompt:
            choices = list(STRIPS.values()) if keys==('strips',) else ['네','아니요'] if keys==('matched',) else []
            state['clarification'] = dict(prompt=prompt,choices=choices,reason='거리·비용·관측의 평가 범위를 확인합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return finish('기존 입력으로 계산한 결과를 유지했습니다.' if active else '',pending,prompt)

    try:
        if issue:
            return hold(str(issue))
        candidates = _candidates(text,mode,pending,place,quote,prior=fields)
        if not candidates and not (opening or explicit_switch):
            return hold((old.get('clarification') or {}).get('prompt') or '바꿀 값과 단위를 알려주세요.')
        updates = {row['key']:row['value'] for row in candidates}
        if mode!=fields.get('mode') or place and fields.get('place') not in (None,place):
            fields = {key:value for key,value in fields.items() if key in ('place','vehicles') and not (place and fields.get('place') not in (None,place))}
        proposed = {**fields,**updates,'mode':mode}
        if 'passes' in updates:
            if 'both_legs' in updates:
                raise ValueError('청소 통과 횟수와 왕복 방향 조건 중 계산에 적용할 방식을 하나 골라 주세요.')
            proposed.pop('both_legs',None)
        if mode=='geometry' and 'both_legs' in proposed:
            proposed.pop('passes',None)
            if 'roundtrips' in proposed:
                proposed['passes'] = proposed['roundtrips'] * (2 if proposed['both_legs'] else 1)
        if 'strips' in updates and 'unique_width' not in updates:
            proposed.pop('unique_width',None)
        if 'unique_width' in updates and 'strips' not in updates:
            proposed.pop('strips',None)
        if mode=='verification':
            changed_readings = any(key.startswith(('before_','after_')) for key in updates)
            if changed_readings and 'matched' not in updates:
                proposed.pop('matched',None)
            for side in ('before','after'):
                direct, left, right = (f'{side}_{key}' for key in ('tire','left','right'))
                channels = {left,right}&updates.keys()
                if direct in updates and channels:
                    raise ValueError('좌우 평균과 개별 타이어 값 중 이번 계산에 사용할 방식 하나를 골라 주세요.')
                if direct in updates:
                    proposed.pop(left,None)
                    proposed.pop(right,None)
                elif channels:
                    proposed.pop(direct,None)
        confirmed = select(text,candidates,'노면 청소의 대안·운행일·공차 거리·관측·청소 폭을 원문과 대조하세요.',config) if config and candidates else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력의 AI 확인에 실패했습니다. 변경할 값과 단위를 다시 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if confirmed:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=r['key'],value=r['value'],quote=r['quote'],status='accepted',reason='원문과 단위 확인') for r in confirmed])
    return finish(result['summary'],*missing(proposed,result['document']['work']))
