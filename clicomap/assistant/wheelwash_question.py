"""Ground the scope, traffic, costs and emission inputs for wheel washing."""

from copy import deepcopy
import re

from clicomap.planning.wheelwash import CAPSS_SILT, EPA_K, IDLE_SPECIES, INTS, SPECS, missing
from clicomap.reporting.wheelwash import KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, TAIL
from .source_draft import SourceDraft, add_input, numeric_replies
from .source_selection import select


FLAGS={
    'same_stream':'같은 배출원에서 직전 단계 남은 배출 기준',
    'dry_paved':'같은 건조 포장도로 조건',
}
UNITS={'대/일':r'대(?:\s*/\s*일)?(?!\s*/)','대/시간':r'대\s*/\s*(?:시간|h)',
       '일':r'일','원':r'원(?!\s*/)','원/대':r'원\s*/\s*대','분/대':r'분(?:\s*/\s*대)?(?!\s*/)',
       'g/시간':r'g\s*/\s*(?:시간|h)','g/m²':r'g\s*/\s*(?:m[²2]|㎡)','km':r'km(?!\s*/)',
       'km/시간':r'km\s*/\s*(?:시간|h)','톤':r'(?:톤|t)(?!\s*/)','kg':r'kg(?!\s*/)',
       '%':r'%|퍼센트'}
ALIASES={
    'trips':r'(?<!후\s)하루\s*(?:덤프\s*)?트럭\s*(?:통과|운행|대수)?',
    'next_trips':r'변경\s*후\s*하루\s*(?:덤프\s*)?트럭\s*(?:통과|운행|대수)?',
    'days':r'평가\s*가동일(?:수)?|비교\s*가동일(?:수)?',
    'sep_unit':r'개별안(?:의)?\s*대당\s*(?:세륜\s*)?운영비',
    'shared_unit':r'공용안(?:의)?\s*대당\s*(?:세륜\s*)?운영비',
}
SITE=r'토공사|토공\s*현장|공사장|건설\s*현장|흙\s*반출|공사\s*현장'
SCOPE=r'세륜|덤프\s*트럭|반출\s*토사'
TWO_SITES=r'(?:현장|공사장)\s*(?:두|2)\s*곳|(?:두|2)\s*(?:곳의\s*)?(?:토공사\s*)?(?:현장|공사장)|각각.{0,18}공용'
RELEVANT=r'덤프\s*트럭|토사|세륜|공회전|재비산|노면|실트|공용안|개별안|가동일|시간당\s*처리'
GROWTH=re.compile(rf'하루\s*(?:덤프\s*)?트럭(?:이|은|을)?\s*(?P<old>{NUM})\s*대(?:\s*/\s*일)?\s*(?:에서|→|->)\s*(?P<new>{NUM})\s*대')
ATTRIBUTION=r'측정소\s*(?:한|1)\s*곳.{0,28}(?:기여|나눌)|현장.{0,12}기여(?:도를|를)?.{0,14}(?:나눠|나눌|구분)'
COMBINED=r'포장.{0,8}세륜.{0,8}덮개.{0,22}(?:겹|순차|같은\s*배출)|세\s*대책.{0,15}(?:순차|겹)'
SITE_CHANGE=r'다른\s*(?:현장|도로|구간)(?:으로|로|을)\s*(?:바꿔|변경|검토)'
SILT_OPTIONS=tuple((grade,f'개별안 CAPSS {grade} 적용') for grade in CAPSS_SILT)
SILT_REFERENCE=re.compile(r'개별안(?:은|에|의)?\s*CAPSS\s*('+
                          '|'.join(re.escape(grade) for grade in CAPSS_SILT)+r')\s*(?:적용|사용)',re.I)


