"""Route home retrofit questions and checked evidence to the calculation."""

from copy import deepcopy
import re

from clicomap.planning.home_retrofit import FIELDS, KIND, dates, validate
from clicomap.reporting.home_retrofit import CERTIFIED_EFFICIENCY, build
from .conversation_state import archive_result
from .extraction_grounding import MONEY_NUM, number_value
from .provider import ProviderError
from .region_intake import resolve
from .source_selection import select


WINDOWS={'season':r'(?:반동\s*평가\s*기간|난방기\s*(?:평가\s*기간)?|온도\s*상승\s*평가기간)',
         'before':r'공사\s*전\s*(?:검침\s*)?기간','after':r'공사\s*후\s*(?:검침\s*)?기간'}
DATE=r'20\d{2}-\d{2}-\d{2}'
RANGE=r'\s*(?:~|–|―|부터|\s-\s)\s*'
SEP=r'\s*(?:은|는|이|가|을|를|:|=)?\s*'
NUMBER=r'-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
NORMALIZE=re.compile(r'(?:전후|전\s*후).{0,28}(?:도시\s*가스|검침|연료\s*사용)|(?:검침|난방\s*가스).{0,25}(?:보정|기온|빈집)|기온.{0,15}빈집')
RETURN=re.compile(r'(?:난방\s*대안|정책|단열과\s*보일러)\s*(?:비용\s*)?비교.{0,8}돌아|시비.{0,12}비교.{0,8}돌아')
COMFORT=re.compile(r'같은\s*(?:실내\s*온도|쾌적도)|동일한\s*실내\s*온도')
EQUAL=re.compile(r'같은\s*(?:유효\s*)?열량|동일한\s*유효\s*열량|같은\s*kWh',re.I)
REB=re.compile(r'실내\s*(?:설정\s*)?온도(?:를|가|\s*상승)?\s*(?:평균\s*)?('+NUMBER+r')\s*(?:℃|°C|도)(?:\s*(?:높|상승|올|로))?',re.I)
WEATHER=re.compile(r'(?:기상청\s*)?서울\s*(?:ASOS\s*)?108(?:\s*일평균기온)?(?:을|를)?\s*(?:외기\s*)?(?:대용(?:으로)?\s*(?:적용|사용|으로)?|외기로\s*적용)',re.I)
CERT=re.compile(r'1\s*종\s*(?:가정용\s*)?(?:보일러\s*)?(?:공개\s*)?인증\s*(?:열효율\s*)?하한(?:을|으로)?\s*(?:적용|사용)')
HHV=re.compile(r'(?:고위|총)\s*발열량\s*기준')
LHV=re.compile(r'저위\s*발열량\s*기준')
FUEL_COST=re.compile(r'(?:난방\s*)?(?:연료비|가스\s*요금)')
TARIFF_VALUE=rf'({MONEY_NUM})\s*원\s*/\s*(kWh|m³|m3)'
FUEL_TARIFF=re.compile(rf'(?:난방\s*)?(?:연료|가스)(?:비)?\s*(?:변동\s*)?단가{SEP}{TARIFF_VALUE}',re.I)
TARIFF_REPLY=re.compile(rf'(?:(?:변동\s*)?단가{SEP})?{TARIFF_VALUE}\s*(?:입니다|이에요|이요|요|으로|로)?[.!]?',re.I)
PACK=re.compile(r'동시\s*시공|둘\s*다\s*한\s*(?:세대|집)|같은\s*(?:집|세대).{0,14}동시에|중복하지\s*않는')
JOINT_REQUEST=re.compile(r'(?:단열[^.!?\n]{0,24}보일러|보일러[^.!?\n]{0,24}단열)[^.!?\n]{0,15}(?:같이|함께|동시에)\s*(?:해서|하면|시공|설치|적용)')
UNPACK=re.compile(r'동시\s*시공(?:안)?(?:은|을)?\s*(?:제외|빼)|단열만과\s*보일러만')
PAID=re.compile(r'실제\s*(?:집행비|지급액|지원액|시비).{0,18}시비|실제\s*서울시비|실제\s*시비')
RESET=re.compile(r'새\s*(?:질문|대화)|처음부터|다른\s*정책으로')
FORM={
    'heat':(r'기준\s*유효\s*난방열(?:량)?',r'kWh'),
    'loss':(r'단열\s*(?:후\s*)?(?:난방\s*부하|유효\s*난방열)\s*(?:감소율|절감률)',r'%'),
    'old_eta':(r'(?:기존|구형|기준)\s*보일러\s*효율',r'%'),
    'new_eta':(r'(?:교체|신형|대안)\s*보일러\s*효율',r'%'),
    'balance':(r'(?:난방|난방도일)\s*기준\s*온도',r'℃|°C|도'),
    **{side+'_gas':(fr'공사\s*{name}\s*거주일(?:의)?\s*(?:난방용?\s*)?(?:도시\s*)?가스(?:량)?',r'kWh|m³|m3') for side,name in (('before','전'),('after','후'))},
    **{side+'_hdd':(fr'공사\s*{name}\s*거주일(?:의)?\s*난방도일',r'℃[·∙ㆍ-]일|도일') for side,name in (('before','전'),('after','후'))},
}
MONEY={
    'cap':r'(?:가구|세대)당\s*(?:(?:서울)?시비\s*)?한도',
    'insulation_city':r'단열(?:만|안)?\s*(?:가구|세대)당\s*(?:실제\s*)?(?:서울)?시비',
    'boiler_city':r'보일러(?:만|안)?\s*(?:가구|세대)당\s*(?:실제\s*)?(?:서울)?시비',
    'joint_city':r'동시\s*시공(?:안)?\s*(?:가구|세대)당\s*(?:실제\s*)?(?:서울)?시비',
}


