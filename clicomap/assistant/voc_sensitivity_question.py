"""Map source-grounded edits to a single VOC sensitivity comparison."""

from copy import deepcopy
import re

from clicomap.reporting.voc_sensitivity import (
    DUST_CHOICE, EFFICIENCY_REFERENCES, GAS_CHOICE, KIND, LABELS, RELEASE_CHOICE, build, missing,
)

from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


OPENING = re.compile(r'민감도|더\s*(?:좌우|큰\s*영향|민감|중요)|(?:어느|어떤)\s*(?:값|변수|쪽).{0,24}(?:영향|좌우|중요)',re.I)
VOC = re.compile(r'VOC\b|휘발성\s*유기|도료|용제',re.I)
CONTENT = r'(?:VOC\s*)?(?:함유량|함량)'
EFFICIENCY = r'(?:(?:VOC\s*)?(?:제거율|처리효율|제거효율)|산화\s*효율)'
BASE = r'(?:기준|현재|기존)(?:\s*도료)?\s*'
ALT = r'(?:대안|바꾼\s*뒤|변경\s*후|전환|새\s*도료)\s*'
DEVICE = {
    'dust':r'(?:입자\s*(?:먼지)?|먼지)만(?:\s*(?:걸러|거르는|제거하는|처리하는))?|(?:먼지|입자)\s*(?:전용|용)\s*(?:집진기|필터)',
    'carbon':r'활성탄\s*(?:흡착\s*(?:장치|탑)?|필터|장치)',
    'thermal':r'열\s*산화\s*(?:장치|설비)',
    'rto':r'축열식\s*(?:열\s*산화|연소\s*산화|열\s*소각)(?:\s*(?:장치|설비))?|(?<![A-Za-z])RTO(?![A-Za-z])',
    'rco':r'축열식\s*촉매\s*(?:산화|연소)(?:\s*(?:장치|설비))?|(?<![A-Za-z])RCO(?![A-Za-z])',
    'gas':r'(?:가스상\s*)?VOC\s*(?:가스\s*)?처리\s*장치|가스\s*처리\s*장치',
}
LITRES = r'(?:L(?![A-Za-z])|리터|ℓ)'
ML = rf'g\s*/\s*{LITRES}'
PCT = r'%|퍼센트|프로'
ATTACH = r'\s*(?:이|가|은|는|을|를|:|=)?\s*(?:약\s*)?'
FIELD_RULES = {
    'volume_l': (r'(?:연간?\s*)?(?:(?:도료|페인트|용제)\s*)?(?:연간?\s*)?(?:사용량|투입량)',rf'{LITRES}(?:\s*/\s*년)?'),
    'content_g_l': (rf'(?:{BASE})?(?:(?:도료|용제)\s*)?{CONTENT}',ML),
    'release_pct': (r'(?:공기(?:\s*중)?|대기)\s*(?:배출|방출)\s*(?:분율|비율|률)',PCT),
    'capture_pct': (r'(?:VOC\s*)?포집\s*(?:률|율|비율)',PCT),
    'efficiency_pct': (rf'(?:{BASE})?(?:장치\s*(?:자체\s*)?|활성탄\s*|장치의\s*){EFFICIENCY}',PCT),
    'online_pct': (r'배출량\s*기준\s*가동\s*(?:분율|률)|(?:가동\s*중\s*발생\s*비중)',PCT),
    'alternative_content': (rf'{ALT}{CONTENT}',ML),
    'alternative_efficiency': (rf'{ALT}(?:장치\s*(?:자체\s*)?)?{EFFICIENCY}',PCT),
}
NUM_TOKEN = re.compile(rf'{NUM}\s*(?:{ML}|{LITRES}|{PCT})',re.I)
REFERENCE_BUTTONS = {reference['choice']:key for key,reference in EFFICIENCY_REFERENCES.items()}
CHOICES = (DUST_CHOICE,GAS_CHOICE,RELEASE_CHOICE,*REFERENCE_BUTTONS)
UNSURE = r'\s*(?:~|∼|–|에서|부터|이상|이하|미만|초과|정도\s*범위)'
SITE_ONLY = r'(?:현장\s*)?실측(?:\s*(?:자료|값))?만|(?:공개|참고)\s*(?:가정|자료|값|범위).{0,10}(?:제외|빼고|빼줘|쓰지)'
REFERENCE_REQUEST = re.compile(
    r'(?:공개|문헌)\s*(?:설계\s*)?(?:효율|참고\s*값|설계\s*(?:값|범위)|범위)(?:으?로|을|를)?\s*'
    r'(?:적용(?:해\s*(?:줘(?:요)?|주세요)|하고)|써\s*(?:줘(?:요)?|주세요)|(?:계산|비교)해\s*(?:줘(?:요)?|주세요))'
)


