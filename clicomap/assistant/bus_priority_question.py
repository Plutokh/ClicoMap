"""Bind bus-priority questions to the intended corridor, period and vehicle group."""

from copy import deepcopy
import re

from clicomap.planning.bus_priority import FIELDS, PHASES, validate_value
from clicomap.reporting.bus_priority import KIND, build

from .conversation_state import archive_result
from .extraction_grounding import positive_species
from .provider import ProviderError
from .region_intake import city_label, resolve
from .source_selection import select


OPEN = re.compile(r'버스[^.!?\n]{0,12}우선\s*신호|우선\s*신호[^.!?\n]{0,12}버스')
OBS = re.compile(r'(?:창원|원이대로).{0,36}(?:공개|관측|보고서|참고|비교)|(?:공개|관측|참고).{0,25}(?:창원|원이대로)')
BACK = re.compile(r'(?:수원|기존|원래|우선신호).{0,16}(?:계산|시범|시나리오).{0,20}(?:돌아|이어)|계산으로\s*돌아')
RESET = re.compile(r'새\s*질문|처음부터|다른\s*정책으로')
PASSENGER = re.compile(r'승용차[^.!?\n]{0,23}(?:신호\s*대기|지체|공회전)|일반\s*차량[^.!?\n]{0,18}(?:신호\s*대기|공회전)')
ZERO_IDLE = re.compile(r'추가\s*(?:엔진\s*가동\s*)?공회전(?:은|이)?\s*(?:없(?:어요|습니다)|발생하지\s*않)')
MEAN = re.compile(r'평균\s*속도(?:만|밖에)|순간\s*가\s*[··ㆍ/-]?\s*감속|가감속.{0,12}(?:없|해석)|평균.{0,12}민감도')
SEGMENT = re.compile(r'(?:대상\s*)?(?:노선|구간)\s*(?:은|는|이|가|:|=)\s*([\w가-힣→~\-· ]{2,65}?)(?=[.!?\n,;]|$)|(?:대상\s*)?(?:노선|구간)\s+(\d{1,4}(?:[-A-Za-z0-9]{0,5})\s*번(?:\s*(?:상행|하행|동행|서행|남행|북행))?)')
PERIOD = re.compile(r'(?:전후\s*)?(?:공통\s*)?(?:비교|평가)\s*기간\s*(?:은|는|:|=)?\s*(20\d{2}\s*년\s*(?:0?[1-9]|1[0-2])\s*월(?:\s*(?:0?[1-9]|[12]\d|3[01])\s*일)?|20\d{2}-\d{2}(?:-\d{2})?|\d+\s*(?:일|개월|주|년))')
MONTH = re.compile(r'(?:대형\s*)?(?:경유\s*버스\s*)?제작(?:연월|월|년월)?\s*(?:은|는|:|=)?\s*(20\d{2}|19\d{2})\s*(?:년\s*(0?[1-9]|1[0-2])\s*월|-(0[1-9]|1[0-2])(?!\d))')
YEAR = re.compile(r'(?:평가연도|열화\s*평가\s*연도)\s*(?:은|는|:|=)?\s*(20\d{2}|19\d{2})\s*년?')
NUM = r'-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
SEP = r'\s*(?:은|는|을|를|이|가|:|=)?\s*'
SIDE_WORDS = {'before':r'(?:시행\s*전|기준(?:안)?|변경\s*전|적용\s*전)',
              'after':r'(?:시행\s*후|정책(?:안)?|변경\s*후|적용\s*후)'}
FUEL_WORDS = {'diesel':r'(?:대형\s*)?경유\s*버스', 'electric':r'전기\s*버스'}
PHASE_INPUTS = {f'{phase}_{key}':(prefix+r'\s*(?:경유\s*버스\s*|버스\s*)?'+label,unit)
                for phase,prefix in SIDE_WORDS.items()
                for key,(label,unit) in {'speed':(r'(?:평균\s*)?속도',r'km\s*/\s*h|㎞/h'),
                                         'factor':(r'(?:NOx\s*)?배출\s*계수',r'g\s*/\s*km')}.items()}
PASSENGER_INPUTS = {
    'car_count':(r'(?:영향을\s*받은\s*)?승용차\s*(?:영향\s*)?통행(?:량|\s*수)?',r'건|대'),
    'car_idle_seconds':(r'(?:승용차\s*)?(?:1대당\s*|대당\s*)?추가\s*(?:엔진\s*(?:가동|켜진?)\s*)?공회전(?:\s*시간)?',r'초(?:\s*/\s*대)?'),
    'car_idle_factor':(r'(?:승용차\s*)?(?:NOx\s*)?공회전\s*(?:배출\s*)?계수',r'g\s*/\s*(?:h|시간)'),
}
for phase,prefix in {**SIDE_WORDS,'common':r'(?:전후\s*)?공통'}.items():
    for fuel,name in FUEL_WORDS.items():
        PHASE_INPUTS[f'{phase}_{fuel}']=(prefix+r'\s*'+name+r'\s*(?:VKT|주행거리|누적거리)?',r'km|㎞')
        PHASE_INPUTS[f'{phase}_{fuel}_reverse']=(name+r'\s*'+prefix+r'\s*(?:VKT|주행거리|누적거리)?',r'km|㎞')


