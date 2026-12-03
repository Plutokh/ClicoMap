"""Ground follow-up edits to bus and workplace cycling scenarios."""

from copy import deepcopy
import re

from clicomap.planning.commute_cycling import FIELDS, INTEGER, MONTH_FIELDS, validate
from clicomap.reporting.commute_cycling import KIND, NEED, build

from .conversation_state import archive_result
from .extraction_grounding import ALIASES, MONEY_NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


BIKE = re.compile(r'자전거|타슈')
BUS = re.compile(r'버스|배차\s*간격')
RESET = re.compile(r'새\s*(?:질문|대화)|처음부터|다른\s*정책으로')
COHORT = re.compile(r'(?:공단|산단|산업단지|사업장|참여\s*기업)\s*(?:소속\s*)?(?:종사자|직원|근로자)(?:만|로|을|를)?')
MONTH = re.compile(r'(?<!\d)(?:(20\d{2})\s*년\s*(0?[1-9]|1[0-2])\s*월|(20\d{2})-(0[1-9]|1[0-2])(?!\d))')
MONTH_ONLY = re.compile(r'(?<!\d)(0?[1-9]|1[0-2])\s*월')
PERIOD = re.compile(r'(?<![\d.])(?:[1-9]\d?\s*(?:년|개월|주)|[1-9]\d{0,2}\s*일)\s*(?:동안|간)|한\s*달')
TAKE_STATION = re.compile(r'(?:대전\s*133|관측소|기상청|날씨누리)[^.!?\n]{0,35}(?:월\s*[~∼–~−-]\s*금|평일)[^.!?\n]{0,24}(?:대용|가정|적용)')
TAKE_COST = re.compile(r'(?:타슈|대전\s*공영자전거)[^.!?\n]{0,35}(?:단가|운영경비|운영비|평균)[^.!?\n]{0,18}(?:대용|가정|적용)')
LOOKUP = re.compile(r'강수|우천|비\s*(?:가\s*)?오|비\s*없는|비가\s*없는|근무일|유지율')
TO_SURVEY = re.compile(r'(?:이전|기존|종전)\s*(?:이동|교통)?\s*수단|도보.{0,15}전환|유효\s*조사\s*통행')
TO_EMISSIONS = re.compile(r'배출|통행당\s*회피\s*거리|추가\s*버스\s*주행')
TO_COMPARE = re.compile(r'공통\s*예산|같은\s*예산|예산.{0,18}(?:비교|돌아)|증차.{0,20}(?:대안|지출)|자전거.{0,12}지출')
OPERATING = re.compile(r'운영비\s*(?:기준|한도|예산)(?:으로|로)?')
PROJECT_COST = re.compile(r'(?:설치비를?\s*포함|전체\s*사업비\s*(?:기준|한도))')
NUM = r'-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
SEP = r'\s*(?:은|는|을|를|이|가|:|=)?\s*'
MONEY = {
    'budget':r'(?:공통\s*)?예산(?:\s*한도)?',
    'bus_cost':r'버스(?:\s*증차)?(?:안)?\s*(?:지출|비용|사업비)',
    'bike_cost':r'(?:사업장\s*)?자전거(?:\s*지원)?(?:안)?\s*(?:지출|비용|사업비)',
}
COMPARE_INPUT = {
    'bike_rentals':(r'(?:계획\s*기간\s*)?(?:자전거|타슈)\s*(?:이용|대여)(?:\s*건수)?',r'회|건'),
    'bus_replaced':(r'(?:버스\s*)?증차(?:안|로)?\s*(?:대체한|대체)\s*승용차\s*(?:차량)?\s*통행',r'건'),
    'bike_replaced':(r'자전거(?:안|로)?\s*(?:대체한|대체)\s*승용차\s*(?:차량)?\s*통행',r'건'),
}
MONTH_INPUT = {
    'workdays':(r'(?:실제\s*)?근무일(?:수)?',r'일'),
    'wet_days':(r'(?:근무일\s*중\s*)?비\s*(?:가\s*)?(?:온|오는)\s*(?:근무일|날)',r'일'),
    'dry_rides':(r'(?:비\s*(?:가\s*)?없는\s*날|맑은\s*날|건조일)\s*(?:자전거\s*)?(?:하루\s*)?(?:자전거\s*)?이용',r'건(?:\s*/\s*일)?'),
    'wet_retained':(r'(?:비\s*(?:가\s*)?(?:온|오는)\s*날|우천일)\s*(?:이용\s*)?(?:유지율|유지\s*비율)',r'%'),
}
SURVEY_INPUT = {'survey':(r'(?:유효\s*)?조사\s*통행(?:량|\s*합계)?',r'인통행|건'),
                **{'prior_'+key:(label+r'\s*(?:(?:에서\s*)?(?:전환|이동)(?:한\s*)?(?:인통행|통행)?|출신\s*통행)',r'인통행|건')
                   for key,label in (('car',r'승용차'),('walk',r'도보'),('transit',r'대중교통'),('other',r'그\s*밖의\s*수단'))}}
