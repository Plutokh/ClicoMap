"""Ground a building heat-pump comparison in named quantities and units."""

from copy import deepcopy
import re

from clicomap.planning.building_hvac import FIELDS, GONGJU, KIND, assess, checked
from clicomap.reporting.building_hvac import build
from .conversation_state import archive_result, result_revision
from .extraction_grounding import number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


NUM = r'-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
SEP = r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
GROUND = r'지열(?:원)?'
AIR = r'공기\s*열(?:원)?'
EXISTING = r'기존\s*(?:전기\s*)?(?:설비|장비|히트펌프)'
SITE = r'도서관|공공\s*(?:청사|시설|건물|건축물)|(?:같은|동일한)\s*(?:냉난방|냉방과\s*난방)'
EFF = r'(?:시스템\s*)?(?:계절\s*효율|환산\s*효율|시스템\s*효율|SPF|COP)'
MONEY = r'(?:조\s*원?|억\s*(?:[0-9.,천백십 ]+\s*만\s*)?원?|만\s*원|원)'
UNITS = {'kWh':r'(?:MWh|kWh)(?:\s*th)?','kW':r'kW','원/kWh':r'원\s*/\s*kWh',
         '배':r'배|(?=[.\s,!?]|$)','년':r'년','원':MONEY,'%':r'%|퍼센트','시간':r'시간|h'}
FORMS = {
    'years':r'(?:평가|분석|비교)\s*(?:기간|연수)',
    'price_year':r'(?:불변\s*가격|비용|가격)\s*기준\s*연도',
    'heat':r'연(?:간)?\s*(?:유효\s*)?난방\s*(?:열(?:량)?|수요)',
    'cool':r'연(?:간)?\s*(?:유효\s*)?냉방\s*(?:열(?:량)?|수요)',
    'flat':r'(?:단일|기준|균일)\s*(?:전력량|전기(?:량)?)\s*(?:요금|요율|단가)',
    'offpeak':r'(?:경부하|비혼잡|심야)\s*(?:전력량|전기(?:량)?)\s*(?:요금|요율|단가)',
    'peak':r'(?:기타\s*시간대|나머지\s*시간대|경부하\s*외)\s*(?:전력량|전기(?:량)?)\s*(?:요금|요율|단가)',
    'discount':r'(?:실질\s*)?할인율',
    'ground_rise':rf'{GROUND}\s*(?:초기|설치|공사)\s*(?:비(?:용)?|금액)\s*(?:상승률|증가율)',
    'extra_heat':r'(?:연장에\s*따른\s*)?추가\s*(?:연간\s*)?난방\s*시간',
    'extra_cool':r'(?:연장에\s*따른\s*)?추가\s*(?:연간\s*)?냉방\s*시간',
    'load_heat':r'(?:연장\s*(?:중|시간의?)\s*)?(?:추가|평균(?:\s*유효)?)\s*난방\s*부하',
    'load_cool':r'(?:연장\s*(?:중|시간의?)\s*)?(?:추가|평균(?:\s*유효)?)\s*냉방\s*부하',
}
for arm,name in (('ground',GROUND),('air',AIR),('old',EXISTING)):
    FORMS[f'{arm}_heat']=rf'{name}\s*난방\s*{EFF}'
    FORMS[f'{arm}_cool']=rf'{name}\s*냉방\s*{EFF}'
    if arm!='old':
        FORMS[f'{arm}_capex']=rf'{name}\s*(?:초기|설치|공사)\s*(?:비(?:용)?|금액)'
        FORMS[f'{arm}_om']=rf'{name}\s*(?:연간|연)\s*(?:비전력\s*비용|(?:유지\s*)?관리비|O&M)'
        FORMS[f'{arm}_share']=rf'{name}(?:의)?\s*(?:경부하|심야)\s*전력(?:량)?\s*비중'
        FORMS[f'actual_{arm}']=rf'(?:동일\s*범위|동일\s*조건)\s*{name}\s*연간\s*(?:냉난방\s*)?계량\s*전력'


