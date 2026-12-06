"""Apply source-grounded changes to the named material and comparison side."""

from copy import deepcopy
import re

from clicomap.planning.printing_voc import KIND, LABELS, MATERIALS, SIDES, assess, checked, label
from clicomap.reporting.printing_voc import build
from .conversation_state import archive_result, result_revision
from .extraction_grounding import number_value
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


NUM=r'[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
SEP=r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
Q=r'kg|㎏|킬로그램|L(?![A-Za-z])|ℓ|리터'
C=r'g\s*/\s*(?:L(?![A-Za-z])|ℓ|리터)|(?:질량|중량|wt)\s*%|%'
D=r'kg\s*/\s*(?:L|ℓ|리터|m³|m3)|g\s*/\s*(?:mL|밀리리터|cm³|cm3)'
COMMON_SIDE=r'전후\s*(?:모두|같게)|양쪽\s*(?:모두)?|두\s*안\s*모두|공통'
MATERIAL=re.compile(r'(?P<ink>(?:인쇄\s*)?잉크)|(?P<cleaner>(?:장비\s*)?(?:세정제|세척제|세척\s*용제))')
SIDE=re.compile(rf'(?<![가-힣])(?P<both>{COMMON_SIDE})'
                r'|(?<![가-힣])(?P<base>기준|기존|교체\s*전)|(?<![가-힣])(?P<policy>대안|신규|교체\s*후)')
HEAD=re.compile(r'(?<![가-힣])(?:기준|기존|대안|신규|교체\s*[전후])\s*(?:의\s*)?$')
OPEN=re.compile(r'인쇄소|인쇄\s*(?:공정|업체|사업장)|공공간행물')
NUMBERED=re.compile(r'새\s*(?:대화|질문)|처음부터|다른\s*(?:사업|정책|지역)')
REPLAY='확인한 인쇄 재료 조건으로 다시 계산'
FLAGS={
    'same_observation':re.compile(r'(?:관측|측정)\s*(?:비교\s*)?(?:조건|범위)(?:은|는|이|가)?\s*(?:동일(?:합니다|해요|하다)?|같습니다)(?![가-힣])|같은\s*기간.{0,16}같은\s*(?:공정|배출)\s*경계(?!가\s*아니)'),
    'source_reference':re.compile(r'서울\s*(?:인쇄|잉크)\s*(?:공개|참고)\s*(?:사례|산정)'),
    'mode_evidence':re.compile(r'(?:성분표|성적서|SDS).{0,45}(?:측정|실측|관측).{0,18}(?:역할|사용|쓰)|측정\s*근거\s*(?:보기|확인)',re.I),
}
PATTERNS={
    'observed':rf'(?:(?:실측|측정|관측)\s*(?:공기\s*)?방출(?:량)?|(?:공기\s*)?방출\s*(?:실측|측정|관측)량?){SEP}(?P<value>{NUM})\s*(?P<unit>kg|㎏|킬로그램)',
    'density':rf'(?:제품\s*)?밀도{SEP}(?P<value>{NUM})\s*(?P<unit>{D})',
    'airborne':rf'(?:공기\s*(?:배출|방출)\s*분율|(?:공기\s*)?방출(?:률|분율)|배출분율){SEP}(?P<value>{NUM})\s*(?P<unit>%)',
    'content':rf'(?:(?:VOC\s*)?(?:함유(?:량|율)|함량|질량(?:\s*%)?){SEP}(?:(?:{COMMON_SIDE})\s*)?(?P<value>{NUM})\s*(?P<unit>{C})|(?P<bare>{NUM})\s*(?P<bare_unit>g\s*/\s*(?:L|ℓ|리터)|(?:질량|중량|wt)\s*%))',
    'quantity':rf'(?:(?:사용\s*(?:량)?|투입\s*(?:량)?){SEP})?(?P<value>{NUM})\s*(?P<unit>{Q})(?!\s*/)',
}
DELTA=re.compile(rf'(?:사용\s*(?:량)?(?:은|는|이|가)?\s*)?(?:오히려\s*)?(?P<value>{NUM})\s*(?P<unit>{Q})\s*(?P<change>늘|증가|줄|감소)',re.I)
DELTA_LABEL=re.compile(rf'사용량\s*증감{SEP}(?P<value>{NUM})\s*(?P<unit>{Q})(?!\s*/)',re.I)
CHANGE=re.compile(rf'\s*(?:에서|→)\s*(?P<value>{NUM})\s*(?P<unit>{C})(?:으?로)?',re.I)
QUANTITY_CHANGE=re.compile(rf'\s*(?:에서|→)\s*(?P<value>{NUM})\s*(?P<unit>{Q})(?!\s*/)(?:으?로)?',re.I)
RANGE=re.compile(r'\s*(?:~|∼|또는|이상|이하|미만|초과)')
SEPARATE=re.compile(r'두\s*(?:행|재료|물질)|(?:재료|물질)별.{0,12}(?:비교|표시|보여)')
ASK_AIR=re.compile(r'(?:공기\s*(?:에\s*)?(?:방출|배출)|방출량).{0,15}(?:얼마|감축|계산|비교|추정)')
ASK_OBSERVED=re.compile(r'(?:실측|관측|측정)(?:한)?\s*(?:공기\s*)?방출(?:량)?')
OBSERVED_DIFFERS=re.compile(r'(?:관측|측정)\s*(?:조건|범위)(?:은|는|이|가)?\s*(?:다릅니다|달라요|다름|동일하지\s*않)')
SAME_AS_BASE=re.compile(r'(?:(?:기준|교체\s*전|전후|양쪽)(?:과|도)?\s*)?(?:똑)?같(?:아요|습니다|게\s*(?:해주세요|해\s*줘))\s*[.!]?')
FULL_AMOUNT=re.compile(rf'(?P<value>{NUM})\s*(?P<unit>{Q}|{D}|{C})(?:입니다|이에요|이요|요)?[.!]?',re.I)
COUNT=re.compile(r'(?:인쇄소|업체|사업장)\s*(?P<count>[1-9]\d*|한|두|세|네)\s*(?:곳|개소)|(?P<before>[1-9]\d*)\s*(?:곳|개소)\s*(?:의\s*)?(?:인쇄소|업체|사업장)')
PER_SITE=re.compile(r'곳당|업체당|사업장당|한\s*곳당|개소당')
LIMIT_SCOPE=re.compile(r'(?<![가-힣])(?:월간|연간|한\s*달|1년)(?![가-힣])')


