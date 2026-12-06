"""Ground tourist shuttle input edits in the current user turn."""

from copy import deepcopy
import re

from clicomap.planning.tourist_shuttle import FIELDS, INTEGER, KIND, PARKING, survey, validate
from clicomap.reporting.tourist_shuttle import build, has_beach_reference
from .conversation_state import archive_result
from .extraction_grounding import ALIASES, MONEY_NUM, number_value, positive_species
from .provider import ProviderError
from .region_intake import resolve
from .source_selection import select


OPEN = re.compile(r'셔틀')
CONTEXT = re.compile(r'관광|해수욕장|성수기|(?:주말|매일).{0,6}(?:무료|유료)')
RESET = re.compile(r'새\s*(?:질문|대화)|처음부터|다른\s*정책으로')
VALIDATE = re.compile(r'검증|전환\s*실적|주차.{0,8}(?:이용량|입차|입출차)|승객\s*집계')
SCENARIO = re.compile(r'(?:대안|비용|운행)\s*비교.{0,5}돌아|(?:운영|운행)\s*계산.{0,5}돌아|월별.{0,30}(?:그래프|순감축|예상)')
PAUSE = re.compile(r'비수기.{0,80}(?:휴업|쉬|중단|고려한\s*계절)|성수기만\s*(?:유료\s*)?운행')
MONTH_SPAN = r'(0?[1-9]|1[0-2])\s*월?(?:\s*(?:~|–|−|-|부터)\s*(0?[1-9]|1[0-2])\s*월|\s*월)'
MONTHS = re.compile(r'성수기(?:\s*월\s*범위)?\s*(?:는|를|:|=)?\s*'+MONTH_SPAN)
SHORT_MONTHS = re.compile(r'^(?:(?:20\d{2}|21\d{2})\s*년\s*[,·]?\s*)?'+MONTH_SPAN+r'\s*(?:입니다|이요|로|으로|요)?[.!? ]*$')
YEAR = re.compile(r'(?:평가\s*(?:연도|기간)|대상\s*연도)\s*(?:는|:|=)?\s*(20\d{2}|21\d{2})\s*년?|(?<!\d)(20\d{2}|21\d{2})\s*년\s*(?:기준|연간|전체|으로\s*평가)')
SHORT_YEAR = re.compile(r'^((?:20|21)\d{2})\s*년(?=\s*(?:[,·]|[0-9]|입니다|이요|로|으로|요|[.!?]?$))')
PUBLIC_SEASON = re.compile(r'(?:해운대\s*해수욕장\s*)?(?:2025\s*년?\s*)?(?:공개\s*)?개장\s*(?:기간|달력|일자)(?:을|를)?\s*(?:성수기|시즌)\s*(?:의\s*)?(?:대용|기준으로\s*적용)')
ELECTRIC = re.compile(r'(?:(?:\d+\s*인승\s*)?(?:순수\s*)?전기\s*(?:셔틀|차(?:량)?|버스)|셔틀(?:은|는|이)\s*(?:순수\s*)?전기로)')
LISTED = re.compile(r'(?<!\d)(\d{1,3})\s*인승')
CONVENTIONAL = re.compile(r'셔틀(?:은|는|을)?\s*(?:경유|휘발유|LPG|CNG)\s*(?:차량|버스|셔틀)')
APPLY_SURVEY = re.compile(r'(?:설문|조사)(?:의)?\s*(?:승용차\s*대체\s*)?비중(?:을|를)?\s*(?:(?:(?:두\s*)?(?:계산|대안|시나리오)에|공통으로)\s*)?적용')
MATCHED = re.compile(r'동일한\s*기간·요일·시간대·집계\s*기준|같은\s*기간·요일·시간대·집계\s*기준')
SEP = r'\s*(?:은|는|을|를|이|가|:|=)?\s*'
NUM = r'-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
END = r'(?![A-Za-z\d/]|\.\d)'
FORM = {
    'seats':(r'(?:운전자\s*제외\s*)?(?:실제\s*)?승객\s*정원',r'명|석'),
    'runs':(r'(?:하루|일일|1일)\s*(?:합계\s*)?편도\s*(?:운행|출발)(?:\s*횟수)?',r'회'),
    'free_peak':(r'(?:주말\s*)?무료(?:안|\s*셔틀)?\s*성수기\s*(?:하루|일일)\s*(?:예상\s*)?수요',r'인통행|명'),
    'paid_peak':(r'(?:매일\s*)?유료(?:안|\s*셔틀)?\s*성수기\s*(?:하루|일일)\s*(?:예상\s*)?수요',r'인통행|명'),
    'off':(r'비수기(?:의)?\s*수요(?:\s*비율)?\s*(?:(?:가|는)\s*)?(?:성수기(?:의|\s*대비)?\s*)?',r'%'),
    'car_share':(r'(?:탑승(?:자)?\s*중\s*)?승용차\s*(?:대체|전환)\s*(?:비중|비율|율)',r'%'),
    'occupancy':(r'(?:운전자\s*포함\s*)?승용차\s*(?:평균\s*)?탑승(?:\s*인원|\s*정원)?',r'명\s*/\s*대|명'),
    'car_km':(r'(?:대체\s*)?(?:차량\s*통행당|승용차\s*(?:대당|건당)|통행당)\s*(?:평균\s*)?회피\s*거리',r'km(?:\s*/\s*건)?'),
    'factor':(r'승용차\s*(?:직접\s*)?(?:배기관\s*)?(?:(?:'+r'|'.join(ALIASES.values())+r')\s*)?배출\s*계수',r'g\s*/\s*km'),
    'run_km':(r'셔틀\s*편도\s*운행\s*거리',r'km'),
    'bus_factor':(r'셔틀\s*(?:직접\s*)?(?:배기관\s*)?배출\s*계수',r'g\s*/\s*km'),
    'survey_total':(r'유효\s*(?:탑승|승객)\s*(?:설문|조사)',r'인통행|건'),
    'survey_car':(r'(?:설문|조사)\s*(?:중\s*)?승용차\s*(?:대체|전환)',r'인통행|건'),
    **{key:(re.sub(r' ',r'\\s*',label),r'대') for key,label in PARKING.items()},
}
MONEY = {key:r'\s*'.join(FIELDS[key][0].split()) for key in ('free_fixed','paid_fixed','free_day','paid_day','fare','budget')}
UNRESOLVED_CHANGE = re.compile(r'\s*(?:~|–|(?:이|가)?\s*아니라|말고|에서\s*\d|또는|이상|이하)')


