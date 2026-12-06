"""Draft intent recognition and explicit, unambiguous mass/non-increase roles."""
import json,re
from clicomap.assistant.extraction_grounding import NUM,number_value,positive_species

INTENT='conditional_feasibility_v1'
SITE_DESIGN='현장 검증과 별도로 조건부 설계 가능성 검토'
TEXT={'feasibility_mode','feasibility_evidence','feasibility_scope','feasibility_recheck','released_nonincrease'}
LABELS={'feasibility_mode':'조건 충족 가능안 검토','feasibility_evidence':'실제 집행 가능성 요청',
    'feasibility_scope':'현장 검증과 조건부 설계의 구분','feasibility_recheck':'물질 조건 재확인',
    'released_nonincrease':'이번 계산에서 제외한 비증가 조건'}
CAP_INPUTS = {
    key: re.compile(label+r'\s*(?:은|는|이|가|:|=)?\s*('+NUM+r')\s*(kg|킬로그램|톤|t(?![a-z]))',re.I)
    for key,label in (('baseline_tonnes',r'기준\s*배출량'),('scenario_tonnes',r'시행\s*후\s*(?:예상\s*|가정\s*)?배출량'))
}


def validate(fields):
    if fields.get('feasibility_mode') not in (None,INTENT):raise ValueError('가능안 검토 목적을 확인하세요.')
    if fields.get('feasibility_evidence') not in (None,'site_required'):raise ValueError('현장 가능성 검토 범위를 확인하세요.')
    if fields.get('feasibility_scope') not in (None,'scenario_confirmed'):raise ValueError('조건부 설계의 범위를 확인하세요.')
    if 'feasibility_recheck' in fields and (not isinstance(fields['feasibility_recheck'],str) or not 1<=len(fields['feasibility_recheck'])<=1000):raise ValueError('물질 조건의 재확인 내용을 확인하세요.')
    if 'feasibility_recheck' in fields:
        try:items=json.loads(fields['feasibility_recheck'])
        except (TypeError,ValueError):raise ValueError('물질 조건의 재확인 기록이 다릅니다.') from None
        if not isinstance(items,list) or not items or any(not isinstance(x,dict) or x.get('kind') not in ('ambiguous_mass_role','invalid_mass','nonincrease_scope','nonincrease_release') or not isinstance(x.get('prompt'),str) or not x.get('field') for x in items):raise ValueError('물질 조건의 재확인 기록이 다릅니다.')
    if 'released_nonincrease' in fields:
        from .conversation_parse import SPECIES_KEYS
        if not set(filter(None,fields['released_nonincrease'].split('|')))<=set(SPECIES_KEYS):raise ValueError('제외할 물질의 비증가 조건을 확인하세요.')


def choices(issue):
    if issue['kind']=='ambiguous_mass_role' and not issue.get('confirmed_cap'):
        amount=format(issue['amount'],'g')+issue['unit']
        return [issue['species']+' '+amount+' 감축 목표로 검토',issue['species']+' '+amount+' 배출량 상한으로 검토']
    return [issue['species']+' 비증가를 필수조건으로 적용',issue['species']+' 비증가 조건을 제외해줘'] if issue['kind'].startswith('nonincrease_') else []


def nonincrease(text):
    from .conversation_parse import SPECIES_KEYS,SPECIES_PATTERNS
    from .scope_waivers import affirmative_tail
    fields={};issues=[];released=[]
    for species,key in SPECIES_KEYS.items():
        alias='(?:'+SPECIES_PATTERNS[species]+')'
        for m in re.finditer(alias+r'\s*(?:은|는|이|가|을|를|도)?\s*비\s*증가',text,re.I):
            tail=text[m.end():m.end()+35]
            if re.match(r'\s*(?:조건)?\s*(?:은|는|을|를|이|가)?\s*(?:제외하지\s*말|빼지\s*말)',tail):fields[key+'_minimum_tonnes']=0.
            elif affirmative_tail(text,m.end()):released.append(species)
            elif re.match(r'\s*(?:조건)?\s*(?:은|는|을|를|이|가)?\s*(?:아니|빼|제외|취소|필요\s*없|묻지)',tail):
                issues.append(dict(kind='nonincrease_release',field=key+'_minimum_tonnes',species=species,
                    prompt=species+' 비증가 조건의 제외 여부를 명시적으로 확인해 주세요.'))
            elif re.match(r'\s*(?:조건)?\s*(?:인지|여부|인가|가\s*맞|를\s*고려|을\s*고려|가\s*불확실|미보장)',tail):
                issues.append(dict(kind='nonincrease_scope',field=key+'_minimum_tonnes',species=species,
                    prompt=species+' 비증가를 반드시 지켜야 할 조건으로 적용할지 확인해 주세요.'))
            else:fields[key+'_minimum_tonnes']=0.
    return fields,issues,released


