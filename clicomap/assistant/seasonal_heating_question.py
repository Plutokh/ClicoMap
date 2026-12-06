"""Capture and validate dated boiler operating conditions from conversation."""

from copy import deepcopy
import re

from clicomap.planning.seasonal_heating import FIELDS, KIND, PERIODS, assess, checked
from clicomap.reporting.seasonal_heating import build
from .conversation_state import archive_result, result_revision
from .extraction_grounding import number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


SITE=re.compile(r'체육관|체육\s*(?:시설|센터|문화센터)|학교|수련관')
SEASON=re.compile(r'방학|학기|야간\s*개방')
HEAT=re.compile(r'난방|보일러')
NEW=r'(?:신형|저녹스)\s*보일러'
GAS=r'(?:도시\s*)?가스'
NUM=r'-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
SEP=r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
WORDS=dict(zip('한 두 세 네 다섯 여섯 일곱 여덟 아홉 열 하나 둘 셋 넷'.split(),[*range(1,11),1,2,3,4],strict=True))
UNITS={'대':'대','%':'%|퍼센트','kW':'kW','일':'일','시간':'시간|h','회':'회','주':'주',
       'kW/℃':r'kW\s*/\s*(?:℃|K|°C)','℃':r'℃|°C|도','MJ/Nm³':r'MJ\s*/\s*N(?:m3|m³|㎥)',
       'g/Nm³':r'g\s*/\s*N(?:m3|m³|㎥)','원/MJ':r'원\s*/\s*MJ','MJ':r'MJ|GJ'}
FORMS={
    'units':r'(?:기존\s*)?보일러\s*(?:전체|총|대수)', 'replaced':r'교체\s*(?:보일러|대수)',
    'eta_old':r'기존\s*보일러\s*(?:열\s*)?효율', 'eta_new':rf'{NEW}\s*(?:열\s*)?효율',
    'new_output':rf'{NEW}\s*(?:1\s*대\s*)?(?:가용\s*)?출력',
    'night_weekly':r'야간\s*개방(?:을|를)?\s*(?:주당\s*횟수|주\s*)', 'night_weeks':r'야간\s*개방\s*(?:적용|운영)\s*(?:주수|기간|주)',
    'night_per':r'야간\s*(?:1\s*회|회당)\s*(?:난방)?\s*시간', 'ua':r'유효\s*열\s*손실률',
    'heat_value':rf'(?:같은\s*기준의\s*)?{GAS}\s*발열량',
    'gross_heat':r'(?:고지서와\s*같은\s*)?총\s*발열량',
    'old_ef':r'기존\s*보일러\s*(?:출구|후단)\s*NOx\s*(?:배출\s*)?계수',
    'new_ef':rf'{NEW}\s*(?:출구|후단)\s*NOx\s*(?:배출\s*)?계수',
    'price':rf'{GAS}\s*(?:사용량\s*)?(?:요율|단가|요금)',
    'billed':r'(?:해당\s*기간\s*)?고지서\s*(?:사용\s*)?열량',
    'other':r'(?:같은\s*기간\s*)?비\s*난방\s*(?:연료\s*)?열량',
}
for period, word in (('term','학기'),('break','방학'),('night','야간')):
    FORMS['share' if period=='term' else f'{period}_share']=rf'{word}\s*{NEW}\s*(?:담당|공급)?\s*열(?:량)?\s*비중'
    FORMS[f'{period}_load']=rf'{word}\s*(?:평균\s*)?난방\s*부하'
    FORMS[f'{period}_indoor']=rf'{word}\s*실내\s*(?:설정\s*)?온도'
    FORMS[f'{period}_outdoor']=rf'{word}\s*(?:평균\s*)?외기\s*(?:온도)?'
    if period!='night':
        FORMS[f'{period}_days']=rf'{word}\s*(?:중\s*)?난방\s*일(?:수)?'
        FORMS[f'{period}_daily']=rf'{word}\s*(?:중\s*)?(?:하루|일평균)\s*난방\s*시간'


def _value(key, token, suffix):
    value=number_value(token)
    if FIELDS[key][1]=='MJ' and suffix.casefold()=='gj':
        value*=1000
    return checked(key,value)


