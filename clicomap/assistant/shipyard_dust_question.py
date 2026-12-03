"""Extract shipyard work, cost and monitoring inputs with explicit unit boundaries."""

from copy import deepcopy
import re

from clicomap.planning.shipyard_dust import SAND,SPECS,WIND_ACTIVITY_FIELDS,missing
from clicomap.reporting.shipyard_dust import KIND,build

from .conversation_state import archive_result,result_revision
from .extraction_grounding import MONEY_NUM,NEG,NUM,number_value
from .provider import ProviderError
from .region_intake import is_region_reply,resolve
from .shore_cost_boundary_question import ATTACH,TAIL
from .source_selection import select


YARD = r'(?:수리\s*)?조선소|선체|선박\s*수리'
WORK = r'연마|연삭|블라스팅|샌드\s*블라스트'
PM = r'PM\s*10|PM\s*2\.5|총\s*먼지'
CHOICES = {
    'sand':('EPA 연강 모래 분사 대용값 적용',),
    'extra_pause':('기존 기준에서 하던 작업을 추가 중지',),
    'worker_matched':('같은 유사노출군의 같은 입경·채취방법·평균시간의 작업자 개인측정',),
    'resident_matched':('같은 주민 지점의 같은 입경·평균기간으로 실시한 전후 측정',),
}
UNITS = {
    '활동':r'(?P<basis>(?:톤|t)|(?:시간|h))\s*/\s*년',
    '계수':r'kg\s*/\s*(?P<basis>(?:톤|t)|(?:시간|h))(?![A-Za-z/]|\s*/)',
    '원':r'원(?!\s*/)','원/년':r'원\s*/\s*년','%':r'%|퍼센트',
    'µg/m³':r'(?P<milli>m|[µμu])g\s*/\s*m[³3]',
}
ALIASES = {
    'activity':r'기준\s*연간\s*연마(?:재)?\s*(?:사용|가동|작업)량|연간\s*(?:기준\s*)?연마(?:재)?\s*(?:사용|가동|작업)량',
    'capture':r'(?:옥내|실내)\s*(?:집진\s*)?포집률|집진\s*포집률',
    'filter':r'집진기\s*(?:입구\s*대비\s*)?제거율|필터\s*제거율',
    'escape':r'미포집\s*(?:먼지의?\s*)?실외\s*유출률',
    'exhaust':r'(?:집진기\s*통과\s*(?:잔여분의?\s*)?)?실외\s*배기율',
    'mask':r'(?:보호구|마스크)\s*지급비',
    'worker_before':r'작업자\s*(?:개인\s*측정\s*)?(?:기준|사전|전)\s*(?:농도)?',
    'worker_after':r'작업자\s*(?:개인\s*측정\s*)?(?:대안|사후|후)\s*(?:농도)?',
    'resident_before':r'주민\s*(?:지점\s*)?(?:기준|사전|전)\s*(?:농도)?',
    'resident_after':r'주민\s*(?:지점\s*)?(?:대안|사후|후)\s*(?:농도)?',
}
RELEVANT = re.compile(r'연마|집진|공법|포집|방진|실외|작업자|주민\s*(?:노출|측정)|측정\s*(?:위치|지점)|강풍|유출률|배기율|마스크|보호구')
RESET = re.compile(r'새\s*(?:대화|질문)|처음부터|다른\s*(?:현장|조선소|사업장)')
OUTSIDE = re.compile(r'보일러|육상전력|전기\s*지게차|내일.{0,15}농도|공기\s*청정기|학교\s*교실')
EDIT = re.compile(r'(?:바뀌|달라|옮겼|옮긴|이전한|다릅|변경)')
PAUSE_SHARE = re.compile(rf'(?:연간|1년)\s*(?:(?:기준|전체|계획|예정|연마(?:재)?|작업)\s*)*'
                         rf'(?:작업량|물량)\s*(?:의|중|에서)\s*(?P<value>{NUM})\s*(?:%|퍼센트)'
                         r'\s*(?:은|는|을|를|만)?\s*(?:강풍일에(?:만)?\s*|바람이\s*강한\s*날에\s*)?'
                         r'(?P<extra>추가(?:로)?\s*)?(?:멈추|멈춰|중단|중지|쉬)(?!(?:지\s*않|하지\s*않))')