def declared_mass(text):
    """Recognize the role of a stated policy target before choosing a model."""
    from .conversation_parse import SPECIES_KEYS,SPECIES_PATTERNS

    label = r'(?P<label>(?:(?:직접\s*)?배출(?:량)?\s*)?(?:(?:감축|저감)\s*(?:량\s*)?)?목표|배출(?:량)?\s*(?:상한|한도))'
    mass = r'(?P<amount>'+NUM+r')\s*(?P<unit>kg|킬로그램|t(?![a-z])|톤)'
    cases = []
    for species,key in SPECIES_KEYS.items():
        substance = r'(?<![A-Za-z])(?:'+SPECIES_PATTERNS[species]+r')(?![A-Za-z0-9])'
        patterns = (
            label+r'\s*(?:은|는|이|가|:|=)?\s*(?:직접\s*)?(?:배출(?:량)?\s*)?'+substance+r'\s*'+mass,
            substance+r'\s*(?:의|은|는)?\s*'+label+r'\s*(?:은|는|이|가|:|=)?\s*'+mass,
        )
        for pattern in patterns:
            for match in re.finditer(pattern,text,re.I):
                if re.match(r'\s*(?:/|당|(?:은|는|이|가)?\s*(?:아니라|아니고|말고|대신|제외))',text[match.end():]):
                    continue
                cases.append((species,key,match))
    if len(cases)!=1:
        return None
    species,key,match = cases[0]
    field = key+'_minimum_tonnes'
    amount,unit = number_value(match['amount']),match['unit'].lower()
    issue = dict(kind='ambiguous_mass_role',field=field,species=species,amount=amount,unit=unit,declared_target=True)
    label = match['label']
    tail = text[match.end():]
    if amount < 0:
        return dict(issue,kind='invalid_mass',prompt=species+'의 목표량과 단위를 다시 확인해 주세요.')
    if re.search(r'상한|한도',label) or re.match(r'\s*이하',tail):
        return dict(issue,confirmed_cap=True,prompt=cap_prompt(species,amount,unit))
    if re.search(r'감축|저감',label) or re.match(r'\s*(?:을|를)?\s*(?:이상\s*)?(?:감축|저감|줄이|줄여)',tail):
        return dict(field=field,tonnes=amount/1000 if unit in ('kg','킬로그램') else amount)
    return dict(issue,prompt=f'{species} {amount:g}{unit}은 줄여야 할 양인가요, 시행 후 배출량의 상한인가요?')


def cap_prompt(species,amount,unit):
    return (f'{species} {amount:g}{unit}을 시행 후 배출량 상한으로 기록했습니다. '
            '같은 배출원과 기간에서 정책을 시행하지 않았을 때의 기준 배출량을 알려주세요. '
            '기준 배출량이 상한보다 높으면 그 차이가 최소 감축량입니다.')