def _numbers(text):
    found={}
    for key,(label,unit) in {**FORM,**{key:(label,'원') for key,label in MONEY.items()}}.items():
        number=MONEY_NUM if key in MONEY else NUMBER
        pattern=rf'{label}{SEP}({number})\s*({unit})(?![A-Z0-9])'
        for match in re.finditer(pattern,text,re.I):
            token,measure=match.groups()
            span=match[0]
            correction=re.match(rf'\s*에서\s*({number})\s*({unit})(?:으)?로',text[match.end():],re.I)
            if correction:
                token,measure=correction.groups()
                span+=correction[0]
            elif re.match(r'\s*(?:~|–|이상|이하|말고|또는|에서\s*\d)',text[match.end():]):
                raise ValueError(FIELDS[key][0]+'에 적용할 최종 값 하나를 알려주세요.')
            value=number_value(token)
            validate(key,value)
            unit_name='m³' if measure.lower().startswith('m') else 'kWh' if measure.lower()=='kwh' else measure
            if key in found and (value,unit_name)!=found[key][:2]:
                raise ValueError(FIELDS[key][0]+'에 적용할 최종 값 하나를 알려주세요.')
            found[key]=(value,unit_name,span)
    return found


def _vacancy(text,side):
    label=fr'공사\s*{"전" if side=="before" else "후"}\s*(?:빈집|공실)(?:\s*(?:날짜|기간))?'
    match=re.search(rf'{label}{SEP}(없음|없(?:습|어요|고)|0일|{DATE}(?:{RANGE}{DATE}|\s*[,·]\s*{DATE})*)',text)
    if not match:
        return None
    found=set()
    for token in re.split(r'\s*[,·]\s*',match[1]):
        values=re.findall(DATE,token)
        if values:
            found.update(dates((values[0],values[-1])))
    return sorted(found),match[0]


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state
    from .policy_explanations import classify, mixed

    old=previous or new_state()
    normal=NORMALIZE.search(text)
    opening=bool(re.search(r'단열',text) and re.search(r'보일러',text) and (normal or re.search(r'연료|난방|효과|에너지',text)))
    active=old.get('route')==KIND and not RESET.search(text)
    if not (opening or active):
        return None
    if classify(text)=='combined_heat_measures':
        explicit_heat_input = normal or COMFORT.search(text) or EQUAL.search(text) or REB.search(text)
        if not mixed(text) or not (active or explicit_heat_input):
            return None
    if active and not opening and re.search(r'셔틀|여과집진|가동\s*제한|육상전력|교통량|화물차|차량\s*우회|히트\s*펌프',text):
        return None
    code,issue=resolve(text,regions)
    place=next((row['name'] for row in regions if row['code']==code),None)
    prior=deepcopy(old['fields']) if active else {}
    mode=prior.get('mode','compare')
    state=deepcopy(old)
    archive_result(state)
    state.update(route=KIND,fields=prior,revision=old['revision']+1,result=None,clarification=None,
                 interpreter='local',extraction={},question=(((old.get('question') or '')+'\n추가 조건: ' if active else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])
    state.pop('view_request',None)
    state.pop('pending_recheck',None)

    def reply(note,prompt=None):
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=[],reason='같은 열서비스와 집계 범위를 먼저 확인합니다.')
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(note,prompt)))))
        return state

    ideas=[]

    def add(key,value,quote,label=None):
        ideas.append(dict(key=key,value=value,quote=quote,label=label or FIELDS[key][0]))

    if place:
        name=place.split()[-1]
        matched=re.search(re.escape(name),text)
        add('place',place,matched[0] if matched else text)
    if issue and not (place or prior.get('place')) and opening:
        return reply('',str(issue))
    delta=REB.search(text)
    if normal:
        mode='normalize'
        add('mode',mode,normal[0],'전후 검침 비교')
    elif review:=RETURN.search(text) or delta or (re.search('단열',text) if opening else None):
        mode='compare'
        add('mode',mode,review[0],'난방 대안 비교')
    same_comfort=COMFORT.search(text)
    same_heat=EQUAL.search(text)
    if same_heat and (same_comfort or delta):
        return reply('', '같은 실내온도를 유지할 때와 같은 유효열을 공급할 때 중 어느 기준을 먼저 비교할까요?')
    if setting:=same_heat or same_comfort or delta:
        add('basis','equal_heat' if same_heat else 'comfort',setting[0])
    if packaged:=UNPACK.search(text) or PACK.search(text) or JOINT_REQUEST.search(text):
        add('combined',UNPACK.search(text) is None,packaged[0],'같은 세대 동시 시공')
    if paid:=PAID.search(text):
        add('actual_city',True,paid[0],'실제 서울시비만 평가')
    if mode=='compare' and (cost:=FUEL_COST.search(text)):
        add('fuel_cost_requested',True,cost[0],'난방 연료비 절감 요청')
    if reference:=WEATHER.search(text):
        add('weather',True,reference[0],'기상청 서울 108 외기 대용')
    cert=CERT.search(text)
    high,low=HHV.search(text),LHV.search(text)
    if high and low:
        return reply('', '비교할 두 보일러 효율의 공통 발열량 기준을 하나 알려주세요.')
    if basis:=high or low:
        add('fuel_basis','hhv' if high else 'lhv',basis[0],'효율의 공통 발열량 기준')
    if cert:
        if low or not (high or prior.get('fuel_basis')=='hhv' and not (place and place!=prior.get('place'))):
            return reply('', '1종 인증 하한을 대용으로 쓰려면 기존 보일러 효율도 고위발열량 기준인지 확인해 주세요.')
        add('eta1_reference',True,cert[0],'교체 효율에 공개 1종 인증 하한 적용')
    try:
        if mode=='compare':
            tariffs=list(FUEL_TARIFF.finditer(text))
            if not tariffs and prior.get('fuel_cost_requested') and (value:=TARIFF_REPLY.fullmatch(text)):
                tariffs.append(value)
            for tariff in tariffs:
                if tariff[2].lower()!='kwh':
                    return reply('', '도시가스 체적 단가를 같은 발열량 기준의 kWh당 단가로 환산해 알려주세요.')
                if re.match(r'\s*(?:~|–|이상|이하|에서\s*\d)',text[tariff.end():]):
                    return reply('', '비교에 적용할 난방 연료 변동단가를 kWh당 한 값으로 알려주세요.')
                value=number_value(tariff[1])
                validate('fuel_tariff',value)
                if any(row['key']=='fuel_tariff' and row['value']!=value for row in ideas):
                    return reply('', '비교에 적용할 난방 연료 변동단가를 kWh당 한 값으로 알려주세요.')
                if not any(row['key']=='fuel_tariff' for row in ideas):
                    add('fuel_tariff',value,tariff[0])
        if delta:
            change=number_value(delta[1]); validate('delta',change)
            add('delta',change,delta[0])
        for key,label in WINDOWS.items():
            if match:=re.search(rf'{label}{SEP}({DATE}){RANGE}({DATE})',text):
                window=list(match.groups()); dates(window)
                add(key,window,match[0])
        for side in ('before','after'):
            if found:=_vacancy(text,side):
                add(side+'_empty',*found)
        nums=_numbers(text)
        if cert and 'new_eta' in nums:
            return reply('', '교체 효율에 인증 하한과 직접 입력한 값 중 어느 쪽을 적용할까요?')
        gas_units={unit for key,(_,unit,_) in nums.items() if key.endswith('_gas')}
        if len(gas_units)>1 or gas_units and prior.get('gas_unit') not in (*gas_units,None) and len(nums.keys() & {'before_gas','after_gas'})!=2:
            return reply('', '공사 전후 거주일 난방 가스량을 같은 단위로 모두 알려주세요. kWh 또는 m³로 비교합니다.')
        for key,(value,_,quote) in nums.items():
            add(key,value,quote)
    except ValueError as error:
        return reply('',str(error))
    if not ideas:
        return None
    try:
        selected=select(text,ideas,'이번 주택 난방 질문의 열량·날짜·설비 효율 및 비용 경계를 확인하세요.',config) if config else []
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply(str(error),'대화나 입력 체크리스트에서 적용할 조건을 알려주세요.')
    updates={row['key']:row['value'] for row in ideas}
    working={} if place and prior.get('place') and place!=prior['place'] else deepcopy(prior)
    for side in ('before','after'):
        if side in updates and side in working and updates[side]!=working[side]:
            for suffix in ('_gas','_empty','_hdd'):
                working.pop(side+suffix,None)
        elif side+'_empty' in updates and side+'_empty' in working and updates[side+'_empty']!=working[side+'_empty']:
            for suffix in ('_gas','_hdd'):
                working.pop(side+suffix,None)
    if 'weather' in updates and not updates.keys() & {'before_hdd','after_hdd'}:
        working.pop('before_hdd',None)
        working.pop('after_hdd',None)
    if updates.get('basis')=='equal_heat' and 'delta' not in updates:
        working.pop('delta',None)
    if updates.get('fuel_basis')=='lhv' and working.get('eta1_reference'):
        working.pop('new_eta',None)
        working.pop('eta1_reference',None)
    if 'new_eta' in updates:
        working.pop('eta1_reference',None)
    if updates.get('eta1_reference'):
        working['new_eta']=CERTIFIED_EFFICIENCY
    if gas_units:
        working['gas_unit']=next(iter(gas_units))
    working.update(updates,mode=mode)
    try:
        result=build(working,state['question'])
    except (ValueError,OSError) as error:
        return reply('',str(error))
    state.update(fields=working,result=result)
    if selected:
        state['interpreter']='compatible_llm'
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['label'],value=row['value'],quote=row['quote'],status='accepted',reason='원문의 적용 조건과 단위 확인') for row in selected])
    work=result['document']['work']
    if work.get('issue'):
        return reply(result['summary'],work['issue'])
    if not work['missing']:
        return reply(result['summary'])
    prompts={'place':'어느 시도·시군구의 주택을 비교할까요?',
             'basis':'같은 실내온도를 유지하는 경우와 같은 유효열량(kWh)을 공급하는 경우 중 어떤 비교가 필요하신가요?',
             'fuel_tariff':'난방 연료 변동단가를 원/kWh로 알려주세요. 기준과 대안에 같은 단가를 적용합니다.',
             'weather':'서울은 기상청 서울 108 일평균기온을 공통 외기 대용으로 선택할 수 있습니다. 현장 거주일 난방도일이 있다면 전후 값을 알려주세요.',
             'before':'공사 전·후 검침 시작일과 종료일(YYYY-MM-DD)을 각각 알려주세요.',
             'before_empty':'공사 전·후 빈집 날짜를 각각 알려주세요. 빈집이 없는 기간은 없음이라고 말씀해주세요.',
             'after_empty':'공사 후 빈집 날짜를 알려주세요. 없었다면 없음이라고 말씀해주세요.',
             'before_gas':'두 기간의 거주일 난방 가스량을 같은 단위(kWh 또는 m³)로 알려주세요. 취사·급탕·빈집 사용량은 빼 주세요.'}
    key=work['missing'][0]
    missing=' · '.join(FIELDS.get(k,('외기 대용 선택',''))[0] for k in work['missing'][:2])
    prompt=prompts.get(key) or f'확인할 값은 {missing}입니다. 해당 값을 알려주세요.'
    return reply(result['summary'],prompt)