def _collect(text, target, opening, prior, place, code):
    rows={}

    def add(key,value,quote,label=None):
        if key in rows and rows[key]['value']!=value:
            raise ValueError((label or FIELDS[key][0])+'에 적용할 값 하나를 확인해 주세요.')
        rows[key]=dict(key=key,value=value,quote=quote.strip(),label=label or FIELDS[key][0])

    if place:
        word=place.split()[-1]
        quote=word if word in text else text
        add('place',place,quote)
        add('region',code,quote,'지역 식별')
    for key, name in FORMS.items():
        unit=UNITS[FIELDS[key][1]]
        for match in re.finditer(rf'{name}{SEP}({NUM})\s*({unit})(?![\dA-Za-z/])',text,re.I):
            tail=text[match.end():]
            amend=re.match(rf'\s*에서\s*({NUM})\s*({unit})(?:으)?로',tail,re.I)
            if not amend and re.match(r'\s*(?:~|또는|이상|이하)',tail):
                raise ValueError(FIELDS[key][0]+'의 값을 하나로 확인해 주세요.')
            token,suffix=(amend[1],amend[2]) if amend else (match[1],match[2])
            add(key,_value(key,token,suffix),match[0]+(amend[0] if amend else ''))
    count=r'(\d+|'+ '|'.join(WORDS)+r')'
    if match:=re.search(rf'보일러\s*{count}\s*대\s*중\s*{count}\s*(?:대)?\s*(?:만|를|을)?\s*교체',text):
        for key,word in (('units',match[1]),('replaced',match[2])):
            add(key,checked(key,WORDS[word] if word in WORDS else number_value(word)),match[0])
    if match:=re.search(r'야간\s*개방(?:을|를)?\s*주\s*('+'|'.join(WORDS)+r')\s*회',text):
        add('night_weekly',checked('night_weekly',WORDS[match[1]]),match[0])
    if match:=re.search(r'방학.{0,12}기존\s*보일러.{0,9}(?:유지(?!하지)|사용(?!하지)|운전(?!하지))',text):
        add('break_share',0,match[0])
    for match in re.finditer(r'(총|순)\s*발열량\s*(?:효율\s*)?기준',text):
        add('basis','gross' if match[1]=='총' else 'net',match[0],'열효율의 발열량 기준')
    for key,pattern,label in (
        ('hv_ref',r'(?:국가|공표|공개)\s*도시가스\s*발열량\s*(?:적용|사용)', '에너지법의 도시가스 발열량'),
        ('regulatory_ref',r'(?:별표\s*10|시설\s*분류)\s*(?:의\s*)?(?:기존\s*)?NOx\s*계수\s*(?:적용|사용)', '법정 시설분류의 난방 LNG NOx 계수를 대용'),
        ('price_ref',r'(?:2025년\s*9월\s*)?인천\s*업무난방(?:용)?\s*요율\s*(?:적용|사용)','2025-09-01 인천 업무난방 역사 요율'),
        ('show_cost',r'(?:공개\s*)?(?:체육시설|체육관|스포츠센터|보일러)\s*(?:설치비|계약비|계약\s*사례).{0,12}(?:보여|확인|조회)','공개 체육시설 비용 사례 조회'),
    ):
        if match:=re.search(pattern,text,re.I):
            add(key,True,match[0],label)
    if match:=re.search(r'열량계.{0,24}(?:없|고지서)|(?:고지서|검침표).{0,22}(?:검증|자료|무엇|뭘)|고지서만',text):
        add('mode','billing',match[0],'고지서와 난방계량의 경계')
    elif match:=re.search(r'야간\s*개방.{0,35}(?:추가|늘리)|(?:추가|연장).{0,12}야간\s*개방',text):
        add('mode','extend',match[0],'야간 개방 추가')
    elif match:=re.search(r'(?:시간|온도).{0,30}(?:이유|영향|차이).{0,12}(?:보여|설명|계산|알려)',text):
        add('mode','drivers',match[0],'시간과 온도의 영향 분리')
    elif match:=re.search(r'(?:기본\s*운전|교체\s*효과|기존\s*일정).{0,15}(?:비교로|다시|보여|돌아)',text):
        add('mode','compare',match[0],'기본 일정의 교체 효과로 돌아가기')
    elif opening and not prior.get('mode'):
        match=HEAT.search(text)
        add('mode','compare',match[0],'학기·방학 냉난방 운영 비교')
    if not rows and target in FORMS:
        if match:=re.fullmatch(rf'({NUM})\s*({UNITS[FIELDS[target][1]]})(?:요|이요|입니다)?[.!]?',text,re.I):
            add(target,_value(target,match[1],match[2]),match[0])
    return list(rows.values())