def _normalize(field,value,unit):
    number=number_value(value.replace('−','-'))
    unit=unit.lower().replace(' ','')
    if field=='density':
        if unit in ('kg/m³','kg/m3'):
            number/=1000
        unit='kg/L'
    elif field in ('quantity','delta','observed'):
        unit='kg' if unit in ('kg','㎏','킬로그램') else 'L'
    elif field=='content':
        unit='%' if '%' in unit else 'g/L'
    return checked(field,number,unit),unit


def _material_spans(text):
    matches=list(MATERIAL.finditer(text))
    for i,m in enumerate(matches):
        lead=text[max(0,m.start()-14):m.start()]
        heading=HEAD.search(lead)
        start=m.start()-(len(heading[0]) if heading else 0)
        stop=matches[i+1].start() if i+1<len(matches) else len(text)
        yield m.lastgroup,text[start:stop]


def extract(text,previous,pending,place,*,opening):
    records={}
    def store(key,value,quote,title):
        if key in records and records[key]['value']!=value:
            raise ValueError(f'{title}의 값이 둘 이상입니다. 적용할 값 하나를 알려주세요.')
        records[key]=dict(key=key,value=value,quote=quote.strip(),label=title)

    def set_value(material,side,field,value,unit,quote):
        number,unit=_normalize(field,value,unit)
        for role in SIDES if side=='both' else (side,):
            key=f'{material}_{role}_{field}'
            store(key,number,quote,label(key))
            if field in ('quantity','content'):
                store(key+'_unit',unit,quote,label(key)+' 단위')

    if place:
        store('place',place[0],place[1],'대상 지역')
    if match:=COUNT.search(text):
        count=match['count'] or match['before']
        value={'한':1,'두':2,'세':3,'네':4}.get(count)
        store('printing_site_count',int(count) if value is None else value,match[0],'대상 인쇄소 수')
    if match:=LIMIT_SCOPE.search(text):
        period={'한 달':'월간','1년':'연간'}.get(match[0],match[0])
        if previous.get('period') and previous['period']!=period and any(k.startswith(tuple(MATERIALS)) for k in previous):
            raise ValueError('평가 기간을 바꾸려면 새 기간의 잉크·세정제 장부를 확인해 주세요.')
        store('period',period,match[0],'입력 기간')
    if 'printing_site_count' in records and previous.get('printing_site_count') and records['printing_site_count']['value']!=previous['printing_site_count'] and any(
            k.startswith(tuple(MATERIALS)) for k in previous):
        raise ValueError('사업장 수가 달라졌습니다. 새 사업장 범위의 재료 사용량을 확인해 주세요.')
    evidence=False
    for key,pattern in FLAGS.items():
        if match:=pattern.search(text):
            if key=='mode_evidence':
                evidence=True
                store('mode','evidence',match[0],'제품 성분과 공기 측정의 근거')
            else:
                store(key,True,match[0],'같은 기간·공정의 관측 비교' if key=='same_observation' else '서울 인쇄 공개 사례')
    if match:=re.search(r'(?:대안|두\s*행|물질별|재료별).{0,16}(?:나눠|비교|표시|보여)',text):
        if not evidence:
            store('mode','compare',match[0],'재료별 전후 비교')
    if match:=SEPARATE.search(text):
        store('include_both',True,match[0],'잉크와 세정제 공동 비교')
    if not evidence:
        if match:=OBSERVED_DIFFERS.search(text):
            store('same_observation',False,match[0],'관측 기간·공정이 다름')
        if match:=ASK_OBSERVED.search(text):
            store('request_observed',True,match[0],'공기 방출 실측 비교')
        elif match:=ASK_AIR.search(text):
            store('request_air',True,match[0],'재료별 공기방출량 추정')

    spans=list(_material_spans(text))
    if not spans and pending and pending.split('_',1)[0] in MATERIALS and not pending.endswith('_unit'):
        material,side,field=pending.split('_',2)
        if m:=FULL_AMOUNT.fullmatch(text):
            if m['unit']=='%' and field not in ('content','airborne'):
                return list(records.values())
            if field in PATTERNS and re.fullmatch({'density':D,'quantity':Q,'observed':'kg|㎏|킬로그램',
                                                    'content':C,'airborne':'%'}[field],m['unit'],re.I):
                set_value(material,side,field,m['value'],m['unit'],m[0])
        elif side=='policy' and field in ('quantity','content','airborne') and SAME_AS_BASE.fullmatch(text):
            key=f'{material}_base_{field}'
            if key in previous:
                store(pending,previous[key],text,label(pending))
                if field in ('quantity','content'):
                    store(pending+'_unit',previous[key+'_unit'],text,label(pending)+' 단위')
    for material,span in spans:
        if PER_SITE.search(span):
            raise ValueError('사업장별 사용량은 입력 범위의 합계(kg 또는 L)로 알려주세요.')
        if delta:=DELTA.search(span) or DELTA_LABEL.search(span):
            number,unit=_normalize('delta',delta['value'],delta['unit'])
            verb=delta.groupdict().get('change')
            number=(-abs(number) if verb in ('줄','감소') else abs(number)) if verb else number
            store(material+'_delta',number,delta[0],MATERIALS[material]+' 대안 사용량 증감')
            store(material+'_delta_unit',unit,delta[0],MATERIALS[material]+' 증감 단위')
        occupied=[delta.span()] if delta else []
        sides=list(SIDE.finditer(span))
        for field,pattern in PATTERNS.items():
            for m in re.finditer(pattern,span,re.I):
                if any(m.start()<end and m.end()>start for start,end in occupied):
                    continue
                value_at=m.start('value') if m.groupdict().get('value') is not None else m.start('bare')
                side=next((v.lastgroup for v in reversed(sides) if v.end()<=value_at),None)
                tail=span[m.end():]
                before=span[:m.start()]
                if RANGE.match(tail) or re.search(r'\d\s*[~∼]\s*$',before):
                    raise ValueError(f'{MATERIALS[material]}에 적용할 값 하나를 지정해 주세요.')
                if field in ('airborne','observed') and side is None:
                    raise ValueError(f'{MATERIALS[material]}의 기준과 대안에 적용할 방출 조건을 각각 알려주세요.')
                value=m.groupdict().get('value') or m['bare']
                unit=m.groupdict().get('unit') or m['bare_unit']
                quote=m[0]
                change=(CHANGE if field=='content' else QUANTITY_CHANGE).match(tail) if field in ('content','quantity') else None
                if change:
                    quote+=change[0]
                    if not previous and side not in ('both','policy'):
                        set_value(material,'base',field,value,unit,quote)
                    elif previous and not side:
                        raise ValueError(f'{MATERIALS[material]} {LABELS[field]}을 바꿀 기준 또는 대안을 지정해 주세요.')
                    set_value(material,side if previous and side else 'policy',field,change['value'],change['unit'],quote)
                    occupied.append((m.start(),m.end()+change.end()))
                    continue
                if not side and field!='quantity':
                    raise ValueError(f'{MATERIALS[material]} {LABELS[field]}의 기준 또는 대안을 알려주세요.')
                if not side and re.search(r'(?:감축|감소|줄|절감|증가|방출)',tail[:14]):
                    continue
                set_value(material,side or 'base',field,value,unit,quote)
                occupied.append(m.span())
        remaining=''.join(' ' if any(start<=i<end for start,end in occupied) else char for i,char in enumerate(span))
        if re.search(rf'{NUM}\s*(?:{Q}|{C})',remaining,re.I):
            raise ValueError(f'{MATERIALS[material]}의 나머지 수치가 어느 조건인지 확인해 주세요.')
    if not records and opening:
        match=OPEN.search(text)
        store('mode','compare',match[0],'인쇄 VOC 재료별 비교')
    return list(records.values())