CATCHUP_SHARE = re.compile(rf'(?:중지|중단|멈춘|멈추는)(?:한|할)?\s*(?:작업량|작업|물량)\s*(?:의|중|에서)\s*'
                           rf'(?P<value>{NUM})\s*(?:%|퍼센트)\s*(?:은|는|을|를|만)?\s*'
                           r'(?P<when>같은\s*해(?:에)?|연내(?:에)?|올해\s*안(?:에)?|다른\s*날(?:에)?)\s*'
                           r'(?:다시\s*(?:하(?:고|게|는|기로|며|여|겠(?:습니다|어요)|죠)|'
                           r'해(?:요|서|보|주)|할(?:게| 예정| 계획)|합니다)|재배치(?!하지\s*않))')
WIND_DAY_SHARE = re.compile(r'(?:강풍일\s*비율|강풍일이|(?:절반|\d+\s*%)(?:가|는|만)?\s*강풍일)')
WIND_DAY_NOTE = '강풍일 비율로는 중지 물량을 환산할 수 없습니다. 연간 연마 작업량 중 실제로 멈출 양이나 비율을 알려주세요.'
NEGATED_ACTION = re.compile(r'\s*(?:(?:하는|한다는|하는\s*것|할)\s*(?:게|건|일은|것은)?\s*(?:아니|않|없)|(?:을|를)\s*하지\s*않)')
NEGATED_CHOICE = r'\s*(?:[은는이가을를]\s*)?(?:하지|않|아[니닙닌]|말고|빼|제외)'
CHANGED_LOCATION = re.compile(r'(?P<worker>작업자\s*)?(?:개인\s*)?측정\s*(?:장소|위치|지점).{0,20}'
                              r'(?:바뀌(?!지)|옮(?!기지)|달라(?!지지)|변경(?!하지))')


def _mode(text,current):
    if CHANGED_LOCATION.search(text):
        return 'monitoring'
    if re.search(r'개인\s*측정|작업자\s*노출|주민\s*(?:노출|농도|지점)',text):
        return 'exposure'
    if (PAUSE_SHARE.search(text) or CATCHUP_SHARE.search(text) or
            re.search(r'(?:강풍|바람|풍속).{0,28}(?:중지|정지|멈추)|중지안|재배치할\s*연마',text)):
        return 'wind'
    if re.search(r'옥내화|이전비|보강비|포집률|실외\s*배기율',text) and current in ('wind','monitoring','exposure'):
        if not re.search(r'노출|측정',text):
            return 'relocate'
    return current