def _profiles(text):
    parts={}
    for phase,prefix in SIDE_WORDS.items():
        profile=re.search(prefix+r'\s*(?:경유\s*버스\s*)?속도(?:대|별|\s*구간)*\s*(?:VKT|주행거리)\s*비중\s*[:=]?\s*([^;\n]+)',text,re.I)
        if not profile:
            continue
        body=re.split(r'\s*(?=시행\s*[전후]|기준안|정책안|변경\s*[전후]|적용\s*[전후])',profile[1],maxsplit=1)[0]
        matches=list(re.finditer(rf'({NUM})\s*km\s*/\s*h\s*[=:]?\s*({NUM})\s*%',body,re.I))
        if not matches:
            raise ValueError('속도와 주행거리 비중을 “10km/h 50%, 30km/h 50%”처럼 알려주세요.')
        rows = [dict(speed_kmh=float(match[1].replace(',','')),vkt_share=float(match[2].replace(',',''))/100) for match in matches]
        if len(rows)>20 or len({row['speed_kmh'] for row in rows})!=len(rows) or abs(sum(row['vkt_share'] for row in rows)-1)>1e-9:
            raise ValueError('서로 다른 속도대로 최대 20개까지 입력하며 주행거리 비중 합은 100%로 맞춰 주세요.')
        for row in rows:
            if not 0<=row['vkt_share']<=1:
                raise ValueError('속도대별 주행거리 비중은 0~100% 범위로 알려주세요.')
            validate_value(phase+'_speed',row['speed_kmh'])
        quote=text[profile.start():profile.start(1)+matches[-1].end()]
        parts[phase+'_bins']=rows,quote
    return parts