def _value(key, raw, unit):
    val=number_value(raw)
    if FIELDS[key][1]=='원':
        val=number_value(raw+unit.strip().removesuffix('원'))
    elif FIELDS[key][1]=='kWh' and unit.casefold().startswith('mwh'):
        val*=1000
    return checked(key,val)


def _collect(text, prior, target, opening, place, code):
    rows={}

    def add(key, value, quote, label=None):
        if key in rows and rows[key]['value']!=value:
            raise ValueError(f'{label or FIELDS[key][0]}에 적용할 값 하나를 알려주세요.')
        rows[key]=dict(key=key,value=value,quote=quote.strip(),label=label or FIELDS[key][0])

    if place:
        part=place.split()[-1]
        quote=part if part in text else text
        add('place',place,quote)
        add('region',code,quote,'지역 식별')
    for key,name in FORMS.items():
        unit=UNITS[FIELDS[key][1]]
        for match in re.finditer(rf'{name}{SEP}({NUM})\s*({unit})(?![\dA-Za-z/])',text,re.I):
            tail=text[match.end():]
            edit=re.match(rf'\s*에서\s*({NUM})\s*({unit})(?:으)?로',tail,re.I)
            if not edit and re.match(r'\s*(?:~|또는|이상|이하)',tail):
                raise ValueError(FIELDS[key][0]+'에 적용할 값 하나를 알려주세요.')
            raw, suffix=(edit[1],edit[2]) if edit else (match[1],match[2])
            add(key,_value(key,raw,suffix),match[0]+(edit[0] if edit else ''))
    if 'years' not in rows and (opening or re.search(r'기간|년\s*동안|년으로',text)):
        if match:=re.search(r'(?<![\d.])(\d{1,2})\s*년\s*(?:간|동안|으로|비용|평가|비교)',text):
            add('years',checked('years',int(match[1])),match[0])
    if match:=re.search(rf'{GROUND}\s*(?:초기|설치)\s*비(?:용)?(?:가|를)?\s*(\d+(?:\.\d+)?)\s*%[가-힣\s]{{0,4}}(오르|오르고|인상|올리|증가|내리|인하|낮추|감소)',text):
        sign=-1 if match[2] in ('내리','인하','낮추','감소') else 1
        add('ground_rise',checked('ground_rise',sign*number_value(match[1])),match[0])
    if match:=re.search(r'웅진\s*도서관(?:\s*일반\s*자료실)?|(?:공주\s*)?기적의\s*도서관(?:\s*(?:종합|어린이)\s*자료실)?',text):
        add('branch','ungjin' if '웅진' in match[0] else 'miracle',match[0],'공주시 공개 자료실 시간표 선택')
    if match:=re.search(r'일요일\s*(?:은|에)?\s*(휴관(?:을\s*유지)?|닫|운영|개관)',text):
        if not re.match(r'\s*(?:하지\s*않|취소)',text[match.end():]):
            add('sunday_closed',match[1] not in ('운영','개관'),match[0],'일요일 휴관 시나리오')
    if match:=re.search(r'(?:예타|예비\s*타당성\s*조사)(?:의|에서\s*쓰는)?\s*(?:사회적\s*|실질\s*)?할인율(?:을)?\s*(?:적용|사용|써)',text):
        add('discount_ref',True,match[0],'예타 지침 4.5% 선택')
    if match:=re.search(r'(?:공개\s*)?(?:도서관\s*)?(?:BEMS|실측\s*사례)(?:의)?\s*(?:지열\s*)?냉방\s*(?:시스템\s*)?(?:COP|효율)(?:을)?\s*(?:적용|사용|써)',text,re.I):
        add('cooling_ref',True,match[0],'외부 도서관 관측 냉방 시스템 COP 4.2 시나리오')
    if match:=re.search(r'(?:인천항만공사|공주교육지원청|국내\s*설치비)\s*(?:의\s*)?(?:공개\s*)?(?:설치비|구입비|공사비|비교자료|사례).{0,15}(?:보여|조회|확인)',text):
        add('show_cost_reference',True,match[0],'공표 비교 사업비 조회')
    if match:=re.search(r'(?:시간대별|시간별|경부하)\s*(?:전기\s*요금|전력량\s*요율|요금)|(?:전기\s*요금|요율)(?:이|을)?\s*시간대별|경부하\s*전력량\s*요율',text):
        add('tariff','tou',match[0],'시간대별 전력량 요율')
    if match:=re.search(r'(?:다시|이번에는)\s*(?:단일|균일)\s*(?:전력량\s*)?(?:전기\s*)?(?:요율|요금|단가)',text):
        add('tariff','flat',match[0],'단일 요율 비교')
    if match:=re.search(r'준공\s*(?:이후|후)|(?:전력|수요|계량).{0,18}(?:검증|실측과\s*비교)|(?:검증|실측과\s*대조).{0,15}(?:계량|전력)',text):
        add('mode','verify',match[0],'준공 후 계량 검증')
    elif match:=re.search(r'이용\s*시간\s*연장|개관\s*시간\s*연장|(?:운영|이용)\s*연장\s*효과',text):
        add('mode','extend',match[0],'설비 교체와 운영 연장 분해')
    elif 'ground_rise' in rows or rows.get('tariff',{}).get('value')=='tou':
        row=rows.get('ground_rise') or rows['tariff']
        add('mode','sensitivity',row['quote'],'초기비·시간대 요금 민감도')
    elif opening and not prior.get('mode'):
        match=re.search(rf'{GROUND}|{AIR}',text)
        add('mode','compare',match[0],'동일 냉난방 서비스 비교')
    if not rows and target in FORMS:
        if match:=re.fullmatch(rf'({NUM})\s*({UNITS[FIELDS[target][1]]})(?:요|이요|입니다)?[.!]?',text,re.I):
            add(target,_value(target,match[1],match[2]),match[0])
    return list(rows.values())


