"""Ground tank VOC inputs to operating condition, period, and unit."""

import re
from copy import deepcopy

from clicomap.planning.vapor_recovery import FIELDS, KIND, MEASURED, PROPORTIONAL, missing
from clicomap.reporting.vapor_recovery import build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


DEVICE = re.compile(r'(?:탱크\s*)?(?:증기|유증기)\s*회수\s*(?:장치|설비|시설|시스템)')
RESET = re.compile(r'새\s*질문|처음부터|다른\s*정책|다른\s*(?:사업장|탱크|공장)(?!별)')
OPTIONS = re.compile(r'우회(?:\s*배관)?(?:을|를)?\s*(?:닫|폐쇄|해소|차단)|증설(?:\s*안|하는\s*안)|증설.{0,12}비교')
OUTAGE = re.compile(r'고장|사고일|운전\s*기록.{0,24}평균')
AVERAGE = re.compile(r'(?:평균|한데|한\s*값).{0,16}(?:묶|합|써도|사용|평균)|묶어도')
ECONOMICS = re.compile(r'회수(?:된)?\s*용제\s*(?:판매|매출)|(?:매출|판매).{0,24}운영비|설비\s*운영비')
NORMAL = r'(?:정상(?:\s*(?:운전\s*일|운전|일))?|평소)'
FAULT = r'(?:고장(?:\s*(?:운전\s*일|일))?|사고일)'
MASS = r'(?:회수\s*전\s*)?(?:VOC\s*)?발생량'
RECOVERY = r'(?:전체\s*|유효\s*)?회수율'
SEP = r'\s*(?:은|는|이|가|을|를|:|=)?\s*'
RANGE = r'\s*(?:[~∼–]|부터|사이|이상|이하|미만|초과|또는)'
MASS_UNITS = r'(?P<mass>kg|g|t|톤)'
UNITS = {'일':'일(?!당|별)', '%':'(?:%|퍼센트|프로)', 'kg/일':rf'{MASS_UNITS}\s*/\s*(?:일|day|d)',
         'kg/년':rf'{MASS_UNITS}\s*/\s*(?:년|연|yr)', '원/kg':r'원\s*/\s*kg', '원/년':r'원(?:\s*/\s*(?:년|연))?'}
PREFIXES = {
    'days': r'연간\s*(?:평가\s*일수|실제\s*가동일(?:수)?)|(?:총\s*)?평가\s*일수',
    'fault_days': r'고장\s*(?:일(?:수)?|기간)|사고\s*일(?:수)?',
    'normal_g': rf'{NORMAL}\s*(?:일평균\s*)?{MASS}',
    'normal_eta': rf'{NORMAL}\s*{RECOVERY}',
    'fault_g': rf'{FAULT}\s*(?:일평균\s*)?{MASS}',
    'fault_eta': rf'{FAULT}\s*{RECOVERY}',
    'activity_pct': rf'{FAULT}(?:에는|에|의|은|는)?\s*(?:생산량|처리량)(?:도|이|은|은\s*)?\s*(?:평소(?:의|\s*대비)\s*)?(?:비율\s*)?',
    'annual_g': rf'연간\s*{MASS}',
    'night_pct': r'(?:전체\s*발생량\s*중\s*)?야간\s*(?:VOC\s*)?(?:발생량\s*)?(?:비중|분율)',
    'day_eta': rf'(?:기존|현재)\s*주간\s*{RECOVERY}',
    'night_eta': rf'(?:기존|현재)\s*야간\s*{RECOVERY}',
    'closure_eta': rf'우회\s*(?:해소|차단|폐쇄)\s*안\s*야간\s*{RECOVERY}',
    'exp_day_eta': rf'증설\s*안\s*주간\s*{RECOVERY}',
    'exp_night_eta': rf'증설\s*안\s*야간\s*{RECOVERY}',
    'sale_pct': r'회수\s*VOC\s*중\s*판매\s*가능\s*비율|회수분\s*판매\s*가능\s*비율',
    'sale_rate': r'회수\s*용제\s*판매\s*단가',
    'opex': r'연간\s*(?:설비\s*)?운영비',
}
FAULT_IS_DAYS = re.compile(rf'(?:(?:연간?|올해)\s*)?({NUM})\s*일(?:만|간)?\s*(?:{DEVICE.pattern}\s*(?:가|이)?\s*)?(?:고장|사고)', re.I)
HALF_ACTIVITY = re.compile(rf'{PREFIXES["activity_pct"]}{SEP}(?:절반|반으로|반이)', re.I)
BASIS = re.compile(r'(?:생산량\s*(?:에\s*비례|비율(?:을|도)?)|생산량과\s*같은\s*비율).{0,40}(?:VOC|발생량|가정|적용|계산)',re.I)
NOT_BASIS = re.compile(r'(?:비례|비율).{0,20}(?:아니|가정하지|쓰지|적용하지)|직접\s*입력')
BARE = re.compile(rf'{NUM}\s*(?:일|%|퍼센트|kg|g|t\b|톤|원)', re.I)