def _numeric(text):
    recognized={}
    for key,(pattern,unit) in {**PHASE_INPUTS,**PASSENGER_INPUTS}.items():
        for match in re.finditer(rf'{pattern}{SEP}({NUM})\s*(?:{unit})(?![\dA-Za-z/]|\.\d)',text,re.I):
            base=key.removesuffix('_reverse')
            if base in recognized or re.match(r'\s*(?:[~∼–]|이상|이하|말고|(?:이|가)?\s*아니라|에서\s*\d)',text[match.end():]):
                raise ValueError('조건마다 적용할 최종 값 하나를 알려주세요.')
            value=float(match[1].replace(',',''))
            canonical=base.replace('common_','before_')
            validate_value(canonical,value)
            recognized[base]=(int(value) if base=='car_count' else value,match[0])
    return recognized


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old=previous or new_state()
    active=old.get('route')==KIND and not RESET.search(text)
    public=OBS.search(text) if re.search(r'원이대로|S\s*-?\s*BRT|간선급행|우선\s*신호',text,re.I) else None
    opening=OPEN.search(text)
    if not (active or public or opening):
        return None
    saved=deepcopy(old['fields']) if active else {}
    back=BACK.search(text) if active else None
    mode='observations' if public or saved.get('mode')=='observations' and not (back or opening) else 'scenario'
    place_code,issue=resolve(text,regions)
    city=city_label(text,regions)
    state=deepcopy(old)
    archive_result(state)
    state.update(route=KIND,fields=saved,revision=old['revision']+1,result=None,clarification=None,
                 interpreter='local',extraction={},question=(((old.get('question') or '')+'\n추가 조건: ' if active else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])
    state.pop('view_request',None)
    state.pop('pending_recheck',None)

    def reply(note,prompt=None):
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=[],reason='같은 노선·기간·차량군을 기준으로 확인합니다.')
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(note,prompt)))))
        return state

    ideas=[]

    def add(key,value,quote,label=None):
        ideas.append(dict(key=key,value=value,quote=quote,label=label or FIELDS[key][0]))

    if mode=='observations':
        if public:
            add('mode',mode,public[0],'창원 공개 관측 조회')
        if direction:=re.search(r'상행|하행',text):
            add('obs_direction',direction[0],direction[0],'방향')
        if peak:=re.search(r'오전|오후',text):
            add('obs_peak',peak[0]+' 첨두',peak[0],'시간창')
    else:
        if opening or back:
            add('mode',mode,(opening or back)[0],'가정한 우선신호 평가')
        if place_code or city:
            name,quote=city if city and not place_code else (next(row['name'] for row in regions if row['code']==place_code),text)
            add('place',name,quote)
        if segment:=SEGMENT.search(text):
            add('segment',(segment[1] or segment[2]).strip(),segment[0])
        if period:=PERIOD.search(text):
            add('period',period[1].strip(),period[0])
        if model:=MONTH.search(text):
            add('model_month',f'{model[1]}-{int(model[2] or model[3]):02}',model[0])
        if year:=YEAR.search(text):
            add('inventory_year',int(year[1]),year[0])
        elif period and re.match(r'20\d{2}',period[1]):
            add('inventory_year',int(period[1][:4]),period[0])
        if all(re.search(term,text) for term in ('전기','경유')):
            add('mixed',True,text,'전기·경유 혼합 버스')
        if passenger:=PASSENGER.search(text):
            add('car_scope',True,passenger[0],'승용차 추가 공회전 포함')
        if mean:=MEAN.search(text):
            add('mean_review',True,mean[0],'평균속도 해석 경계')
        species=positive_species(text)
        if (opening or ideas or active and re.match(r'\s*PM\s*(?:2\.5|10)',text,re.I)) and species and 'NOx' not in species:
            return reply('', '이 우선신호 계산은 같은 조건의 NOx 배기관 배출을 비교합니다. PM2.5와 비배기관은 별도 계수가 필요합니다.')
        try:
            nums=_numeric(text)
            if zero:=ZERO_IDLE.search(text):
                if 'car_idle_seconds' in nums and nums['car_idle_seconds'][0]!=0:
                    raise ValueError('대당 추가 공회전에 적용할 최종 초를 하나 알려주세요.')
                nums.setdefault('car_idle_seconds',(0,zero[0]))
            for key,(value,quote) in {**nums,**_profiles(text)}.items():
                canonical=key.replace('common_','before_')
                add(key,value,quote,'전후 공통 '+FIELDS[canonical][0][5:] if key.startswith('common_') else FIELDS[key][0])
            if set(nums)&PASSENGER_INPUTS.keys() and not any(row['key']=='car_scope' for row in ideas):
                quote=next(nums[key][1] for key in PASSENGER_INPUTS if key in nums)
                add('car_scope',True,quote,'승용차 추가 공회전 포함')
        except ValueError as error:
            return reply('',str(error))
        if issue and opening and not city and not place_code:
            return reply('',str(issue))
    if not ideas:
        return None
    try:
        selected=select(text,ideas,'이번 질문에서 지정한 우선신호의 노선·기간·차량군·앞뒤 수치를 원문 그대로 확인하세요.',config) if config else []
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply(str(error),'바꿀 조건을 다시 알려주거나 입력 체크리스트에서 적용해 주세요.')
    updates={row['key']:row['value'] for row in ideas}
    working=deepcopy(saved)
    if mode=='scenario' and any(key in updates and key in working and working[key]!=updates[key] for key in ('place','segment','period')):
        for key in tuple(working):
            if key not in ('place','segment','period','mode','mixed','mean_review','car_scope'):
                working.pop(key)
    for fuel in FUEL_WORDS:
        if (common:='common_'+fuel) in updates:
            if any(phase+'_'+fuel in updates and updates[phase+'_'+fuel]!=updates[common] for phase in PHASES):
                return reply('', '전후 공통 거리와 전후별 거리가 다릅니다. 적용할 거리 기준 하나를 골라 주세요.')
            for phase in PHASES:
                updates[phase+'_'+fuel]=updates[common]
            del updates[common]
    for phase in PHASES:
        speed,bins,rate=(f'{phase}_{key}' for key in ('speed','bins','factor'))
        if speed in updates and bins not in updates:
            working.pop(bins,None)
        if bins in updates and speed not in updates:
            working.pop(speed,None)
        if (speed in updates or bins in updates or 'model_month' in updates and working.get('model_month')!=updates['model_month']) and rate not in updates:
            working.pop(rate,None)
    working.update(updates,mode=mode)
    try:
        result=build(working,state['question'])
    except (OSError,ValueError) as error:
        return reply('',str(error))
    state.update(fields=working,result=result)
    if selected:
        state['interpreter']='compatible_llm'
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
                                 proposals=[dict(key=row['label'],value=row['value'],quote=row['quote'],status='accepted',
                                                 reason='원문과 비교 조건을 확인') for row in selected])
    missing=result['document']['work']['missing']
    if missing:
        label=' · '.join(FIELDS[key][0]+(f"({FIELDS[key][1]})" if FIELDS[key][1] else '') for key in missing[:2])
        return reply(result['summary'],label+'을 알려주세요.')
    return reply(result['summary'])