def update_cap_check(issue,text,scope_changed=False):
    """Compare user-provided masses on the same source and period."""
    item = dict(issue)
    same_scope = not re.search(r'다른\s*(?:지역|배출원|공장|기간|기준연도)|비교\s*불가',text)
    if scope_changed or not same_scope:
        item.pop('baseline_tonnes',None)
        item.pop('scenario_tonnes',None)
    stated = set(positive_species(text))
    if same_scope and (not stated or stated=={item['species']}) and '?' not in text:
        for key,pattern in CAP_INPUTS.items():
            matches = list(pattern.finditer(text))
            if matches:
                item.pop(key,None)
            if len(matches)==1 and not re.match(r'\s*(?:/|당|이\s*아니|아니라|말고|대신|이상|이하|미만|초과|정도|내외|[~–])',text[matches[0].end():]):
                amount = number_value(matches[0][1])
                if amount>=0:
                    item[key]=amount/1000 if matches[0][2].lower() in ('kg','킬로그램') else amount
    baseline = item.get('baseline_tonnes')
    scenario = item.get('scenario_tonnes')
    cap = item['amount']/1000 if item['unit'] in ('kg','킬로그램') else item['amount']
    if baseline is None:
        item['prompt']=cap_prompt(item['species'],item['amount'],item['unit'])
    else:
        required = round((baseline-cap)*1000,9)
        item['prompt']=(f'같은 배출원과 기간이라는 조건에서 {item["species"]} 기준 {baseline*1000:g}kg − '
                        f'상한 {cap*1000:g}kg = {required:g}kg입니다.')
        if required>0:
            item['prompt']+=f' 상한을 맞추려면 최소 {required:g}kg을 줄여야 합니다.'
        else:
            item['prompt']+=f' 기준 배출량은 상한을 충족하고 여유는 {-required:g}kg입니다.'
        if scenario is None:
            item['prompt']+=' 검토하는 정책의 시행 후 예상 배출량을 알려주면 같은 상한과 대조할 수 있습니다.'
        else:
            gap=round((scenario-cap)*1000,9)
            verdict='상한 충족' if gap<=0 else f'상한 {gap:g}kg 초과'
            item['prompt']+=f' 입력하신 시행 후 예상 배출량 {scenario*1000:g}kg은 {verdict}입니다. 세 값은 사용자가 제시한 조건입니다.'
    return item


def classify(text,previous_fields=None,local_fields=None,*,check_mass_only=False):
    from .conversation_parse import SPECIES_KEYS,SPECIES_PATTERNS
    previous=previous_fields or {};local=local_fields or {};compact=re.sub(r'\s+','',text)
    if re.search(r'지난해|작년|과거.{0,15}실제|실제.{0,15}(?:측정|관측|발생)|현장\s*측정|실측\s*(?:자료)?\s*만',text):return None
    if not check_mass_only and re.search(r'최소\s*(?:(?:공공)?지원금|비용|예산)|가장\s*(?:적은|저렴|많은|많이|높은)|최대화|최대\s*(?:감축|절감|편익)|우선\s*(?:물질|순위)',text):return None
    if re.search(r'몇\s*(?:가구|집|대)|최대\s*물량|지원\s*가능\s*(?:가구|대수)',text):return None
    if re.search(r'농도.{0,20}(?:kg|톤)|(?:kg|톤).{0,20}농도',text,re.I):return None
    if not check_mass_only and not re.search(r'가능|있(?:을까요|는지|나요|습니까|습니까|니|어\s*요)|할\s*수\s*있|수\s*있는지|존재하|불가능',text):return None
    species_tokens=list(re.finditer('|'.join('(?:'+s+')' for s in SPECIES_PATTERNS.values()),text,re.I))
    target_context=bool(species_tokens and re.search('('+NUM+r')\s*(?:kg|킬로그램|톤|t\b)',text,re.I))
    inherited=bool(previous.get('feasibility_mode')==INTENT and any(k.endswith('_minimum_tonnes') for k in previous))
    if not (target_context or inherited):return None
    fields=dict(feasibility_mode=INTENT);issues=[]
    if re.search(r'(?:단일|한\s*가지)\s*(?:정책|대안|안).{0,15}(?:있|가능|찾|만)',text) and not re.search(r'복합|조합',text):
        fields['mix_mode']='single'
    if re.search(r'현실적|실제로?\s*(?:실행|가능)|실제\s*(?:가용|재고|적격)',text):
        fields['feasibility_evidence']='site_required'
    nonincrease_fields,nonincrease_issues,released=nonincrease(text)
    fields.update({key:max(local.get(key,0),value) for key,value in nonincrease_fields.items()});issues.extend(nonincrease_issues)
    if released:fields['released_nonincrease']='|'.join(sorted(set(released)))
    masses=[]
    for species,key in SPECIES_KEYS.items():
        alias='(?:'+SPECIES_PATTERNS[species]+')'
        particle=r'(?:(?:은|는|이|가|을|를)(?=\s*\d)|(?:은|는|을|를)(?=\s*[영공일이삼사오육칠팔구십백천])|(?:이|가)(?=\s+[영공일이삼사오육칠팔구십백천]))?'
        pattern=alias+r'\s*'+particle+r'\s*('+NUM+r')\s*(kg|킬로그램|t(?![a-z])|톤)'
        for m in re.finditer(pattern,text,re.I):masses.append((m.start(),m.end(),species,key,number_value(m[1]),m[2].lower()))
    masses.sort()
    shared=len(masses)>1 and bool(re.search(r'(?:동시|각각|모두).{0,10}(?:줄|감축|저감|낮추)',text[masses[-1][1]:]))
    for start,end,species,key,value,unit in masses:
        field=key+'_minimum_tonnes'
        if field in local or field in previous:continue
        after=text[end:end+30]
        clause=re.split(r'[;.!?\n]',after,1)[0]
        explicit=bool(re.match(r'\s*(?:은|는|이|가|을|를)?\s*(?:이상\s*)?(?:감축|저감|줄이|줄일|줄여|낮추)',clause))
        if shared:explicit=True
        prefix=text[max(0,start-12):start]
        if re.search(r'정확히|초과\s*불가|이하|배출량\s*상한',prefix+clause):explicit=False
        if value<0:issues.append(dict(kind='invalid_mass',field=field,species=species,amount=value,unit=unit,
            prompt=species+'의 음수 감축 목표와 단위를 다시 확인해 주세요.'))
        elif explicit:fields[field]=value/1000 if unit in ('kg','킬로그램') else value
        else:issues.append(dict(kind='ambiguous_mass_role',field=field,species=species,amount=value,unit=unit,
            prompt=species+' '+str(value)+unit+'이 감축 목표인지 배출량 상한인지 확인해 주세요.'))
    return dict(fields=fields,issues=issues)