def _items(text,pending,mode,fields):
    rows = {}
    direct = set(pending) if len(pending)==1 or tuple(pending) in WIND_ACTIVITY_FIELDS else set()

    def add(key,value,quote,label=None):
        if key in rows and rows[key]['value']!=value:
            raise ValueError(rows[key]['label']+'을 하나로 확인해 주세요.')
        rows[key] = dict(key=key,value=value,quote=quote,label=label or SPECS[key][0])

    def value_from(key,unit,match):
        value = number_value(match['value'])
        if unit.startswith('원') and value.is_integer():
            value = int(value)
        if unit in ('활동','계수'):
            basis = 'tonne' if match['basis'].lower() in ('톤','t') else 'hour'
            add('basis',basis,match[0],'연마 활동과 계수의 공통 단위')
        elif unit=='µg/m³' and match['milli'].lower()=='m':
            value *= 1000
        add(key,value,match[0])

    for key,(name,unit,_) in SPECS.items():
        pattern = ALIASES.get(key,re.escape(name).replace(r'\ ',r'\s*'))
        number = MONEY_NUM if unit.startswith('원') else NUM
        expr = rf'(?P<value>{number})\s*(?:{UNITS[unit]})'
        matches = list(re.finditer(rf'(?:{pattern}){ATTACH}{expr}',text,re.I))
        if not matches and key in direct:
            if match:=re.fullmatch(expr+r'\s*(?:입니다|이요|요|로)?[.!?]?',text,re.I):
                matches.append(match)
        for match in matches:
            if re.match(NEG,text[match.end():]):
                continue
            if re.match(TAIL,text[match.end():]):
                raise ValueError(name+'을 한 값으로 알려주세요.')
            value_from(key,unit,match)
    if mode=='wind':
        for match in PAUSE_SHARE.finditer(text):
            if NEGATED_ACTION.match(text[match.end():]):
                continue
            add('suspended_pct',number_value(match['value']),match[0])
            if match['extra'] and 'extra_pause' not in rows:
                add('extra_pause',True,match[0],CHOICES['extra_pause'][0])
        for match in CATCHUP_SHARE.finditer(text):
            if NEGATED_ACTION.match(text[match.end():]):
                continue
            if match['when'].startswith('다른') and not ({'catchup','catchup_pct'} & (fields.keys() | set(pending))):
                raise ValueError('다른 날에 다시 하는 작업이 같은 해 안에 끝나는지 알려주세요.')
            add('catchup_pct',number_value(match['value']),match[0])
    if mode in ('relocate','wind') and (kinds:=list(re.finditer(PM,text,re.I))):
        raw = [re.sub(r'\s+','',m[0]).upper() for m in kinds]
        if len(set(raw))>1:
            edit = re.search(rf'(?:{PM})\s*(?:말고|대신|이\s*아니라)\s*(?P<new>{PM})',text,re.I)
            if not edit or len(set(raw))!=2:
                raise ValueError('먼저 적용할 먼지 입경 한 가지를 알려주세요.')
            add('species',re.sub(r'\s+','',edit['new']).upper(),edit[0],'먼지 입경')
        else:
            add('species',raw[0],kinds[0][0],'먼지 입경')
    for key,phrases in CHOICES.items():
        if phrase:=next((q for q in phrases if q in text),None):
            negated = re.search(re.escape(phrase)+NEGATED_CHOICE,text)
            if negated and key.endswith('_matched'):
                add(key.replace('_matched','_moved'),True,negated[0],'전후 측정 조건 불일치')
            else:
                add(key,not bool(negated),negated[0] if negated else phrase,phrase)
        elif pending==(key,) and key!='sand' and re.fullmatch(r'(?:네|예|맞아요|그렇습니다|그렇게\s*해\s*주세요)[.!]?',text):
            add(key,True,text,phrases[0])
    if match:=re.search(r'실외\s*(?:전량\s*)?배기(?:합니다|해요|입니다|로\s*배출)',text):
        add('exhaust',100,match[0])
    if match:=re.search(r'(?:마스크|보호구)\s*(?:지급)?비.{0,28}(?:빼|제외)',text):
        add('mask_excluded',True,match[0],'보호구 비용 구분')
    if match:=CHANGED_LOCATION.search(text):
        person = 'worker' if match['worker'] else 'resident'
        add(person+'_moved',True,match[0],'작업자 측정 위치 변경' if person=='worker' else '주민 측정 지점 변경')
    if mode=='exposure':
        for prefix,person in (('worker','작업자'),('resident','주민')):
            if match:=re.search(rf'{person}\s*(?:측정\s*)?입경{ATTACH}(?P<kind>{PM}|호흡성\s*분진|흡입성\s*분진)',text,re.I):
                add(prefix+'_size',re.sub(r'\s+','',match['kind']).upper(),match[0],person+' 측정 입경')
    if match:=re.search(r'(?:구조물|선체|공법|연마재)(?:를|을|가|이|은|는)?\s*(?:바꿔|변경|다른)',text):
        add('changed_work',True,match[0],'연마 작업 조건 변경')
    return list(rows.values())