def _pending(fields, work):
    mode=fields.get('mode','compare')
    if mode=='verify':
        return None,None
    needed=[]
    if 'place' not in fields:
        return 'place','어느 지역의 건물을 검토할까요?'
    if fields.get('region')==GONGJU and 'branch' not in fields and not {'heat','cool'} & fields.keys():
        return 'branch','공주시 어느 도서관인가요? 웅진도서관 일반자료실 또는 기적의도서관 종합·어린이자료실이면 공표 시간표를 불러올 수 있습니다.'
    needed.extend(('heat','cool'))
    needed.extend(f'{a}_{s}' for s in ('heat','cool')
                  if fields.get(s) or (mode=='extend' and fields.get(f'extra_{s}'))
                  for a in ('ground','air'))
    if mode=='extend':
        needed.extend(('extra_heat','extra_cool'))
        needed.extend(f'load_{s}' for s in ('heat','cool') if fields.get(f'extra_{s}'))
        needed.extend(f'old_{s}' for s in ('heat','cool') if fields.get(s))
    else:
        needed+=['years','price_year','ground_capex','air_capex','ground_om','air_om','discount']
        if fields.get('tariff')=='tou':
            needed+=['offpeak','peak','ground_share','air_share']
        if fields.get('tariff')!='tou' or mode=='sensitivity':
            needed.append('flat')
    effective=work['effective'].keys()|({'discount'} if work['rate'] is not None else set())
    if key:=next((k for k in needed if k not in effective),None):
        label,unit=FIELDS[key]
        prompt=f'{label}({unit})을 알려주세요.'
        return key,prompt+(' 공표 예타 값을 쓰려면 ‘예타 할인율 적용’이라고 입력할 수 있습니다.' if key=='discount' else '')
    return None,None


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old=previous or new_state()
    opening=bool(re.search(SITE,text) and re.search(GROUND,text) and re.search(AIR,text))
    active=old.get('route')==KIND and not re.search(r'새\s*(?:질문|대화)|처음부터|다른\s*정책',text)
    if not (opening or active):
        return None
    prior=deepcopy(old['fields']) if active else {}
    code,issue=resolve(text,regions)
    named=bool(re.search(r'웅진\s*도서관|공주\s*기적의\s*도서관',text))
    if not code and not issue and named:
        code=GONGJU
    place=next((r['name'] for r in regions if r['code']==code),None)
    if active and place and not (opening or named or is_region_reply(text,code,regions) or '지역' in text):
        place=None
    state=deepcopy(old)
    try:
        target=(old.get('clarification') or {}).get('field') if active else None
        rows=_collect(text,prior,target,opening,place,code)
        replay=active and text.splitlines()[0]=='확인한 건물 냉난방 조건으로 다시 계산'
        if not rows and not replay:
            return None
        if issue and not (place or prior.get('place')):
            raise ValueError(str(issue))
        changes={row['key']:row['value'] for row in rows}
        site_changed=any(key in changes and key in prior and changes[key]!=prior[key] for key in ('region','branch'))
        if site_changed:
            prior={key:prior[key] for key in ('place','region','mode','years') if key in prior}
        if 'sunday_closed' in changes and changes['sunday_closed']!=prior.get('sunday_closed',False):
            for key_to_recheck in ('heat','cool','ground_share','air_share','actual_ground','actual_air'):
                prior.pop(key_to_recheck,None)
        fields=prior|changes
        for direct,reference in (('discount','discount_ref'),('ground_cool','cooling_ref')):
            if direct in changes:
                fields.pop(reference,None)
            elif reference in changes:
                fields.pop(direct,None)
        selected=select(text,rows,'명시한 설비·운영·요율과 사용자가 요청한 검증 범위만 확인하세요.',config) if config and rows else []
        work=assess(fields)
        key,prompt=_pending(fields,work)
        question=(((old.get('question') or '')+'\n추가 조건: ' if active else '')+text)[-4000:]
        result=build(fields,question,prompt)
    except (ValueError,ProviderError) as exc:
        mode='llm_rejected' if isinstance(exc,ProviderError) else 'local'
        message='AI가 이번 조건을 확인하지 못했습니다. 바꿀 항목과 단위를 다시 알려주세요.' if mode=='llm_rejected' else str(exc)
        extraction=dict(message=text,interpreter=mode,read_only=True,applied_fields={})
        if mode=='llm_rejected':
            extraction['failure_code']=exc.code
        state.update(route=KIND,fields=old['fields'] if active else {},revision=old['revision']+1,view_request='대화',
                     interpreter=mode,extraction=extraction,result_revision=result_revision(old) if old.get('result') else None,
                     clarification=dict(prompt=message,choices=[],reason='냉난방 설비와 이용 조건 확인'),
                     messages=[*old['messages'][-38:],dict(role='user',content=text),dict(role='assistant',content=message)])
        return state
    archive_result(state)
    for name in ('view_request','pending_recheck'):
        state.pop(name,None)
    mode='compatible_llm' if selected else 'local'
    extraction=dict(message=text,interpreter=mode,applied_fields=changes)
    if selected:
        extraction.update(ai_updates=changes,proposals=[dict(key=r['label'],value=r['value'],quote=r['quote'],
                          status='accepted',reason='원문과 단위 확인') for r in selected])
    else:
        extraction['local_updates']=changes
    state.update(route=KIND,fields=fields,question=question,result=result,revision=old['revision']+1,interpreter=mode,
                 extraction=extraction,clarification=dict(prompt=prompt,field=key,choices=[],reason='다음 계산 조건') if prompt else None,
                 messages=[*old['messages'][-38:],dict(role='user',content=text),
                           dict(role='assistant',content='\n\n'.join(filter(None,(result['summary'],prompt))))])
    return state