def _items(text,pending,mode):
    candidates={}
    issues={}

    def add(key,value,quote,label=None):
        add_input(candidates,issues,key,value,quote,label or SPECS[key][0])

    for key,(label,unit) in SPECS.items():
        pattern=ALIASES.get(key,re.escape(label).replace(r'\ ',r'\s*'))
        expr=rf'(?P<value>{MONEY_NUM if unit.startswith("원") else NUM})\s*(?:{UNITS[unit]})'
        matches=list(re.finditer(rf'(?:{pattern}){ATTACH}{expr}',text,re.I))
        if not matches and pending==(key,):
            matches=numeric_replies(expr,text)
        if not matches and re.search(rf'(?:{pattern}){ATTACH}[+-]?\d',text,re.I):
            issues[key]=f'{label}의 값을 {unit} 단위로 알려주세요.'
        for match in matches:
            tail=text[match.end():]
            if re.match(NEG,tail):
                continue
            if key=='trips' and GROWTH.search(text[match.start():]):
                continue
            if re.match(TAIL,tail):
                issues[key]=label+'에 비교 기준을 한 값으로 알려주세요.'
                continue
            value=number_value(match['value'])
            add(key,int(value) if key in INTS and value.is_integer() else value,match[0])
    if match:=GROWTH.search(text):
        if not re.match(r'\s*(?:으)?로\s*(?:바뀌|늘|줄)지\s*않',text[match.end():]):
            for key,group in (('trips','old'),('next_trips','new')):
                add(key,number_value(match[group]),match[0])
    for key,phrase in FLAGS.items():
        if match:=re.search(re.escape(phrase),text):
            tail=re.match(r'\s*(?:아닙|아니|으로\s*보지\s*않|취소|제외)',text[match.end():])
            add(key,not bool(tail),match[0]+(tail[0] if tail else ''),phrase)
    for match in SILT_REFERENCE.finditer(text):
        tail=re.match(r'\s*(?:하지\s*않|하지\s*말|안\s*함|하지\s*않고|취소|제외)',text[match.end():])
        add('silt_reference',None if tail else match[1],match[0]+(tail[0] if tail else ''),'개별안 CAPSS 도로 등급')
    if mode in ('idle','road'):
        key='idle_species' if mode=='idle' else 'road_species'
        species=list(re.finditer(r'(?<![a-z])(?:NOx|PM\s*2\.5|PM\s*10|CO2|CO)(?![a-z0-9])',text,re.I))
        names={p.upper():p for p in IDLE_SPECIES}
        if species:
            recognized=[names[re.sub(r'\s+','',match[0]).upper()] for match in species]
            if len(set(recognized))>1 and not re.search(r'말고|대신|아니라',text):
                issues[key]='이번 기록에 적용할 배출물질을 한 가지 알려주세요.'
            elif mode=='road' and recognized[-1] not in EPA_K:
                issues[key]='포장도로 재비산은 PM10과 PM2.5 중 하나를 적용합니다.'
            else:
                add(key,recognized[-1],text if len(set(recognized))>1 else species[-1][0],'적용할 배출물질')
    return list(candidates.values()),issues