def _inputs(text,pending,place,quote,known_device):
    values,used = {},[]

    def add(key,value,original,label):
        if key in values and values[key]['value']!=value:
            raise ValueError(f'{label}은 비교에 넣을 값을 하나씩 알려주세요.')
        values[key] = dict(key=key,value=value,quote=original,label=label)

    if place:
        add('place',place,quote,'대상 지역')
    if text in (DUST_CHOICE,GAS_CHOICE):
        add('device','dust' if text==DUST_CHOICE else 'gas',text,'장치 범위')
    elif text!=RELEASE_CHOICE and text not in REFERENCE_BUTTONS:
        devices = [(key,match[0]) for key,pat in DEVICE.items() if (match:=re.search(pat,text,re.I))
                   and not re.match(NEG,text[match.end():])]
        if any(key in ('rto','rco') for key,_ in devices):
            devices = [pair for pair in devices if pair[0]!='thermal']
        if len(devices)>1:
            devices = [pair for pair in devices if pair[0]!='gas']
        if len(devices)>1:
            raise ValueError('같은 공정에서 비교할 VOC 처리장치 한 가지를 골라주세요.')
        if devices:
            add('device',*devices[0],'장치 범위')
    if match:=re.search(SITE_ONLY,text):
        add('release_ref',False,match[0],'전량 방출 가정 제외')
        for key,reference in EFFICIENCY_REFERENCES.items():
            add(f'{key}_ref',False,match[0],reference['label']+' 참고 범위 제외')
    elif text==RELEASE_CHOICE or (match:=re.search(r'(?:(?:도료\s*)?VOC\s*(?:를\s*)?)?전량\s*(?:방출|배출)\s*(?:로|가정)',text,re.I)) and not re.match(NEG,text[match.end():]):
        add('release_ref',True,text if text==RELEASE_CHOICE else match[0],'전량 방출 가정 적용')
    if device:=REFERENCE_BUTTONS.get(text):
        add(f'{device}_ref',True,text,EFFICIENCY_REFERENCES[device]['label']+' 공개 설계 범위 적용')
        return list(values.values())

    if 'release_ref' not in values or values['release_ref']['value']:
        if (request:=REFERENCE_REQUEST.search(text)) and not re.match(NEG,text[request.end():]):
            device = values.get('device',{}).get('value')
            if device is None and not any(re.search(pattern,text,re.I) for pattern in DEVICE.values()):
                device = known_device
            if device in ('rto','rco'):
                add(f'{device}_ref',True,request[0],EFFICIENCY_REFERENCES[device]['label']+' 공개 설계 범위 적용')

    for key,(lead,unit) in reversed(tuple(FIELD_RULES.items())):
        matches = list(re.finditer(rf'(?:{lead}){ATTACH}(?P<num>{NUM})\s*(?:{unit})(?![A-Za-z]|\s*/)',text,re.I))
        if len(pending)==1 and pending[0]==key and (bare:=re.fullmatch(rf'(?P<num>{NUM})\s*(?:{unit})\s*(?:이요|요|입니다)?[.!]?',text,re.I)):
            matches.append(bare)
        for match in matches:
            if any(lo<=match.start() and match.end()<=hi for lo,hi in used):
                continue
            if re.match(rf'{NEG}|{UNSURE}',text[match.end():]):
                raise ValueError(LABELS[key][0]+'의 적용값을 한 가지로 알려주세요. 기준과 대안은 항목 이름을 붙여주세요.')
            if key=='volume_l' and not re.search(r'연간|연\s|/\s*년',match[0]) and key not in pending:
                raise ValueError('도료 사용량에 연간 기준을 붙여주세요. 예를 들어 연간 도료 사용량 10,000L입니다.')
            add(key,number_value(match['num']),match[0],LABELS[key][0])
            used.append(match.span())
    for match in NUM_TOKEN.finditer(text):
        if not any(lo<=match.start() and match.end()<=hi for lo,hi in used):
            raise ValueError('수치가 어떤 항목과 단위인지 확인해 주세요. 먼지 집진율과 VOC 가스 제거율은 별개입니다.')
    if 'efficiency_pct' in values:
        for key in ('rto_ref','rco_ref'):
            if key in values and values[key]['value']:
                values.pop(key)
    if not values and (match:=OPENING.search(text)):
        add('subject',True,match[0],'VOC 민감도 비교')
    return list(values.values())


