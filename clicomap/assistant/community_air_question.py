"""Ground room, equipment and filter operating inputs in the current turn."""

from copy import deepcopy
import re

from clicomap.planning.community_air import EVENTS, FIELDS, KIND, ROOM, assess, checked
from clicomap.reporting.community_air import build
from .conversation_state import archive_result, result_revision
from .extraction_grounding import number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


NUM=r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
SEP=r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
PM=r'(?:PM\s*2\.5|초미세먼지)'
SITE=re.compile(r'경로당|노인\s*(?:복지관|회관|이용시설)')
EQUIP=re.compile(r'정화\s*(?:설비|장치)|공기\s*청정기|필터|CADR',re.I)
WORDS={'한':1,'두':2,'세':3,'네':4,'다섯':5,'여섯':6}
V=r'(?:m³|m3|㎥)'
UNITS={'m³':V,'시간':'시간|h|분','µg/m³':rf'(?:µg|μg|ug|㎍)\s*/\s*{V}',
       'µg/h':r'(?:µg|μg|ug|㎍)\s*/\s*(?:h|시간)','회/h':r'회\s*/\s*(?:h|시간)|ACH|h⁻¹',
       '%':'%|퍼센트','m³/h':rf'{V}\s*/\s*(?:h|시간|min|분)','W':'W','원/kWh':r'원\s*/\s*kWh',
       '개월':'개월|달','일':'일','원':r'원|만\s*원','회':'회'}
FORMS={
    'volume':r'(?:실내|방|실)\s*(?:체적|부피)', 'hours':r'(?:하루\s*)?(?:이용|재실)\s*시간',
    'initial':rf'초기\s*(?:실내\s*)?{PM}', 'outside':rf'(?:평상시\s*)?(?:외기|실외)\s*{PM}',
    'source':rf'(?:평상시|평소)\s*실내\s*(?:{PM}\s*)?발생률',
    'deposition':rf'(?:실내\s*)?(?:{PM}\s*)?침착률',
    'cadr_a':r'(?:A안|기준안|새\s*필터)\s*(?:유효\s*)?CADR',
    'cadr_b':r'(?:B안|개선안)\s*(?:유효\s*)?CADR',
    'aged':r'(?:지연\s*필터|오래된\s*필터|사용한\s*필터)\s*(?:유효\s*)?CADR',
    'air_a':r'(?:A안|기존\s*창호)\s*외기\s*교환율',
    'air_b':r'(?:B안|개선\s*창호)\s*외기\s*교환율',
    'pen_a':r'(?:A안|기존\s*창호)\s*외기\s*입자\s*통과율',
    'pen_b':r'(?:B안|개선\s*창호)\s*외기\s*입자\s*통과율',
    'watts_a':r'A안\s*(?:같은\s*운전단의\s*)?소비\s*전력',
    'watts_b':r'B안\s*(?:같은\s*운전단의\s*)?소비\s*전력',
    'tariff':r'(?:전력량|전기)\s*(?:요율|단가|요금)',
    'delay_months':r'(?:필터\s*)?교체\s*지연\s*(?:기간)?',
    'days':r'(?:같은\s*조건으로\s*계산할\s*|대표일\s*반복\s*)이용일(?:수)?',
    'threshold':r'(?:고농도\s*(?:판정\s*)?기준|초과\s*기준)',
    'filter_price':r'필터\s*(?:1회|회당|한\s*세트)?\s*(?:교체비|비용|단가)',
    'filter_count':r'(?:평가\s*기간\s*)?필터\s*교체\s*횟수',
}
for key, word in EVENTS.items():
    FORMS.update({f'{key}_start':rf'(?:이용\s*시작\s*후\s*)?{word}\s*시작(?:까지)?',
                  f'{key}_hours':rf'{word}\s*(?:지속|가동)\s*시간',
                  f'{key}_extra':rf'{word}\s*추가\s*(?:{PM}\s*)?발생률'})


def _value(key, raw, unit):
    value=number_value(raw)
    if FIELDS[key][1]=='시간' and unit=='분':
        value/=60
    if FIELDS[key][1]=='m³/h' and re.search(r'(?:min|분)$',unit,re.I):
        value*=60
    if FIELDS[key][1]=='원' and unit.startswith('만'):
        value*=10000
    return checked(key,value)