def _numbers(text):
    found={}
    for key,(label,unit) in {**FORM,**{key:(label,'원') for key,label in MONEY.items()}}.items():
        digits=MONEY_NUM if key in MONEY else NUM
        expression=rf'{label}{SEP}({digits})\s*(?:{unit}){END}'
        for match in re.finditer(expression,text,re.I):
            token=match[1]
            quote=match[0]
            correction=re.match(rf'\s*에서\s*({digits})\s*(?:{unit})(?:으)?로',text[match.end():],re.I)
            if correction:
                token=correction[1]
                quote+=correction[0]
            elif UNRESOLVED_CHANGE.match(text[match.end():]):
                raise ValueError(FIELDS[key][0]+'에 적용할 최종 값 하나를 알려주세요.')
            value=number_value(token)
            validate(key,value)
            if key in found and found[key][0]!=value:
                raise ValueError(FIELDS[key][0]+'에 적용할 최종 값 하나를 알려주세요.')
            found[key]=(int(value) if key in INTEGER else value,quote)
    return found


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old=previous or new_state()
    opening=bool(OPEN.search(text) and CONTEXT.search(text))
    active=old.get('route')==KIND and not RESET.search(text)
    if not (active or opening):
        return None
    if active and not (opening or OPEN.search(text)) and re.search(r'보일러|가동\s*제한|여과집진|공사장|육상전력|도로\s*청소',text):
        return None
    code,issue=resolve(text,regions)
    place=next((row['name'] for row in regions if row['code']==code),None)
    prior=deepcopy(old['fields']) if active else {}
    mode=prior.get('mode','scenario')
    state=deepcopy(old)
    archive_result(state)
    state.update(route=KIND,fields=prior,revision=old['revision']+1,result=None,clarification=None,
                 interpreter='local',extraction={},question=(((old.get('question') or '')+'\n추가 조건: ' if active else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])
    state.pop('view_request',None)
    state.pop('pending_recheck',None)

    def reply(note,prompt=None):
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=[],reason='같은 운행 범위의 값을 사용합니다.')
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(note,prompt)))))
        return state

    ideas=[]

    def add(key,value,quote,label=None):
        ideas.append(dict(key=key,value=value,quote=quote,label=label or FIELDS[key][0]))

    if place:
        name=place.split()[-1]
        mention=re.search(re.escape(name),text)
        add('place',place,mention[0] if mention else text)
    if issue and not (place or prior.get('place')) and opening:
        return reply('',str(issue))
    switched=SCENARIO.search(text) or APPLY_SURVEY.search(text)
    check=VALIDATE.search(text)
    paused=PAUSE.search(text)
    if switched or paused or opening and not check:
        mode='scenario'
        hit=switched or paused or OPEN.search(text)
        add('mode',mode,hit[0],'관광 셔틀 운행 대안')
    elif check:
        mode='validation'
        add('mode',mode,check[0],'현장 전환 검증')
    if paused:
        add('pause',True,paused[0],'비수기 휴업 대안')
    if re.search(r'비수기\s*휴업\s*(?:대안(?:은|을)?\s*)?(?:빼|제외)',text):
        ideas=[row for row in ideas if row['key']!='pause']
        add('pause',False,text,'비수기 휴업 대안 제외')
    y=YEAR.search(text) or (SHORT_YEAR.search(text) if active else None)
    year=next(filter(None,y.groups())) if y else None
    if year:
        add('year',int(year),y[0])
    if months:=MONTHS.search(text) or (SHORT_MONTHS.match(text) if active else None):
        left,right=int(months[1]),int(months[2] or months[1])
        if right<left:
            return reply('', '한 평가연도 안에서 성수기 시작 월부터 끝 월 순서로 알려주세요.')
        add('peak',list(range(left,right+1)),months[0])
    if ref:=PUBLIC_SEASON.search(text):
        if months or not has_beach_reference(place or prior.get('place')):
            return reply('', '해운대구 2025년 공개 개장기간과 직접 지정한 성수기 월 중 적용할 한 가지를 알려주세요.')
        if (int(year) if year else prior.get('year',2025))!=2025:
            return reply('', '평가연도가 2025년이면 공개 개장기간을 적용할 수 있습니다. 다른 평가연도라면 성수기 월을 알려주세요.')
        add('public_season',True,ref[0],'공표 개장일을 성수기 대용으로 적용')
    if fuel:=ELECTRIC.search(text):
        if re.search(r'\s*(?:가\s*)?(?:아니|말고)|\s*와\s*경유',text[fuel.end():]):
            return reply('', '비교하는 두 안에 적용할 셔틀 동력 방식을 알려주세요.')
        add('electric',True,fuel[0],'순수 전기 셔틀')
    elif fuel:=CONVENTIONAL.search(text):
        add('electric',False,fuel[0],'내연기관 셔틀')
    if (listed:=LISTED.search(text)) and OPEN.search(text):
        add('listed_seats',int(listed[1]),listed[0],'차량 표기 정원')
    species=list(dict.fromkeys(positive_species(text)))
    if len(species)>1 and mode=='scenario':
        return reply('', '각 물질의 배출계수를 섞지 않도록 먼저 계산할 한 물질을 알려주세요.')
    if species and mode=='scenario':
        mention=re.search(ALIASES[species[0]],text,re.I)
        add('species',species[0],mention[0])
    if (matched:=MATCHED.search(text)) and not re.search(r'다릅|다르|아니|확인\s*필요|맞나요|인가요|\?',text[matched.end():]):
        add('matched',True,matched[0],'시행 전후 대조 주차장 집계 기준 일치')
    try:
        numbers=_numbers(text)
        for key,(value,quote) in numbers.items():
            add(key,value,quote)
        if apply:=APPLY_SURVEY.search(text):
            if 'car_share' in numbers or place and place!=prior.get('place'):
                return reply('', '직접 입력한 비중과 같은 지역의 기존 조사 중 하나만 선택해 주세요.')
            if not re.search(r'두\s*(?:대안|안)|공통으로',text):
                return reply('', '이 조사 비중을 두 대안에 같은 비율로 적용할까요? 다르면 대안별 조사 범위를 알려주세요.')
            share,_,_=survey(prior)
            if share is None:
                return reply('', '먼저 해당 대안의 유효 탑승 조사와 승용차 대체 인통행을 알려주세요.')
            add('car_share',share,apply[0],'사용자가 적용을 선택한 같은 지역 조사 비중')
    except ValueError as error:
        return reply('',str(error))
    if not ideas:
        return None
    try:
        selected=select(text,ideas,'이번 셔틀 비교에서 바꾼 기간·운행·수요·검증 조건을 확인하세요.',config) if config else []
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply(str(error),'바꿀 조건을 다시 말씀하시거나 입력 체크리스트에서 적용해 주세요.')
    updates={row['key']:row['value'] for row in ideas}
    working={} if place and prior.get('place') and place!=prior['place'] else deepcopy(prior)
    if months or 'year' in updates and updates['year']!=working.get('year'):
        working.pop('public_season',None)
    if ref:
        working.pop('peak',None)
    if 'year' in updates:
        working.pop('year_from_public',None)
    if 'species' in updates and updates['species']!=working.get('species'):
        for key in ('factor','bus_factor'):
            working.pop(key,None)
    if 'electric' in updates and updates['electric']!=working.get('electric'):
        working.pop('bus_factor',None)
    if 'car_share' in updates:
        working.pop('survey_basis',None)
        if apply:
            working['survey_basis']=[prior['survey_car'],prior['survey_total']]
    if not working.get('year') and ref:
        working['year']=2025
        working['year_from_public']=True
    working.update(updates,mode=mode)
    try:
        if working.get('survey_basis') and updates.keys() & {'survey_total','survey_car'}:
            working['car_share']=survey(working)[0]
            working['survey_basis']=[working['survey_car'],working['survey_total']]
        result=build(working,state['question'])
    except (ValueError,OSError) as error:
        return reply('',str(error))
    state.update(fields=working,result=result)
    if selected:
        state['interpreter']='compatible_llm'
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
                                 proposals=[dict(key=row['label'],value=row['value'],quote=row['quote'],status='accepted',
                                                 reason='이번 문장에서 적용 요청 확인') for row in selected])
    missing=result['document']['work']['missing']
    if missing:
        prompts={'place':'어느 시도와 시군구에서 비교할까요?',
                 'year':'평가연도와 성수기 월을 알려주세요. 예를 들어 2027년, 7~8월입니다.',
                 'peak':'성수기는 몇 월부터 몇 월까지인가요?',
                 'seats':'운전자를 뺀 실제 승객 정원(명)과 모든 셔틀의 하루 편도 운행 횟수를 알려주세요.',
                 'survey_total':'셔틀이 없을 때의 이동수단을 물은 유효 탑승 조사와, 그중 승용차를 이용했을 건수를 알려주세요.',
                 'matched':'시행 전후·대조 주차장의 입차 집계에서 같은 기간·요일·시간대·집계 기준을 사용했나요?'}
        hint=prompts.get(missing[0]) or ' · '.join(FIELDS[key][0]+(f'({FIELDS[key][1]})' if FIELDS[key][1] else '') for key in missing[:2] if key in FIELDS)+'을 알려주세요.'
        if missing[0]=='year' and has_beach_reference(working.get('place')):
            hint+=' 2025년을 평가한다면 공개 개장기간을 성수기 대용으로 선택할 수 있습니다.'
        return reply(result['summary'],hint)
    return reply(result['summary'])