EMISSION_INPUT = {
    'occupancy':(r'(?:전환\s*전\s*)?승용차\s*(?:평균\s*)?탑승(?:\s*인원)?',r'명(?:\s*/\s*대)?'),
    'trip_km':(r'(?:대체\s*차량통행\s*)?(?:건당|통행당)\s*(?:평균\s*)?회피\s*거리',r'km(?:\s*/\s*건)?'),
    'car_factor':(r'승용차\s*배출\s*계수',r'g\s*/\s*km'),
    'bus_car_km':(r'증차안\s*(?:회피|줄어든)\s*승용차\s*주행(?:거리)?',r'km'),
    'bus_added_km':(r'(?:증차안\s*)?추가\s*버스\s*주행(?:거리)?',r'km'),
    'bus_factor':(r'버스\s*배출\s*계수',r'g\s*/\s*km'),
}


def _window(text, previous):
    matches=list(MONTH.finditer(text))
    distinct={match[0] for match in matches}
    if len(distinct)>1:
        raise ValueError('한 번에 한 달의 조건을 적용합니다. 비교할 첫 연도와 월을 알려주세요.')
    if matches:
        match=matches[0]
        return f'{match[1] or match[3]}-{int(match[2] or match[4]):02}',match[0]
    if previous and (match:=MONTH_ONLY.search(text)):
        return previous[:4]+f'-{int(match[1]):02}',match[0]
    return None