def _collect(text, prior, target, opening, place, code, indoor):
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
    for key,name in FORMS.items():
        unit=UNITS[FIELDS[key][1]]
        for match in re.finditer(rf'{name}{SEP}({NUM})\s*({unit})(?![\dA-Za-z/])',text,re.I):
            tail=text[match.end():]
            update=re.match(rf'\s*에서\s*({NUM})\s*({unit})(?:으)?로',tail,re.I)
            if not update and re.match(r'\s*(?:~|또는|이상|이하)',tail):
                raise ValueError(FIELDS[key][0]+'의 값을 하나로 확인해 주세요.')
            raw,suffix=(update[1],update[2]) if update else (match[1],match[2])
            add(key,_value(key,raw,suffix),match[0]+(update[0] if update else ''))
    word=r'(?:'+ '|'.join(WORDS)+r')'
    if match:=re.search(rf'({NUM}|{word})\s*(?:개월|달)\s*(?:늦추|미루|연기|지연)',text):
        token=match[1]
        add('delay_months',checked('delay_months',WORDS[token] if token in WORDS else number_value(token)),match[0])
    if match:=re.search(r'CADR(?:이|은|을)?\s*(?:같(?:고|게|은|다고)|동일)',text,re.I):
        add('same_cadr',True,match[0],'두 장치 CADR 동일 조건')
    if match:=re.search(r'(?:창호|외기\s*교환과\s*입자\s*통과)\s*(?:조건(?:은|을)?\s*)?(?:동일|같게|유지)',text):
        add('same_window',True,match[0],'두 대안의 외기 교환·통과 조건 유지')
    if re.search(r'소비자원\s*(?:공개|시험)?\s*(?:필터|비용)|한국소비자원',text):
        for item in (indoor or {}).get('records',{}).get('historical_costs',()):
            if match:=re.search(re.escape(item['model']),text,re.I):
                add('cost_model',item['model'],match[0],'소비자원 공표 장비의 과거 필터 비용')
    if match:=re.search(r'필터.{0,18}(?:지연|늦추|미루|연기)',text):
        if not (match[0].endswith('지연') and 'aged' in rows and 'delay_months' not in rows) or prior.get('mode')=='delay':
            add('mode','delay',match[0],'계획 교체와 지연 필터 비교')
    if 'mode' not in rows and 'delay_months' in rows:
        add('mode','delay',rows['delay_months']['quote'],'계획 교체와 지연 필터 비교')
    if 'mode' not in rows and (match:=re.search(r'(?:청소|조리).{0,35}(?:측정|표시|기록).{0,16}(?:해야|할까|필요|따로)',text)):
        add('mode','events',match[0],'실내 오염 발생 시각의 측정 설계')
    if 'mode' not in rows and (match:=re.search(r'(?:외기|실외)\s*유입.{0,16}실내\s*발생.{0,12}(?:구분|나눠|분리|따로)',text)):
        add('mode','sources',match[0],'외기 유입·실내 발생의 기여 비교')
    if 'mode' not in rows and (match:=re.search(r'고농도\s*시간.{0,16}(?:필터\s*비용|함께)|(?:평균|노출).{0,18}고농도\s*시간',text)):
        add('mode','joint',match[0],'농도·고농도 시간·필터 비용 요약')
    if 'mode' not in rows and (match:=re.search(r'(?:기본|장비)\s*(?:효율\s*)?비교로\s*(?:돌아|다시)',text)):
        add('mode','compare',match[0],'두 장치·창호 비교로 돌아가기')
    if 'mode' not in rows and opening and not prior.get('mode'):
        add('mode','compare',EQUIP.search(text)[0],'공기청정기 효율과 창호 비교')
    if not rows and target in FORMS:
        if match:=re.fullmatch(rf'({NUM})\s*({UNITS[FIELDS[target][1]]})(?:요|이요|입니다)?[.!]?',text,re.I):
            add(target,_value(target,match[1],match[2]),match[0])
    return list(rows.values())


def _reference(indoor,name):
    if name is None:
        return None
    records=(indoor or {}).get('records',{})
    costs=[item for item in records.get('historical_costs',()) if item['model']==name]
    if not costs:
        return None
    item=costs[0]
    return dict(model=name,annual=item['reported_annual_filter_cost_krw'],months=item['recommended_filter_interval_months'],
                locator=item['locator'],flags=item['historical_quality_flags'],
                discontinued=item['discontinued_as_reported_2023'])