def try_respond(previous,text,regions,*,config=None):
    last = previous or {}
    active = last.get('route')==KIND and not re.search(r'새\s*질문|처음부터|다른\s*정책',text)
    regenerative = any(re.search(DEVICE[key],text,re.I) for key in ('rto','rco'))
    start = VOC.search(text) and re.search(r'도장|도료|용제|페인트',text) and (
        OPENING.search(text) and (regenerative or re.search(r'제거|집진|포집|흡착|산화',text))
        or regenerative and REFERENCE_REQUEST.search(text)
    )
    if not (start or active):
        return None
    code,issue = resolve(text,regions)
    city = city_label(text,regions) if not code else None
    place = (dict(code=code,name=next(row['name'] for row in regions if row['code']==code)) if code else
             dict(name=city[0],whole=True) if city else None)
    region_confirmation = code and is_region_reply(text,code,regions) or city and re.fullmatch(
        rf'{re.escape(city[1])}(?:입니다|으로\s*바꿔줘)?[.!]?',text)
    follow = (text in CHOICES or region_confirmation or REFERENCE_REQUEST.search(text) or
              re.search(rf'공개\s*참고|전량\s*(?:방출|배출)|집진\s*(?:율|효율|제거율)|{SITE_ONLY}',text) or
              any(re.search(lead,text,re.I) for lead,_ in FIELD_RULES.values()) or
              any(re.search(pattern,text,re.I) for pattern in DEVICE.values()))
    pending = (last.get('pending_recheck') or {}).get('keys',[]) if active else []
    if not (start or follow or len(pending)==1 and NUM_TOKEN.match(text)):
        return None
    if active and not start and re.search(r'보일러|경유\s*버스|도로\s*청소|육상전력',text) and not VOC.search(text):
        return None
    from .conversation import new_state

    saved = deepcopy(last or new_state())
    archive_result(saved)
    fields = deepcopy(saved['fields']) if active else {}
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],question=question,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(summary,prompt,keys,choices):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=choices,reason='같은 공정 범위의 함유량과 가스 방지효과를 비교합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=keys,prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt,choices=()):
        if active and last.get('result'):
            state.update(result=last['result'],result_revision=result_revision(last))
        return reply('이전 계산 값은 유지했습니다.' if active else '',prompt,pending,list(choices))

    if issue and not city:
        return hold(str(issue))
    try:
        same_place = not place or fields.get('place') in (None,place)
        old = fields if same_place else {}
        parsed = _inputs(text,pending,place,city[1] if city else text,old.get('device'))
        if not parsed:
            _,prompt,choices = missing(fields)
            return hold(prompt or '바꿀 항목과 적용값을 알려주세요.',choices)
        changes = {row['key']:row['value'] for row in parsed}
        merged = old.copy()
        if 'device' in changes and old.get('device') not in (None,changes['device']):
            for key in ('capture_pct','efficiency_pct','online_pct','alternative_efficiency',
                        *(f'{device}_ref' for device in EFFICIENCY_REFERENCES)):
                merged.pop(key,None)
        if 'release_pct' in changes:
            merged.pop('release_ref',None)
        if changes.get('release_ref') and 'release_pct' not in changes:
            merged.pop('release_pct',None)
        if 'efficiency_pct' in changes:
            for key in ('rto_ref','rco_ref'):
                merged.pop(key,None)
        confirmed = select(text,parsed,'한 도장 공정의 지역·도료량·함유량, 가스 포집과 장치 효율의 비교에 사용할 원문 입력을 확인하세요.',
                           config) if config and text not in CHOICES else []
        result = build({**merged,**changes},question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력을 AI가 확인하지 못했습니다. 바꿀 항목 이름과 단위를 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error),missing(fields)[2] if text in REFERENCE_BUTTONS else ())
    state.update(fields=result['adapter_request']['fields'],result=result)
    if confirmed:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=changes,applied_fields=changes,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문 항목·단위 확인')
                       for row in confirmed])
    keys,prompt,choices = missing(state['fields'])
    return reply(result['summary'],prompt,keys,choices)