def _inputs(text,mode):
    matchers = (COMPARE_INPUT if mode=='compare' else MONTH_INPUT if mode=='weather' else
                SURVEY_INPUT if mode=='survey' else {**SURVEY_INPUT,**EMISSION_INPUT})
    found = [(key,match[1],match) for key,(label,unit) in matchers.items()
             for match in re.finditer(rf'{label}{SEP}({NUM})\s*(?:{unit})(?![A-Za-z\d/]|\.\d)',text,re.I)]
    if mode=='compare':
        found.extend((key,match[1]+match[2],match) for key,label in MONEY.items()
                     for match in re.finditer(rf'(?<![가-힣]){label}{SEP}({MONEY_NUM})\s*(억\s*원|만\s*원|원)',text))
    accepted = {}
    for key,token,match in found:
        if key in accepted or re.match(r'\s*(?:[~∼–]|이상|이하|말고|(?:이|가)?\s*아니라|에서\s*\d)',text[match.end():]):
            raise ValueError(FIELDS[key][0]+'의 최종 값 하나를 알려주세요.')
        value=number_value(token.replace('원',''))
        validate(key,value)
        accepted[key]=(int(value) if key in INTEGER else value,match[0])
    return accepted


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old=previous or new_state()
    active=old.get('route')==KIND and not RESET.search(text)
    opening=bool(BIKE.search(text) and BUS.search(text) and re.search(r'통근|출퇴근|사업장|공단|증차',text))
    if not (opening or active):
        return None
    region,issue=resolve(text,regions)
    region_name=next((row['name'] for row in regions if row['code']==region),None)
    fields=deepcopy(old['fields']) if active else {}
    mode=fields.get('mode','compare')
    # Explicit requests may change the view. Field-only corrections keep the current view.
    markers = [('emissions',TO_EMISSIONS),('weather',LOOKUP),('survey',TO_SURVEY),('compare',TO_COMPARE)]
    mode_hit=next(((name,hit[0]) for name,pattern in markers if (hit:=pattern.search(text))),None)
    if mode_hit and (mode_hit[0] not in ('survey','compare') or mode not in ('emissions','weather') or opening
                     or re.search(r'돌아|비교|조사.*어떻|보여|전환\s*비중',text)):
        mode=mode_hit[0]
    else:
        mode_hit = None
    state=deepcopy(old)
    archive_result(state)
    state.update(route=KIND,fields=fields,revision=old['revision']+1,result=None,clarification=None,
                 interpreter='local',extraction={},question=(((old.get('question') or '')+'\n추가 조건: ' if active else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])
    state.pop('view_request',None)
    state.pop('pending_recheck',None)

    def reply(note,prompt=None):
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=[],reason='평가 범위에 맞는 값을 확인합니다.')
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(note,prompt)))))
        return state

    items=[]

    def add(key,value,quote,label):
        items.append(dict(key=key,value=value,quote=quote,label=label))

    if region_name:
        # The resolver validated the region catalogue. Keep the mention verbatim for the provider.
        names=region_name.split()
        match=re.search(r'(?<![가-힣])'+re.escape(names[-1]),text)
        add('region_name',region_name,match[0] if match else text,'평가 지역')
    if mode_hit:
        add('mode',mode,mode_hit[1],'보고 싶은 결과')
    if target:=COHORT.search(text):
        add('cohort',target[0].rstrip('만로을를'),target[0],'이용 대상')
    period = PERIOD.search(text) if mode!='weather' else None
    if period:
        add('period',re.sub(r'\s*(?:동안|간)$','',period[0]),period[0],'평가 기간')
    if mode=='compare' and (basis:=PROJECT_COST.search(text) or OPERATING.search(text)):
        add('operating_scope',not PROJECT_COST.search(text),basis[0],'공통 비용 범위')
    if mode=='compare' and (take:=TAKE_COST.search(text)):
        year=next((year for year in ('2023','2024') if year in text),None)
        if not year:
            return reply('', '타슈의 2023년 또는 2024년 대여당 평균 운영경비 중 어떤 해를 대용으로 쓸까요?')
        if not (region_name or fields.get('region_name','')).startswith('대전'):
            return reply('', '대전 타슈 자료는 대전 안에서 선택하는 운영비 대용으로 연결합니다. 이 사업의 지출을 알려주세요.')
        add('cost_reference',year,take[0],'타슈 평균 운영경비 대용')
    if mode=='weather' and (take:=TAKE_STATION.search(text)):
        if not (region_name or fields.get('region_name','')).startswith('대전'):
            return reply('', '이 관측 대용은 대전 사업에 연결합니다. 대상 근무일과 비 온 날의 수를 알려주세요.')
        add('station_weekdays',True,take[0],'대전 관측의 월~금 달력 대용')
    if mode=='emissions':
        pollutant=[(key,hit[0]) for key,pattern in ALIASES.items() if (hit:=re.search(pattern,text,re.I))]
        if len(pollutant)>1:
            return reply('', '입력한 배출계수의 물질을 하나 알려주세요.')
        if pollutant:
            add('species',*pollutant[0],'평가 물질')
        for key,pattern in (('bike',r'자전거(?:안)?만'),('bus',r'(?:버스|증차)(?:안)?만'),('both',r'두\s*대안\s*모두|둘\s*다')):
            if match:=re.search(pattern,text):
                add('emission_focus',key,match[0],'배출을 계산할 대안')
                break
    try:
        if mode=='weather' and (selection:=_window(text,fields.get('active_month'))):
            add('active_month',*selection,'비교할 연·월')
        for key,(value,quote) in _inputs(text,mode).items():
            add(key,value,quote,FIELDS[key][0])
        if not (opening or items and any(row['key']!='region_name' for row in items) or region and is_region_reply(text,region,regions)):
            return None
        if issue and not region:
            return reply('',str(issue))
        selected=select(text,items,'이번 문장에 명시한 통근 정책 입력과 이전 이동수단만 확인하세요.',config) if config is not None and items else []
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply(str(error),'변경할 조건을 다시 적거나 입력 체크리스트에서 적용해 주세요.')
    except ValueError as error:
        return reply('',str(error))
    fields=deepcopy(fields)
    updates={row['key']:row['value'] for row in items}
    region_changed='region_name' in fields and 'region_name' in updates and fields['region_name']!=updates['region_name']
    cohort_changed='cohort' in updates and fields.get('cohort')!=updates['cohort']
    if region_changed:
        fields={key:fields[key] for key in ('region_name','cohort') if key in fields}
    elif cohort_changed:
        # Keep the budget ceiling and period; the costs and trips refer to the cohort.
        fields={key:fields[key] for key in ('region_name','period','budget','operating_scope') if key in fields}
    if 'period' in updates and 'period' in fields and fields['period']!=updates['period']:
        fields={key:value for key,value in fields.items() if key not in FIELDS and key not in ('monthly','active_month')}
    if 'operating_scope' in updates and 'operating_scope' in fields and updates['operating_scope']!=fields['operating_scope']:
        for key in MONEY:
            fields.pop(key,None)
    if 'species' in updates and 'species' in fields and fields['species']!=updates['species']:
        for key in ('car_factor','bus_factor'):
            fields.pop(key,None)
    fields.update({key:value for key,value in updates.items() if key not in MONTH_FIELDS and key!='station_weekdays'})
    fields['mode']=mode
    monthly_edits = {key:value for key,value in updates.items() if key in MONTH_FIELDS or key=='station_weekdays'}
    if mode=='weather' and (month:=fields.get('active_month')):
        target=fields.setdefault('monthly',{}).setdefault(month,{})
        if 'station_weekdays' in monthly_edits:
            for key in ('workdays','wet_days'):
                target.pop(key,None)
        elif monthly_edits.keys() & {'workdays','wet_days'}:
            target.pop('station_weekdays',None)
        target.update(monthly_edits)
    elif monthly_edits:
        return reply('', '입력값을 적용할 연도와 월도 함께 알려주세요.')
    try:
        result=build(fields,state['question'])
    except (OSError,ValueError) as error:
        return reply('',str(error))
    state.update(fields=fields,result=result)
    if selected:
        state['interpreter']='compatible_llm'
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
                                 proposals=[dict(key=row['label'],value=row['value'],quote=row['quote'],status='accepted',
                                                 reason='원문과 평가 범위를 확인') for row in selected])
    if 'region_name' not in fields:
        return reply(result['summary'],'어느 시도·시군구의 출퇴근 사업인지 알려주세요.')
    missing = result['document']['work']['missing']
    return reply(result['summary'],', '.join(NEED[key] for key in missing[:2])+'을 알려주세요.' if missing else None)