def _pending(fields,work):
    if fields.get('mode')=='evidence' or (fields.get('source_reference') and not any(k.startswith(tuple(MATERIALS)) for k in fields)):
        return None,None
    with_values=[m for m in MATERIALS if any(k.startswith(m+'_') for k in fields)]
    pairs=list(MATERIALS) if fields.get('include_both') else with_values or ['ink']
    pairs.sort(key=lambda material: material+'_delta' not in fields)
    if fields.get('request_observed'):
        for material in pairs:
            item=work['materials'][material]
            for side in SIDES:
                key=f'{material}_{side}_observed'
                if item['observed'][side] is None:
                    return key,f'{label(key)}(kg)을 알려주세요.'
            if item['conflict']:
                return None,f'{MATERIALS[material]}의 사용량·관측량 단위와 공정 경계를 확인해 주세요.'
        if not fields.get('same_observation'):
            return None,'두 측정값은 같은 길이의 집계 기간과 같은 공정·배출 경계에서 얻었나요? 같다면 “관측 범위가 동일합니다”라고 알려주세요.'
        return None,None
    for material in pairs:
        item=work['materials'][material]
        for side,values in item['raw'].items():
            prefix=material+'_'+side+'_'
            if values['quantity'] is None:
                note=' (기준과 같으면 전후 사용량을 함께 적어 주세요)' if side=='policy' else ''
                return prefix+'quantity',f'{label(prefix+"quantity")}(kg 또는 L)을 알려주세요{note}.'
            if values['content'] is None:
                return prefix+'content',f'{label(prefix+"content")}(질량% 또는 g/L)을 알려주세요.'
            if values['converted'] is None:
                return prefix+'density',f'{label(prefix+"density")}(kg/L)를 알려주세요.'
            if fields.get('request_air') and fields.get(prefix+'airborne') is None:
                return prefix+'airborne',f'{label(prefix+"airborne")}(%)을 알려주세요.'
    return None,None


