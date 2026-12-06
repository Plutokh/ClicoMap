"""Resolve which stage, scenario and source a dust-control input belongs to."""

from copy import deepcopy
import re

from clicomap.planning.industrial_capture import INPUTS, KIND, MATCHED, PROPORTIONAL, RATE_KEYS, SAME, missing
from clicomap.reporting.industrial_capture import build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG, NUM, number_value, positive_species
from .input_dependencies import merge_inputs
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


PROCESS = re.compile(r'제철소|제강|시멘트|골재|채석|원료\s*(?:이송|하역|투입)|컨베이어|분진\s*이송')
CONTROL = re.compile(r'후드|국소\s*배기|포집률|미포집')
FILTER = re.compile(r'집진기|집진\s*설비|여과|필터')
RESET = re.compile(r'새\s*질문|처음부터|다른\s*(?:정책|공장|이송구|시설)')
MONITOR = re.compile(r'(?:집진기\s*)?(?:입[··ㆍ/·]?출구|전후).{0,24}(?:농도|유량)|미포집.{0,26}(?:측정|파악|검증)')
JOINT = re.compile(r'둘(?:을|\s*다)?.{0,12}(?:동시|함께)|후드만.{0,32}(?:동시|함께)|두\s*설비.{0,15}(?:동시|함께)')
EXPLAIN = re.compile(r'(?:계산|작동|연산)\s*(?:흐름|과정|식|원리)|(?:어떻게|어떤\s*순서).{0,20}(?:포집|여과)')
CALC = re.compile(r'계산(?:해|할)|비교(?:해|할)|얼마|방향|어느\s*쪽')
MEASURE_SAME = re.compile(r'같은\s*입경.{0,32}(?:같은\s*시간|동시간).{0,32}건조\s*표준')
MEASURE_MISMATCH = re.compile(
    r'(?:입경|시간대?|기준|부피)(?:이|가|은|는)?\s*(?:서로\s*)?(?:다르|달라|같지\s*않|일치하지\s*않)'
    r'|(?:건조\s*표준|같은\s*입경|같은\s*시간).{0,16}(?:아니에요|아닙니다|아니라|일치하지\s*않)'
    r'|(?:입구|출구)(?:에는|는|가|:)?\s*(?:습식|습윤)'
)
MASS_SAME = re.compile(r'(?:기준과\s*대안의\s*)?(?:방지\s*전\s*)?(?:먼지\s*)?발생량(?:은|이|을)?\s*(?:같게|같아|같습|동일)')
MASS_PROPORTIONAL = re.compile(r'(?:원료\s*톤당|톤당|이송량당)\s*(?:먼지\s*)?발생량(?:을|은|이)?.{0,34}(?:같|동일).{0,20}(?:비례|계산|적용)')
MASS_MISMATCH = re.compile(r'발생량.{0,16}(?:같지\s*않|동일하지\s*않|동일.{0,8}아니|같다고.{0,8}않|비례하지\s*않)')
GROWTH_WORD = r'(?:이송|처리)\s*(?:물량|량)(?:이|은|는|가)?'
GROWTH = re.compile(rf'{GROWTH_WORD}\s*({NUM})\s*(?:%|퍼센트)(?:로)?\s*(늘|증가|줄|감소|감축)',re.I)
CAPTURE_CHANGE = re.compile(rf'(?:후드\s*)?포집률(?:을|이|은)?\s*({NUM})\s*%\s*(?:에서|→)\s*({NUM})\s*%',re.I)
SEP = r'\s*(?:이|가|은|는|을|를|:|=)?\s*'
PCT = r'(?:%|퍼센트)'
MASS = r'(?P<mass>kg|g|t|톤)\s*/\s*(?:년|연|yr)'
STD = r'(?:S|N)m(?:³|3|\^3)'
UNITS = {'kg/년':MASS,'%':PCT,'mg/Sm³':rf'mg\s*/\s*{STD}','Sm³/h':rf'{STD}\s*/\s*(?:h|시간)'}
PREFIXES = {
    'base_g':r'(?:기준|기존)\s*(?:방지\s*전\s*)?(?:(?:PM10|PM2\.5|총먼지|먼지)\s*)?발생량',
    'alt_g':r'(?:대안|개선\s*후|변경\s*후)\s*(?:방지\s*전\s*)?(?:(?:PM10|PM2\.5|총먼지|먼지)\s*)?발생량',
    'growth':r'(?:이송|처리)\s*(?:물량|량)\s*변화율',
    'base_capture':r'(?:기준|기존)\s*(?:후드\s*)?포집률',
    'alt_capture':r'(?:대안|개선|변경\s*후)\s*(?:후드\s*)?포집률',
    'base_filter':r'(?:기준|기존)\s*(?:집진기|필터)\s*(?:의\s*)?제거율',
    'alt_filter':r'(?:대안|개선|교체\s*후|새)\s*(?:집진기|필터)\s*(?:의\s*)?제거율',
    'inlet_conc':r'(?:집진기\s*)?(?:입구|유입)\s*농도',
    'outlet_conc':r'(?:집진기\s*)?(?:출구|배출구)\s*농도',
    'inlet_flow':r'(?:집진기\s*)?(?:입구|유입)\s*(?:가스\s*)?유량',
    'outlet_flow':r'(?:집진기\s*)?(?:출구|배출구)\s*(?:가스\s*)?유량',
}
BASIS_WORD = r'(?:설계\s*(?:값|수치|가정|자료)|실제\s*측정\s*값|실측\s*(?:값|수치|자료))'
SOURCE_FIX = re.compile(rf'({NUM})\s*%{SEP}(?:(?:현장\s*)?{BASIS_WORD}(?:이|가)?\s*(?:아니라|아닌)\s*)?(?:현장\s*)?({BASIS_WORD})',re.I)
SOURCE_SELECTIONS = {INPUTS[key][0]:key for key in RATE_KEYS}
TO_COMPARISON = re.compile(r'배출\s*(?:비교|질량\s*비교)|(?:후드만|동시\s*개선).{0,20}(?:다시|비교)')