def resolve_mass_role(issue,text):
    from .conversation_parse import SPECIES_PATTERNS
    if issue.get('kind') not in ('ambiguous_mass_role','invalid_mass'):raise ValueError('감축량과 배출상한의 재확인만 처리합니다.')
    compact=re.sub(r'\s+','',text).strip('.!。')
    if '?' in compact or re.search(r'맞나요|인가요|인지|일까요|일지|궁금|아니|말고|필요없|취소|제외|쓰지|빼',compact):return dict(status='recheck')
    named = set(positive_species(text))
    if named and named!={issue['species']}:return dict(status='recheck')
    cap = bool(re.search(r'배출량?(?:의)?(?:상한|이하|한도)|배출상한',compact))
    reduction = bool(re.search(r'감축|저감|줄이|줄일|줄여',compact))
    if cap == reduction:return dict(status='recheck')
    without_species=re.sub('(?:'+SPECIES_PATTERNS[issue['species']]+')','',compact,flags=re.I)
    if cap:
        for pattern in CAP_INPUTS.values():
            without_species=pattern.sub('',without_species)
    numbers=list(re.finditer('('+NUM+r')(kg|킬로그램|톤|t(?![a-z]))',without_species,re.I))
    any_number=bool(re.search(r'\d|백|천|십',without_species))
    if len(numbers)>1 or any_number and not numbers:return dict(status='recheck')
    if numbers:value=number_value(numbers[0][1]);unit=numbers[0][2].lower()
    elif issue['kind']=='invalid_mass':return dict(status='recheck')
    else:value=issue['amount'];unit=issue['unit']
    if value<0:return dict(status='recheck')
    if cap:return dict(status='absolute_emission_cap_unavailable',amount=value,unit=unit)
    return dict(status='confirmed_reduction',field=issue['field'],tonnes=value/1000 if unit in ('kg','킬로그램') else value)