def _pending(f,w):
    if 'place' not in f:
        return 'place','어느 지역의 시설을 검토할까요?'
    mode=f.get('mode','compare')
    if mode=='events' and not w['missing'] and not any(f'{key}_start' in f for key in EVENTS):
        return 'clean_start','청소·조리의 시작·종료, 센서 시각과 환기·장치 가동 기록을 맞춥니다. 수치로 비교하려면 이용 시작 후 청소 또는 조리 시작 시각과 지속시간을 알려주세요.'
    keys=list(w['missing'])
    if mode=='compare':
        keys+=['cadr_a','cadr_b','watts_a','watts_b','hours','tariff']
    if mode=='delay':
        keys+=['delay_months','cadr_a','aged']
    keys+=['volume','hours','initial','outside','source','deposition','air_a','pen_a','cadr_a']
    if mode in ('compare','joint'):
        keys+=['air_b','pen_b','cadr_b']
    if mode in ('joint','delay'):
        keys.append('threshold')
    if mode=='delay':
        keys.append('days')
    if mode=='joint' and w['filter_cost'] is None:
        keys+=['filter_price','filter_count']
    if key:=next((key for key in keys if key not in f),None):
        label,unit=FIELDS[key]
        if key=='aged':
            return key,'교체를 늦춘 필터의 같은 운전단 유효 CADR(m³/h)을 알려주세요. 지연 개월수만으로는 감쇠량이 정해지지 않습니다.'
        if key=='filter_price':
            return key,'필터 1회 교체비(원)를 알려주세요. 소비자원 2023년 참고를 쓰려면 장비명과 함께 ‘소비자원 필터 비용 적용’이라고 입력하세요.'
        if key=='air_b':
            return key,'B안 외기교환율(회/h)을 알려주세요. 같은 조건을 비교하려면 ‘창호 조건 동일’이라고 답할 수 있습니다.'
        return key,f'{label}({unit}) 값을 알려주세요.'
    return None,None


def try_respond(previous,text,regions,*,indoor=None,config=None):
    from .conversation import new_state

    old=previous or new_state()
    opening=bool(SITE.search(text) and EQUIP.search(text))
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
        rows=_collect(text,prior,target,opening,place,code,indoor)
        replay=active and text.splitlines()[0]=='확인한 정화·창호 조건으로 다시 계산'
        if not rows and not replay:
            return None
        if issue and not (place or prior.get('place')):
            raise ValueError(str(issue))
        changes={row['key']:row['value'] for row in rows}
        if 'region' in changes and prior.get('region') and changes['region']!=prior['region']:
            prior={'mode':prior.get('mode','compare')}
        if changes.get('same_cadr') and 'cadr_b' not in changes:
            prior.pop('cadr_b',None)
        if changes.get('same_window'):
            for key in ('air_b','pen_b'):
                if key not in changes:
                    prior.pop(key,None)
        f=prior|changes
        if changes.get('same_cadr') and {'cadr_a','cadr_b'}<=f.keys() and f['cadr_a']!=f['cadr_b']:
            raise ValueError('유효 CADR을 동일하게 둘지, 각각 입력한 값을 적용할지 확인해 주세요.')
        if changes.get('same_window') and any(f.get(key+'_a')!=f.get(key+'_b') for key in ('air','pen')
                                             if {key+'_a',key+'_b'}<=f.keys()):
            raise ValueError('창호 조건을 동일하게 둘지, 각각 입력한 값을 적용할지 확인해 주세요.')
        if 'cadr_b' in changes and not changes.get('same_cadr'):
            f.pop('same_cadr',None)
        if 'cost_model' in changes:
            for key in ('filter_price','filter_count'):
                if key not in changes:
                    f.pop(key,None)
        reference=_reference(indoor,f.get('cost_model'))
        saved=(old.get('result') or {}).get('adapter_request',{}).get('reference')
        if reference is None and saved and saved['model']==f.get('cost_model'):
            reference=saved
        selected=select(text,rows,'원문의 공간·공기청정기·창호와 운전 시간 및 비용만 확인하세요.',config) if config and rows else []
        work=assess(f,reference)
        key,prompt=_pending(work['fields'],work)
        question=(((old.get('question') or '')+'\n추가 조건: ' if active else '')+text)[-4000:]
        result=build(f,question,prompt,reference)
    except (ValueError,ProviderError) as exc:
        mode='llm_rejected' if isinstance(exc,ProviderError) else 'local'
        message='AI가 이번 조건을 확인하지 못했습니다. 바꿀 항목과 단위를 다시 알려주세요.' if mode=='llm_rejected' else str(exc)
        extraction=dict(message=text,interpreter=mode,read_only=True,applied_fields={})
        if mode=='llm_rejected':
            extraction['failure_code']=exc.code
        state.update(route=KIND,fields=old['fields'] if active else {},revision=old['revision']+1,view_request='대화',
                     interpreter=mode,extraction=extraction,result_revision=result_revision(old) if old.get('result') else None,
                     clarification=dict(prompt=message,choices=[],reason='정화·창호 조건 확인'),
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