def _inputs(text,previous,pending,place,place_quote):
    found = {}

    def add(key,value,quote,label=None):
        if key in found and found[key]['value']!=value:
            raise ValueError((label or INPUTS[key][0])+'의 값을 한 가지로 알려주세요.')
        found[key] = dict(key=key,value=value,quote=quote,label=label or INPUTS[key][0])

    if place:
        add('place',place,place_quote,'대상 지역')
    species = [name for name in positive_species(text) if name in ('PM10','PM2.5','TSP')]
    if len(set(species))>1:
        raise ValueError('포집률과 제거율을 같은 입경에 적용합니다. 총먼지, PM10, PM2.5 중 먼저 볼 입경 하나를 알려주세요.')
    if species:
        commodity = species[0]
        token = {'PM10':r'PM[- ]?10','PM2.5':r'PM[- ]?2\.5|초미세먼지','TSP':r'TSP|총부유먼지|총먼지'}[commodity]
        quote = re.search(token,text,re.I)[0]
        add('species','총먼지' if commodity=='TSP' else commodity,quote,'비교할 먼지 입경')
    for key,pattern in PREFIXES.items():
        unit = UNITS[INPUTS[key][1]]
        quantity = rf'(?P<val>{NUM})\s*{unit}'
        rows = list(re.finditer(rf'{pattern}{SEP}{quantity}(?![A-Za-z\d]|\s*/)',text,re.I))
        if not rows and pending==[key] and (row:=re.fullmatch(rf'{quantity}(?:입니다|이에요|예요|요)?[.!]?',text,re.I)):
            rows = [row]
        for match in rows:
            if re.match(NEG,text[match.end():]):
                continue
            if re.match(r'\s*(?:[~∼–]|부터|이하|이상|미만|초과)',text[match.end():]):
                raise ValueError(INPUTS[key][0]+'의 적용값을 하나만 알려주세요.')
            scale = {'kg':1,'g':0.001,'t':1000,'톤':1000}[match.groupdict().get('mass','kg').lower()]
            add(key,number_value(match['val'])*scale,match[0])
    if (change:=CAPTURE_CHANGE.search(text)) and not re.match(NEG,text[change.end():]):
        add('base_capture',number_value(change[1]),change[0])
        add('alt_capture',number_value(change[2]),change[0])
    if (change:=GROWTH.search(text)) and not re.match(NEG,text[change.end():]):
        quantity = number_value(change[1])
        if quantity<0:
            raise ValueError('이송량은 음수 부호와 감소·증가 표현 중 한 가지로 방향을 알려주세요.')
        add('growth',quantity*(-1 if change[2] in ('줄','감소','감축') else 1),change[0])
    if conflict:=MASS_MISMATCH.search(text):
        add('mass_basis',None,conflict[0],'같거나 비례한다는 발생량 가정 철회')
    elif text==PROPORTIONAL:
        add('mass_basis','proportional',text,'기준·대안 발생량의 관계')
    elif (mass:=MASS_PROPORTIONAL.search(text)) and not re.match(NEG,text[mass.end():]):
        add('mass_basis','proportional',mass[0],'기준·대안 발생량의 관계')
    elif (mass:=MASS_SAME.search(text)) and not re.match(NEG,text[mass.end():]):
        add('mass_basis','same',mass[0],'기준·대안 발생량의 관계')
    if (previous.get('mode')=='measurement' or MONITOR.search(text)) and (conflict:=MEASURE_MISMATCH.search(text)):
        add('matched',False,conflict[0],'입·출구 계측 범위 불일치')
    elif text==MATCHED:
        add('matched',True,text,'동일 입경·동시간·건조 표준 조건')
    elif (match:=MEASURE_SAME.search(text)) and not re.match(NEG,text[match.end():]):
        add('matched',True,match[0],'동일 입경·동시간·건조 표준 조건')
    if record:=previous.get('basis_pending'):
        if (field:=SOURCE_SELECTIONS.get(text.rstrip('.!?'))) in record['keys']:
            add(field,record['value'],text,INPUTS[field][0]+'의 저장된 값 연결')
            add('basis_'+field,record['basis'],text,'입력 근거 재확인')
            add('basis_pending',None,text,'근거 항목 확인 완료')
    if fix:=SOURCE_FIX.search(text):
        value = number_value(fix[1])
        if not 0<=value<=100:
            raise ValueError('포집률 또는 제거율은 0~100%로 알려주세요.')
        evidence = '설계값' if fix[2].startswith('설계') else '사용자 진술 실측값'
        explicit = [key for key in RATE_KEYS if key in found and found[key]['value']==value]
        candidates = explicit or [key for key in RATE_KEYS if previous.get(key)==value]
        if len(candidates)==1:
            add('basis_'+candidates[0],evidence,fix[0],'입력 근거')
            if previous.get('basis_pending'):
                add('basis_pending',None,fix[0],'근거 항목 확인 완료')
        else:
            add('basis_pending',dict(value=value,basis=evidence,keys=candidates or list(RATE_KEYS)),fix[0],'어느 항목인지 재확인할 수치와 근거')
    return found


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old = previous or {}
    active = old.get('route')==KIND and not RESET.search(text)
    process,control,filt = PROCESS.search(text),CONTROL.search(text),FILTER.search(text)
    start = bool(process and (control and filt or filt and MONITOR.search(text)))
    if not (start or active):
        return None
    if active and not start and re.search(r'보일러|버스|육상전력|실내\s*정화|조리매연|증기\s*회수',text):
        return None
    prior = deepcopy(old['fields']) if active else {}
    pending = list((old.get('pending_recheck') or {}).get('keys',())) if active else []
    code,issue = resolve(text,regions) if regions else (None,None)
    city = city_label(text,regions) if not code else None
    name = next((r['name'] for r in regions if r['code']==code),None) if code else city[0] if city else None
    place = (dict(code=code,name=name) if code else dict(name=name,whole=True)) if name else None
    alias = name.split()[-1] if name else ''
    location_only = code and is_region_reply(text,code,regions) or city and text.rstrip('.!?') in (city[1],city[1]+'입니다')
    follow = (start or location_only or issue or control or filt or GROWTH.search(text) or EXPLAIN.search(text)
              or SOURCE_FIX.search(text) or text in (MATCHED,PROPORTIONAL,SAME) or MASS_SAME.search(text)
              or MASS_PROPORTIONAL.search(text) or MASS_MISMATCH.search(text) or MEASURE_SAME.search(text)
              or prior.get('mode')=='measurement' and MEASURE_MISMATCH.search(text)
              or any(re.search(pat,text,re.I) for pat in PREFIXES.values())
              or re.fullmatch(r'\s*(?:총먼지|PM10|PM2\.5)(?:로|입니다)?[.!]?',text,re.I)
              or len(pending)==1 and re.match(NUM,text) or prior.get('explain_only') and CALC.search(text))
    if not follow:
        return None
    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=prior,revision=saved['revision']+1,history=saved['history'],question=question,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(summary,keys,prompt,choices):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='같은 입경·공정·기간의 포집과 집진을 구분합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=keys,prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt,keys=None):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        choices = (old.get('clarification') or {}).get('choices',()) if keys is None and active else ()
        return reply('기존 입력을 유지했습니다.' if active else '',pending if keys is None else keys,prompt,choices)

    if issue and not city:
        return hold(str(issue),['place'])
    try:
        quote = next((value for value in (name,alias,alias.removesuffix('시').removesuffix('군').removesuffix('구')) if value and value in text),text)
        found = _inputs(text,prior,pending,place,quote)
        monitor = MONITOR.search(text) or next((re.search(PREFIXES[key],text,re.I) for key in found if key.endswith(('_flow','_conc'))),None)
        joint = JOINT.search(text)
        explanation = EXPLAIN.search(text)
        prior_mode = prior.get('mode')
        mode = ('measurement' if monitor else 'comparison' if joint or TO_COMPARISON.search(text) else prior_mode or 'comparison')
        if mode!=prior_mode:
            signal = monitor or joint or process or control or TO_COMPARISON.search(text)
            if signal:
                found['mode'] = dict(key='mode',value=mode,quote=signal[0],label='포집 이후 확인할 범위')
        if joint:
            found['joint'] = dict(key='joint',value=True,quote=joint[0],label='후드만 교체와 동시 개선을 함께 비교')
        if explanation and not CALC.search(text) and not set(found)&INPUTS.keys():
            found['explain_only'] = dict(key='explain_only',value=True,quote=explanation[0],label='계산식 검토')
        if not found and not start:
            calculation = CALC.search(text)
            if prior.get('explain_only') and calculation:
                found['explain_only'] = dict(key='explain_only',value=False,quote=calculation[0],label='계산 입력 시작')
            else:
                return hold('바꿀 조건의 항목과 값, 단위를 알려주세요.')
        changes = {key:row['value'] for key,row in found.items()}
        same_place = not place or prior.get('place') in (None,place)
        proposed = {**prior} if same_place else {}
        if set(changes)&INPUTS.keys():
            proposed.pop('explain_only',None)
        if changes.get('species') and prior.get('species') not in (None,changes['species']):
            for key in [*INPUTS,'matched','basis_pending',*('basis_'+key for key in RATE_KEYS)]:
                if key!='growth':
                    proposed.pop(key,None)
        if 'alt_g' in changes:
            proposed.pop('mass_basis',None)
        if changes.get('mass_basis'):
            if 'alt_g' in changes:
                return hold('대안 발생량 직접 입력과 발생량 관계 중 적용할 방식을 하나 골라 주세요.')
            proposed.pop('alt_g',None)
        if any(key in changes and prior.get(key) not in (None,changes[key]) for key in INPUTS if key.endswith(('_flow','_conc'))):
            proposed.pop('matched',None)
        proposed = merge_inputs(proposed,{**changes,'mode':mode},{key:('basis_'+key,) for key in RATE_KEYS})
        for key in ('basis_pending','mass_basis'):
            if proposed.get(key) is None:
                proposed.pop(key,None)
        grounded = (select(text,list(found.values()),'같은 산업 공정의 입경·후드 포집·집진기 제거·측정 유량의 입력 역할을 원문에서 확인하세요.',config)
                    if config and found and text not in (MATCHED,PROPORTIONAL,SAME) else [])
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 입력을 확인하지 못했습니다. 적용할 항목과 단위를 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if grounded:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=changes,applied_fields=changes,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문 항목·단위 확인')
                       for row in grounded])
    return reply(result['summary'],*missing(proposed))