def _public_reference(voc):
    records=(voc or {}).get('records',{}).get('records',())
    return next((r for r in records if r['id']=='ink-2024'),None)


def try_respond(previous,text,regions,*,voc=None,config=None):
    from .conversation import new_state

    if not isinstance(text,str) or not text.strip():
        return None
    opening=bool((OPEN.search(text) and {'ink','cleaner'}<=set(m.lastgroup for m in MATERIAL.finditer(text))) or FLAGS['source_reference'].search(text))
    old=previous or new_state()
    active=old.get('route')==KIND and not NUMBERED.search(text)
    if not (opening or active):
        return None
    draft=deepcopy(old['fields']) if active else {}
    recheck=(old.get('clarification') or {}).get('field') if active else None
    code,issue=resolve(text,regions)
    place=city_label(text,regions) if code is None else None
    if code:
        name=next(row['name'] for row in regions if row['code']==code)
        quote=next((word for word in reversed(name.split()) if word in text),None)
        if quote and (opening or is_region_reply(text,code,regions) or re.search(r'지역|대상',text)):
            place=(name,quote)
    s=deepcopy(old)
    try:
        records=extract(text,draft,recheck,place,opening=opening)
        if not records and not (active and text.splitlines()[0]==REPLAY):
            return None
        if issue and not place and not draft.get('place'):
            raise ValueError(str(issue))
        changes={row['key']:row['value'] for row in records}
        if place and draft.get('place') and place[0]!=draft['place']:
            draft={k:v for k,v in draft.items() if k in ('mode','include_both','request_air','request_observed','source_reference')}
        for material in MATERIALS:
            if material+'_policy_quantity' in changes and material+'_delta' not in changes:
                draft.pop(material+'_delta',None)
                draft.pop(material+'_delta_unit',None)
            if material+'_delta' in changes and material+'_policy_quantity' not in changes:
                draft.pop(material+'_policy_quantity',None)
                draft.pop(material+'_policy_quantity_unit',None)
        fields=draft|changes
        if fields.get('mode')=='evidence' and any(key.startswith(tuple(MATERIALS)) for key in changes) and 'mode' not in changes:
            fields['mode']='compare'
        approved=select(text,records,'인쇄 잉크 또는 세정제의 기준·대안과 사용량·함유량·실측 방출을 구분해 주세요.',config) if config and records else []
        work=assess(fields)
        target,prompt=_pending(fields,work)
        question=(((old.get('question') or '')+'\n추가 조건: ' if active else '')+text)[-4000:]
        ref=(_public_reference(voc) or ((old.get('result') or {}).get('adapter_request') or {}).get('reference')) if fields.get('source_reference') else None
        result=build(fields,question,prompt,ref)
    except (ValueError,ProviderError) as exc:
        rejected=isinstance(exc,ProviderError)
        prompt='이번 수정에서 재료, 기준·대안과 넣을 수치를 다시 확인해 주세요.' if rejected else str(exc)
        mode='llm_rejected' if rejected else 'local'
        extraction=dict(message=text,interpreter=mode,read_only=True,applied_fields={})
        if rejected:
            extraction['failure_code']=exc.code
        s.update(route=KIND,revision=old['revision']+1,interpreter=mode,extraction=extraction,view_request='대화',
                 clarification=dict(prompt=prompt,choices=[],reason='인쇄 재료 입력 재확인'),
                 messages=[*old['messages'][-38:],dict(role='user',content=text),dict(role='assistant',content=prompt)])
        if s.get('result'):
            s['result_revision']=result_revision(old)
        return s
    archive_result(s)
    for key in ('view_request','pending_recheck'):
        s.pop(key,None)
    mode='compatible_llm' if approved else 'local'
    extraction=dict(message=text,interpreter=mode,applied_fields=changes)
    if approved:
        extraction.update(ai_updates=changes,proposals=[dict(key=row['label'],value=row['value'],quote=row['quote'],
                          status='accepted',reason='재료·기준/대안·단위의 원문 대조') for row in approved])
    else:
        extraction['local_updates']=changes
    s.update(route=KIND,revision=old['revision']+1,fields=fields,question=question,result=result,interpreter=mode,extraction=extraction,
             clarification=dict(field=target,prompt=prompt,choices=[],reason='다음 계산에 필요한 재료 입력') if prompt else None,
             messages=[*old['messages'][-38:],dict(role='user',content=text),
                       dict(role='assistant',content='\n\n'.join(filter(None,(result['summary'],prompt))))])
    return s