def _merge(fields,items):
    fields = fields.copy()
    changes = {row['key']:row['value'] for row in items}
    if 'region' in changes and 'region' in fields and changes['region']!=fields['region']:
        fields = {'mode':fields['mode']}
    if changes.pop('changed_work',False):
        fields = {key:value for key,value in fields.items() if key not in SPECS and key not in ('sand','basis','extra_pause')}
    if 'species' in changes and fields.get('species') not in (None,changes['species']):
        fields = {key:value for key,value in fields.items() if key not in {'gross_factor','baseline_factor','high_factor','low_factor',
                  'baseline_share','capture','filter','escape','exhaust','worker_matched','resident_matched'} and not key.endswith(('_before','_after'))}
    if 'basis' in changes and fields.get('basis') not in (None,changes['basis']):
        fields = {key:value for key,value in fields.items() if key not in {'activity','gross_factor','baseline_factor','high_factor',
                  'low_factor','suspended','catchup','suspended_pct','catchup_pct','sand'}}
    for absolute,share in WIND_ACTIVITY_FIELDS:
        if absolute in changes and share not in changes:
            fields.pop(share,None)
        if share in changes and absolute not in changes:
            fields.pop(absolute,None)
    if 'baseline_factor' in changes and 'baseline_share' not in changes:
        fields.pop('baseline_share',None)
    if 'baseline_share' in changes and 'baseline_factor' not in changes:
        fields.pop('baseline_factor',None)
    if changes.get('sand'):
        if changes.get('basis','tonne')!='tonne':
            raise ValueError('EPA 공개값의 기준은 연마재 톤입니다. 시간 기준과 분리해 주세요.')
        fields.pop('gross_factor',None)
        changes['basis'] = 'tonne'
    for person in ('worker','resident'):
        moved,matched,size = (person+'_'+key for key in ('moved','matched','size'))
        if changes.get(moved) or fields.get(moved) and changes.get(matched) or size in changes and fields.get(size) not in (None,changes[size]):
            fields = {key:value for key,value in fields.items() if key not in (person+'_before',person+'_after',matched,moved)}
    return {**fields,**changes}


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not RESET.search(text)
    opening = re.search(YARD,text) and re.search(WORK,text)
    if OUTSIDE.search(text) or not (active or opening):
        return None
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    fields = deepcopy(saved['fields']) if active else {}
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    mode = _mode(text,fields.get('mode','relocate'))
    if mode=='monitoring' and pending in (('worker_matched',),('resident_matched',)) and not EDIT.search(text):
        mode = 'exposure'
    archive_result(saved)
    state = new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(content,keys=(),prompt=''):
        if prompt:
            choices = [choice for key in keys for choice in CHOICES.get(key,())]
            if 'species' in keys:
                choices.extend(('직접 PM10','직접 PM2.5','총먼지'))
            if 'gross_factor' in keys and state['fields'].get('species') in SAND:
                choices.extend(CHOICES['sand'])
            state['clarification'] = dict(prompt=prompt,choices=choices,reason='같은 시설·공법·기간·입경을 맞춥니다.')
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(content,prompt)))))
        return state

    def hold(message):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return reply('',pending,message)

    try:
        items = _items(text,pending,mode,fields)
        day_share = (mode=='wind' and WIND_DAY_SHARE.search(text) and
                     not any(row['key'] in ('suspended','suspended_pct') for row in items))
        if mode==fields.get('mode')=='monitoring' and any(row['key'] in ('worker_matched','resident_matched') for row in items):
            mode = 'exposure'
        if mode!=fields.get('mode'):
            items.append(dict(key='mode',value=mode,quote=text,label='조선소 검토 항목'))
        region,issue = resolve(text,regions)
        if region and (opening or is_region_reply(text,region,regions)):
            name = next(row['name'] for row in regions if row['code']==region)
            items.append(dict(key='region',value=name,quote=text,label='대상 지역'))
        elif issue and '지역은' in text:
            return hold(str(issue))
        if not items:
            if day_share:
                return hold(WIND_DAY_NOTE)
            if active and RELEVANT.search(text):
                return hold('어느 공정의 입력값인지, 수치와 함께 단위를 알려주세요.')
            return None
        proposed = _merge(fields or {'mode':mode},items)
        confirmed = select(text,items,'옥내 집진 포집·제거·유출과 배기를 구분하세요. 기준에 이미 중지한 양은 제외합니다. '
                           '중지 비율은 연간 작업량 기준, 재배치 비율은 중지 작업량 기준입니다. '
                           '연마 작업의 배출량과 작업자·주민의 농도 단위를 서로 바꾸지 마세요.',config) if config is not None else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력을 AI가 확인하지 못했습니다. 연마 공정과 단위를 확인해 주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if confirmed:
        values = {item['key']:item['value'] for item in confirmed}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                   proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],
                                                   status='accepted',reason='원문의 대상·수치·단위를 대조') for item in confirmed])
    summary = result['summary'] + ('\n\n'+WIND_DAY_NOTE if day_share else '')
    return reply(summary,*missing(proposed,result['document']['work']))