def _inputs(text,pending,place,place_quote):
    found = {}

    def add(key,value,quote,label=None):
        if key in found and found[key]['value']!=value:
            raise ValueError(FIELDS[key][0]+'의 적용값을 하나씩 알려주세요.')
        found[key] = dict(key=key,value=value,quote=quote,label=label or FIELDS[key][0])

    if place:
        add('place',place,place_quote,'대상 지역')
    for key,prefix in PREFIXES.items():
        _,unit,_ = FIELDS[key]
        number = MONEY_NUM if key in ('sale_rate','opex') else NUM
        quantity = rf'(?P<value>{number})\s*{UNITS[unit]}'
        matches = list(re.finditer(rf'(?:{prefix}){SEP}{quantity}(?![A-Za-z\d]|\s*/)',text,re.I))
        if not matches and pending==[key] and (bare:=re.fullmatch(rf'{quantity}\s*(?:이에요|예요|입니다|이요|요|로)?[.!]?',text,re.I)):
            matches = [bare]
        for match in matches:
            rest = text[match.end():]
            if re.match(RANGE,rest):
                raise ValueError(FIELDS[key][0]+'은 범위의 한쪽을 임의로 고르지 않습니다. 적용할 값 하나를 알려주세요.')
            if re.match(NEG,rest):
                continue
            mass = match.groupdict().get('mass','kg').lower()
            scale = {'kg':1,'g':0.001,'t':1000,'톤':1000}[mass]
            add(key,number_value(match['value'])*scale,match[0])
    if (match:=FAULT_IS_DAYS.search(text)) and not re.match(rf'{NEG}|\s*(?:나지\s*않|없|아님)',text[match.end():]):
        add('fault_days',number_value(match[1]),match[0])
    if match:=HALF_ACTIVITY.search(text):
        add('activity_pct',50,match[0])
    if text==MEASURED or (basis:=NOT_BASIS.search(text)) and 'fault_basis' in pending:
        add('proportional',False,text if text==MEASURED else basis[0],'고장일 발생량 직접 입력')
    elif text==PROPORTIONAL or (basis:=BASIS.search(text)) and not NOT_BASIS.search(text):
        add('proportional',True,text if text==PROPORTIONAL else basis[0],'생산량 비례 가정의 명시적 선택')
    elif 'fault_basis' in pending and re.fullmatch(r'(?:네|예|맞아요|그렇게 해주세요)[.!]?',text):
        add('proportional',True,text,'직전 생산량 비례 가정에 동의')
    if (match:=ECONOMICS.search(text)) and not re.match(NEG,text[match.end():]):
        add('finance',True,match[0],'회수 용제 매출과 설비 운영비 검토')
    return list(found.values())


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old = previous or {}
    active = old.get('route')==KIND and not RESET.search(text)
    device = DEVICE.search(text)
    options,outage,economics,average = OPTIONS.search(text),OUTAGE.search(text),ECONOMICS.search(text),AVERAGE.search(text)
    if not active and not (device and (options or outage or economics)):
        return None
    prior = deepcopy(old['fields']) if active else {}
    pending = list((old.get('pending_recheck') or {}).get('keys',())) if active else []
    if active and not device and re.search(r'보일러|버스|육상전력|도로\s*청소|실내\s*정화',text):
        return None
    code,issue = resolve(text,regions) if regions else (None,None)
    city = city_label(text,regions) if not code else None
    name = next((r['name'] for r in regions if r['code']==code),None) if code else city[0] if city else None
    place = (dict(name=name,code=code) if code else dict(name=name,whole=True)) if name else None
    alias = name.split()[-1] if name else ''
    place_quote = next((value for value in (name,alias,alias.removesuffix('시').removesuffix('군').removesuffix('구')) if value and value in text),text)
    location_only = code and is_region_reply(text,code,regions) or city and text.rstrip('.!?') in (city[1],city[1]+'입니다')
    follow = device or options or outage or economics or average or location_only or issue or text in (MEASURED,PROPORTIONAL) or (
        'fault_basis' in pending and re.fullmatch(r'(?:네|예|맞아요|그렇게 해주세요)[.!]?',text)
    ) or BASIS.search(text) or any(re.search(pat,text,re.I) for pat in PREFIXES.values()) or len(pending)==1 and BARE.match(text)
    if not follow:
        return None
    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=prior,revision=saved['revision']+1,history=saved['history'],question=question,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(summary,keys,prompt,choices):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='같은 탱크와 기간의 회수 전 발생량·회수율을 사용합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=keys,prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt,keys=None):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        choices = (old.get('clarification') or {}).get('choices',()) if keys is None and active else ()
        return reply('기존 입력을 유지했습니다.' if active else '',pending if keys is None else keys,prompt,choices)

    if issue and not city:
        return hold(str(issue),['place'])
    try:
        candidates = _inputs(text,pending,place,place_quote)
        mode = 'outage' if outage or economics else 'options' if options else prior.get('mode','outage')
        if options and outage and re.search(r'우회\s*(?:해소|차단|폐쇄)\s*안|증설\s*안',text) and not FAULT_IS_DAYS.search(text):
            mode = 'options'
        signal = outage if mode=='outage' and outage else options if mode=='options' else economics
        if signal and mode!=prior.get('mode'):
            candidates.append(dict(key='mode',value=mode,quote=signal[0],label='비교 목적'))
        changes = {row['key']:row['value'] for row in candidates}
        if not changes and not (device or average):
            return hold('바꿀 입력 이름과 값, 단위를 함께 알려주세요.')
        if 'fault_g' in changes and changes.get('proportional'):
            return hold('고장일 VOC 발생량을 직접 입력할지, 생산량 비율로 추정할지 하나를 선택해 주세요.')
        previous_place = prior.get('place')
        if previous_place and place and previous_place!=place:
            prior = {}
        proposed = {'mode':mode,**prior,**changes}
        if 'fault_g' in changes:
            proposed.pop('proportional',None)
        if changes.get('proportional'):
            proposed.pop('fault_g',None)
        confirmed = select(text,candidates,'같은 탱크의 정상·고장 또는 주·야간 조건을 나눠 원문에서 확인하세요.',
                           config) if config and candidates and text not in (MEASURED,PROPORTIONAL) else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력을 AI가 확인하지 못했습니다. 적용할 항목과 단위를 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if confirmed:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=changes,applied_fields=changes,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문 항목·단위 확인')
                       for row in confirmed])
    return reply(result['summary'],*missing(proposed))