def try_respond(previous,text,regions,*,config=None):
    old=previous or {}
    active=old.get('route')==KIND and not re.search(r'새\s*(?:질문|대화)|처음부터',text)
    opening=all(re.search(pattern,text) for pattern in (SITE,SCOPE,TWO_SITES))
    if not (active or opening):
        return None
    if not opening and re.search(r'보일러|항만|선박|세탁|내일.{0,15}농도|운동장',text):
        return None
    from .conversation import new_state

    saved=deepcopy(old or new_state())
    fields=saved['fields'].copy() if active else {}
    draft=SourceDraft(old,KIND,active)
    pending=draft.keys
    question=((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    archive_result(saved)
    state=new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(content,keys=(),prompt=''):
        if prompt:
            choices=[FLAGS[key] for key in keys if key in FLAGS]
            if keys==('idle_species',):
                choices.extend(IDLE_SPECIES)
            if keys==('road_species',):
                choices.extend(EPA_K)
            if keys==('silt_sep',):
                choices.extend(label for _,label in SILT_OPTIONS)
            state['clarification']=dict(prompt=prompt,choices=choices,reason='같은 두 현장과 비용, 세륜 용량 및 배출 경계를 맞춥니다.')
        if keys:
            state['pending_recheck']=dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(content,prompt)))))
        return state

    def hold(message,keys=pending):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return reply('',keys,message)

    try:
        mode=draft.saved.get('mode',fields.get('mode','compare'))
        if re.search(ATTRIBUTION,text):
            mode='attribution'
        elif re.search(COMBINED,text):
            mode='combined'
        elif GROWTH.search(text):
            mode='growth'
        elif SILT_REFERENCE.search(text) or re.search(r'실트부하|실트\s*부하|같은 건조 포장도로|도로\s*재비산|포장도로.{0,16}PM',text):
            mode='road'
        elif re.search(r'공회전',text):
            mode='idle'
        elif opening and re.search(r'공용.{0,24}(?:비교|설치)|개별.{0,24}공용',text) or active and re.search(r'두\s*(?:안|대안).{0,20}총\s*비용.{0,14}비교',text):
            mode='compare'
        items,issues=_items(text,pending,mode)
        region,issue=resolve(text,regions)
        if region and (opening or is_region_reply(text,region,regions) or '지역은' in text):
            name=next(row['name'] for row in regions if row['code']==region)
            items.append(dict(key='region',value=name,quote=text,label='대상 지역'))
        elif issue and '지역은' in text:
            return draft.keep_on_hold(hold(str(issue)))
        if match:=re.search(SITE_CHANGE,text):
            items.append(dict(key='new_site',value=True,quote=match[0],label='현장 범위 변경'))
        same_mode=mode==draft.saved.get('mode',mode)
        if mode!=fields.get('mode') and (not draft.saved or not same_mode):
            items.append(dict(key='mode',value=mode,quote=text,label='질문의 계산 또는 근거 목적'))
        if not (items or issues):
            if re.search(RELEVANT,text):
                return draft.keep_on_hold(hold(draft.prompt if draft.saved else '바꾸려는 세륜의 비교 조건과 수치 단위를 알려주세요.'))
            return None
        changes={item['key']:item['value'] for item in items}
        last_region=draft.prior_value('region',fields.get('region'))
        new_site=changes.get('new_site') or 'region' in changes and last_region not in (None,changes['region'])
        if new_site and mode!=fields.get('mode') and same_mode:
            mode=fields.get('mode','compare')
        items,issues=draft.combine(items,issues,same_scope=same_mode and not new_site)
        if issues:
            return draft.store(hold(' '.join(issues.values()),tuple(issues)),items,issues,mode=mode)
        selection_text=draft.with_sources(text,items)
        edits={item['key']:item['value'] for item in items}
        if edits.pop('new_site',False) or 'region' in edits and fields.get('region') not in (None,edits['region']):
            fields={key:value for key,value in fields.items() if key in ('region','mode')}
        if edits.get('idle_species',fields.get('idle_species'))!=fields.get('idle_species'):
            fields.pop('idle_factor',None)
        if 'silt_sep' in edits:
            fields.pop('silt_reference',None)
        if 'trips' in edits and fields.get('trips') not in (None,edits['trips']):
            for key in ('peak_a','peak_b','peak_shared','sep_idle','shared_idle'):
                fields.pop(key,None)
        proposed={'mode':mode,**fields,**edits}
        accepted=select(selection_text,items,'두 건설 현장의 세륜 비교입니다. 일 통과 차량 수와 시간당 첨두, 고정·대당 비용, '
                        '실제 공회전과 도로 재비산, 순차 감축의 분모를 구분하세요.',config) if config is not None else []
        result=build(proposed,question)
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return draft.keep_on_hold(hold('이번 입력은 AI 확인을 통과하지 못했습니다. 바꿀 항목과 수치·단위를 알려주세요.'))
    except (ValueError,OverflowError) as error:
        return draft.keep_on_hold(hold(str(error)))
    state.update(fields=proposed,result=result)
    if accepted:
        changes={item['key']:item['value'] for item in accepted}
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=changes,applied_fields=changes,
                                 proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],status='accepted',
                                                 reason='원문의 조건·값·단위를 대조') for item in accepted])
    return reply(result['summary'],*missing(proposed,result['document']['work']))