def _pending(f,work):
    mode=f.get('mode','compare')
    if not f.get('place'):
        return 'place','어느 지역의 난방시설을 검토할까요?'
    if mode=='billing':
        if 'billed' not in f:
            return 'billed','고지서의 같은 계량기·기간 사용열량(MJ)을 알려주세요.'
        if 'other' not in f:
            return 'other','같은 기간 급탕·취사 등 비난방 연료열량(MJ)을 알려주세요. 별도 계량이 없다면 먼저 분리 근거가 필요합니다.'
        return None,None
    keys=['units','replaced','term_days','term_daily','break_days','break_daily']
    if mode=='extend':
        keys+=['night_weekly','night_weeks','night_per']
    for period in ('term','break','night') if mode=='extend' else ('term','break'):
        if work['profiles'].get(period,{}).get('hours')==0:
            continue
        if f.get('replaced')!=0:
            keys.append('share' if period=='term' else f'{period}_share')
        if period not in work['profiles']:
            keys.append(f'{period}_load')
    keys+=['basis','eta_old']
    if f.get('replaced') and any(f.get(k,0)>0 for k in ('share','break_share','night_share')):
        keys.append('eta_new')
    if mode=='extend':
        keys.append('price')
        if f.get('basis')=='net':
            keys.append('gross_heat')
    if mode!='drivers':
        keys+=['heat_value','old_ef']
        if f.get('replaced') and any(f.get(k,0)>0 for k in ('share','break_share','night_share')):
            keys.append('new_ef')
    key=next((k for k in keys if k not in f),None)
    if key is None:
        return None,None
    if key=='basis':
        return key,'보일러 효율의 발열량 기준이 총발열량인지 순발열량인지 알려주세요.'
    label,unit=FIELDS[key]
    if key.endswith('_load'):
        return key,f'{label}({unit})를 알려주세요. 유효 열손실률과 해당 시간대 실내·외 평균 온도로도 계산할 수 있습니다.'
    if key in ('share','break_share','night_share'):
        return key,f'{label}({unit})를 알려주세요. 교체 대수 비율과 공급열 비율은 각각 입력합니다.'
    if key=='heat_value':
        return key,'같은 기준의 도시가스 발열량(MJ/Nm³)을 알려주세요. ‘공개 도시가스 발열량 적용’으로 공표값을 선택할 수 있습니다.'
    return key,f'{label}({unit}) 값을 알려주세요.'


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old=previous or new_state()
    has_boiler=bool(re.search(r'보일러|도시\s*가스|저녹스',text))
    has_calendar='학기' in text and '방학' in text
    opening=bool(SITE.search(text) and SEASON.search(text) and HEAT.search(text) and (has_boiler or has_calendar))
    active=old.get('route')==KIND and not re.search(r'새\s*(?:대화|질문)|처음부터|다른\s*정책',text)
    if not (opening or active):
        return None
    prior=deepcopy(old['fields']) if active else {}
    code,issue=resolve(text,regions)
    place=next((r['name'] for r in regions if r['code']==code),None)
    if active and place and not (opening or is_region_reply(text,code,regions) or '지역' in text):
        place=None
    state=deepcopy(old)
    try:
        target=(old.get('clarification') or {}).get('field') if active else None
        rows=_collect(text,target,opening,prior,place,code)
        replay=active and text.splitlines()[0]=='확인한 계절 난방 조건으로 다시 계산'
        if not rows and not replay:
            return None
        if issue and not (place or prior.get('place')):
            raise ValueError(str(issue))
        changes={row['key']:row['value'] for row in rows}
        if 'region' in changes and prior.get('region') and changes['region']!=prior['region']:
            prior={'mode':prior.get('mode','compare')}
        if 'basis' in changes and prior.get('basis') and changes['basis']!=prior['basis']:
            for key in ('eta_old','eta_new','heat_value'):
                prior.pop(key,None)
        f=prior|changes
        for direct,reference in (('price','price_ref'),('old_ef','regulatory_ref')):
            if direct in changes:
                f.pop(reference,None)
            elif reference in changes:
                f.pop(direct,None)
        selected=select(text,rows,'원문에서 명시한 새 조건과 가동·자료 구분을 모두 확인하세요.',config) if config and rows else []
        work=assess(f)
        key,prompt=_pending(work['fields'],work)
        question=(((old.get('question') or '')+'\n추가 조건: ' if active else '')+text)[-4000:]
        result=build(f,question,prompt)
    except (ValueError,ProviderError) as exc:
        mode='llm_rejected' if isinstance(exc,ProviderError) else 'local'
        message='AI가 이번 조건을 확인하지 못했습니다. 바꿀 항목과 단위를 다시 알려주세요.' if mode=='llm_rejected' else str(exc)
        extraction=dict(message=text,interpreter=mode,read_only=True,applied_fields={})
        if mode=='llm_rejected':
            extraction['failure_code']=exc.code
        state.update(route=KIND,fields=old['fields'] if active else {},revision=old['revision']+1,view_request='대화',
                     interpreter=mode,extraction=extraction,result_revision=result_revision(old) if old.get('result') else None,
                     clarification=dict(prompt=message,choices=[],reason='계절별 난방 입력 확인'),
                     messages=[*old['messages'][-38:],dict(role='user',content=text),dict(role='assistant',content=message)])
        return state
    archive_result(state)
    for key_to_clear in ('view_request','pending_recheck'):
        state.pop(key_to_clear,None)
    mode='compatible_llm' if selected else 'local'
    extraction=dict(message=text,interpreter=mode,applied_fields=changes)
    if selected:
        extraction.update(ai_updates=changes,proposals=[dict(key=r['label'],value=r['value'],quote=r['quote'],
                          status='accepted',reason='원문과 단위 확인') for r in selected])
    else:
        extraction['local_updates']=changes
    state.update(route=KIND,fields=f,question=question,result=result,revision=old['revision']+1,interpreter=mode,
                 extraction=extraction,clarification=dict(prompt=prompt,field=key,choices=[],reason='계산에 필요한 조건') if prompt else None,
                 messages=[*old['messages'][-38:],dict(role='user',content=text),
                           dict(role='assistant',content='\n\n'.join(filter(None,(result['summary'],prompt))))])
    return state
