"""Draft intent recognition and explicit, unambiguous mass/non-increase roles."""
import json,re
from clicomap.assistant.extraction_grounding import NUM,number_value

INTENT='conditional_feasibility_v1'
SITE_DESIGN='현장 검증과 별도로 조건부 설계 가능성 검토'
TEXT={'feasibility_mode','feasibility_evidence','feasibility_scope','feasibility_recheck','released_nonincrease'}
LABELS={'feasibility_mode':'조건 충족 가능안 검토','feasibility_evidence':'실제 집행 가능성 요청',
    'feasibility_scope':'현장 검증과 조건부 설계의 구분','feasibility_recheck':'물질 조건 재확인',
    'released_nonincrease':'이번 계산에서 제외한 비증가 조건'}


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
    if issue['kind']=='ambiguous_mass_role':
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
    if re.search(r'배출량?(?:의)?(?:상한|이하|한도)|배출상한',compact):return dict(status='absolute_emission_cap_unavailable')
    if '?' in compact or re.search(r'맞나요|인가요|인지|일까요|일지|궁금|아니|말고|필요없|취소|제외|쓰지|빼',compact):return dict(status='recheck')
    if not re.search(r'감축|저감|줄이|줄일|줄여',compact):return dict(status='recheck')
    without_species=re.sub('(?:'+SPECIES_PATTERNS[issue['species']]+')','',compact,flags=re.I)
    numbers=list(re.finditer('('+NUM+r')(kg|킬로그램|톤|t(?![a-z]))',without_species,re.I))
    any_number=bool(re.search(r'\d|백|천|십',without_species))
    if len(numbers)>1 or any_number and not numbers:return dict(status='recheck')
    if numbers:value=number_value(numbers[0][1]);unit=numbers[0][2].lower()
    elif issue['kind']=='invalid_mass':return dict(status='recheck')
    else:value=issue['amount'];unit=issue['unit']
    if value<0:return dict(status='recheck')
    return dict(status='confirmed_reduction',field=issue['field'],tonnes=value/1000 if unit in ('kg','킬로그램') else value)
