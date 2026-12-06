"""Explicit fiscal roles and persistent unresolved conditions; no legal approval."""
import re,math
from clicomap.assistant.extraction_grounding import MONEY_NUM, POLICY_FUND_PREFIXES, number_value


_RESERVATION = re.compile(
    rf'(?<![\d.])(?:최소\s*|적어도\s*)?(?P<number>{MONEY_NUM})\s*(?P<unit>원|억)'
    r'\s*(?:이상\s*)?(?:을|를)?\s*(?:따로\s*|먼저\s*)?'
    r'(?:예약|유보|남겨\s*(?:둬|두)|떼어\s*(?:둬|두)|잡아\s*(?:둬|두))'
    r'(?!\s*(?:안|않|말|(?:하|두)\s*지\s*(?:않|말)))'
)
_RELEASE_RESERVATION = re.compile(
    r'(?:최소\s*)?(?:예약|유보)\s*(?:액|조건)?\s*(?:은|는|을|를)?\s*'
    r'(?:해제|취소)\s*(?:해|해주세요|해줘|합니다|할게요|하고\s*비교|하고\s*계산)?[.!]?$'
)
_RESERVATION_NAMES={'vehicle':'차량','boiler':'보일러','unassigned':'대상 확인이 필요한 사업'}
_RESERVATION_KEYS={name+'_reserve_krw' for name in _RESERVATION_NAMES}
_ACTUAL_SPEND = re.compile(r'(?:최소|적어도).{0,18}(?:실제로\s*)?(?:집행해야|지출해야|써야)|실제로\s*(?:집행|지출|사용)(?:할|해야)')
_HOLDBACK = re.compile(r'(?:실제\s*(?:집행|지출)(?:은|까지)?\s*(?:필요\s*없|안\s*해도)|다른\s*사업에.{0,25}쓰지\s*않|따로\s*남겨\s*둘\s*금액)')


def reservations(text):
    """Find money held for a purpose. It cannot stand in for total funding or actual spend."""
    if not (re.search(r'예약|유보|남겨|떼어|잡아',text)
            and re.search(r'예산|지원|보조|재원|사업|정책|집행|배정|보일러|차량|버스|화물차',text)):
        return []
    found=[]
    for match in _RESERVATION.finditer(text):
        lead=re.split(r'[.!?;\n]|(?:,|，)\s+',text[max(0,match.start()-60):match.start()])[-1]
        target=re.search(r'(?:저소득(?:층)?(?:\s*가구)?\s*지원|보일러(?:\s*지원)?|차량(?:\s*지원)?|버스(?:\s*지원)?|화물차(?:\s*지원)?)'
                         r'\s*(?:사업\s*)?(?:에|용으로|몫(?:으로|은|을)?)\s*(?:(?:예산|재원)\s*)?(?:최소|적어도)?\s*$',lead)
        name='unassigned'
        if target:
            noun=target[0]
            if '보일러' in noun or '저소득' in noun and '보일러' in text:
                name='boiler'
            elif re.search(r'차량|버스|화물차',noun):
                name='vehicle'
        scale=100_000_000 if match['unit']=='억' else 1
        amount=number_value(match['number'])*scale
        value=int(amount) if math.isfinite(amount) and amount.is_integer() else amount
        found.append(dict(name=name,amount_krw=value,quote=match[0],span=list(match.span())))
    return found


def transfer_intent(text):
    """An explicit fiscal waiver, not a substring containing 'possible'."""
    # Quoted advice or a quoted question is not an instruction to move funds.
    plain=re.sub(r'"[^"\n]*"|“[^”\n]*”|‘[^’\n]*’', '', text)
    positive=[];negative=[];uncertain=[]
    clauses=re.split(r'(?<!\d)[.!?;](?!\d)|\n',plain)
    boundaries=re.findall(r'(?<!\d)[.!?;](?!\d)|\n',plain)+['']
    anchor=r'(?:서로\s*)?전용(?:할\s*수\s*있|\s*가능)|재원별\s*제한\s*없이'
    denial=r'전용(?:할\s*수\s*없|\s*불가|하면\s*안|하지\s*마)|각각\s*지켜|(?:재원별|목적별)\s*한도.{0,12}(?:지켜|유지)|한도는\s*(?:그대로\s*)?유지'
    for clause,boundary in zip(clauses,boundaries):
        if re.search(denial,clause):negative.append(clause)
        if positive and re.search(r'(?:지금|이번)(?:은|에는)\s*하지\s*마|(?:이\s*말|허용|승인|권한).{0,14}(?:취소|철회|받지\s*않|미확보|없)',clause):negative.append(clause)
        match=re.search(anchor,clause)
        if not match:continue
        tail=clause[match.start():]
        tail=re.sub(r'(?:한도(?:로|를)|제한(?:으로|을))\s*(?:고정|적용)하지\s*마(?:세요)?','',tail)
        tail=re.sub(r'재원별\s*제한\s*없이','',tail)
        if boundary=='?' or re.search(r'할까|될까|한가|인가|인지|가능한지|있(?:는지|나요|을까|어도|다면|더라도)|가능(?:해도|하더라도|하면|하다고|하다는)|확인해|뜻.{0,12}아니|않|하지\s*마|불가|없|안\s*(?:돼|되)|거짓|틀렸|철회|취소',tail):
            uncertain.append(clause);continue
        affirmative=r'(?:전용할\s*수\s*있(?:어|어요|습니다|으니|으므로)|전용\s*가능(?:해|합니다|해요|하니)|재원별\s*제한\s*없이.{0,90}(?:배분할\s*수\s*있(?:어|어요|습니다)|(?:배분|계산|비교|검토)(?:해줘|해주세요|하자)))'
        if re.search(affirmative,clause):positive.append(clause)
        else:uncertain.append(clause)
    if positive and (negative or uncertain):return 'recheck'
    if positive:return 'allowed'
    if negative:return 'forbidden'
    if uncertain:return 'recheck'
    return None


def monies(text,label):
    found=[]
    for m in re.finditer(label+r'\s*(?:(?:은|는|이|가|을|를|만|도|:|=|최대|상한|한도|총)\s*)*('+MONEY_NUM+r')\s*(원|억)',text):
        value=number_value(m[1])*(100_000_000 if m[2]=='억' else 1)
        # Preserve invalid signs/fractions for the ordinary validation and
        # clarification layer; text intake must not throw or clamp a value.
        found.append(dict(amount_krw=int(value) if math.isfinite(value) and value.is_integer() else value,quote=m[0],span=list(m.span())))
    return found


def money(text,label):
    values=monies(text,label)
    return values[0] if values else None


def _roles(text):
    fields={};issues=[];quotes=[];per_policy={};by_source={};advisory={}
    def role(label,name):
        values=monies(text,label);quotes.extend(values)
        correction=any(re.match(r'\s*(?:은|는|이|가)?\s*(?:아니|아닌)',text[v['span'][1]:v['span'][1]+25]) for v in values)
        if len({v['amount_krw'] for v in values})>1 or correction:
            fields.setdefault('amount_recheck',[]).append(name)
            issues.append(name+' 재원 한도가 여러 값 또는 정정 표현입니다. 현재 금액을 확인하세요.')
            return None
        return values[0] if values else None
    intent=transfer_intent(text);unrestricted=intent=='allowed';binding=intent=='forbidden'
    if intent=='recheck':issues.append('재원 전용 허용 여부가 질문·부정·상충 표현으로 남아 있습니다. 확인 전에는 목적별 한도를 풀지 않습니다.')
    for name,prefix in POLICY_FUND_PREFIXES.items():
        v=role(prefix+r'(?:(?:(?:전용|총|전체)\s*)?(?:예산|지원금)|전용)',name)
        if v:
            (advisory if unrestricted and not binding else per_policy)[name]=v['amount_krw'];quotes.append(v)
    if unrestricted:
        for name,label in [('vehicle',r'(?:차량|버스|화물차)'),('boiler','보일러')]:
            v=money(text,label)
            if v:advisory.setdefault(name,v['amount_krw']);quotes.append(v)
    for name,label in [('national','국비'),('city','시비'),('district','구비'),('province','도비'),('county','군비'),('local','지방비')]:
        v=role(label+r'\s*(?:예산|한도)?',name)
        if v:by_source[name]=v['amount_krw'];quotes.append(v)
    reserved=reservations(text)
    quotes.extend(reserved)
    for name in _RESERVATION_NAMES:
        amounts={row['amount_krw'] for row in reserved if row['name']==name}
        if len(amounts)==1:
            fields[name+'_reserve_krw']=next(iter(amounts))
        elif amounts:
            fields['reserve_amount_recheck']=True
    totals=[v for v in monies(text,r'(?:공공\s*지원(?:금)?\s*)?(?:총\s*예산|전체\s*예산|예산)')
            if not any(a['span'][0]<=v['span'][0]<a['span'][1] for a in quotes)
            and not any(v['span'][0]<a['span'][1] and a['span'][0]<v['span'][1] for a in reserved)]
    total=totals[0] if len({v['amount_krw'] for v in totals})==1 else None
    total_correction=any(re.match(r'\s*(?:은|는|이|가)?\s*(?:아니|아닌)',text[v['span'][1]:v['span'][1]+25]) for v in totals)
    if len({v['amount_krw'] for v in totals})>1 or total_correction:
        total=None
        fields['aggregate_recheck']=True
        issues.append('전체 예산이 여러 값입니다. 현재 적용할 공공지원 합계 한도를 다시 알려주세요.')
    if total:fields['public_total_krw']=total['amount_krw'];quotes.append(total)
    purpose=None
    if re.search(r'차량\s*지원에만|전액\s*차량\s*예산',text):purpose='vehicle'
    if re.search(r'보일러\s*사업.{0,14}목적\s*보조금|보일러.{0,12}지원에만',text):purpose='boiler'
    if purpose and not unrestricted:
        if total:per_policy.setdefault(purpose,total['amount_krw'])
        per_policy['boiler' if purpose=='vehicle' else 'vehicle']=0
    if per_policy:fields['policy_fund_caps_krw']=per_policy
    if advisory:fields['advisory_policy_amounts_krw']=advisory
    if by_source:
        fields['source_fund_caps_krw']=by_source
        issues.append('국비·시비·구비 등의 실제 단가별 분담표가 필요합니다. 지원금 합계를 각 재원에 임의로 배분하지 않습니다.')
    if re.search(r'국비\s*\d+(?:\.\d+)?\s*%|시비\s*\d+(?:\.\d+)?\s*%|구비\s*\d+(?:\.\d+)?\s*%',text):
        issues.append('입력한 분담 비율이 공공지원금 또는 전체 사업비 중 어느 금액의 비율인지와 유지관리 예약액 포함 여부를 확인하세요.')
    if re.search(r'연말까지\s*집행|이월할\s*수\s*없|이월\s*불가',text):issues.append('회계연도별 실제 지출 일정과 이월 한도가 필요합니다. 설치 준비기간을 지급 시점으로 자동 간주하지 않습니다.')
    if re.search(r'매칭\s*지방비.{0,14}(?:못|없|미확보|(?<![\d,])0\s*원)',text):issues.append('매칭 지방비가 미확보된 사업은 전체 지원금 예산만으로 실행 가능하다고 판정할 수 없습니다.')
    if re.search(r'공고|장치\s*사업',text) and re.search(r'PMNOx|PM.?NOx|배출가스\s*저감장치',text,re.I) and re.search(r'재원.{0,5}따로|나머지\s*사업',text):
        issues.append('복수 사업의 통합 공고 예산과 세부 사업 배정·잔여액을 구분해야 합니다. 통합 예산을 다른 기술이나 LNG 보일러에 전용하지 않습니다.')
    if intent:fields['fund_transfer']=intent
    return fields,list(dict.fromkeys(issues)),quotes

from copy import deepcopy

POLICY=('vehicle','boiler')
SOURCES=('national','city','district','province','county','local')
NUMBERS={name+'_fund_krw' for name in (*POLICY,*SOURCES)}|{'advisory_'+name+'_fund_krw' for name in POLICY}|_RESERVATION_KEYS
TEXT={'funding_mode','fund_transfer','funding_pending','funding_release','funding_reservation_kind'}
PENDING={
 'source_shares':'국비·지방비 등 재원별 실제 부담단가와 유지관리 예약액의 분담을 확인해야 합니다.',
 'share_base':'분담 비율의 기준이 전체 사업비인지 공공지원금인지와 유지관리비 포함 범위를 확인해야 합니다.',
 'cashflow':'회계연도별 지급 일정·이월 여부와 잔여 재원 한도가 필요합니다.',
 'matching':'미확보한 매칭 재원을 포함해 실행 가능하다고 판정하지 않습니다.',
 'program_scope':'통합 공고 금액과 요청 사업의 배정·잔여액을 구분해야 합니다. 다른 기술·사업에 전용하지 않습니다.',
 'operating_budget':'연도별 실제 추가 운영비가 필요합니다. 유지관리 지원예약액을 전체 운영비로 대체하지 않습니다.',
 'transfer':'재원 전용 허용 여부를 확인하기 전에는 목적별 한도를 해제하지 않습니다.',
 'aggregate':'현재 적용할 전체 공공지원 예산 한도를 다시 알려주세요. 여러 금액 중 하나를 임의로 고르지 않습니다.',
 'annual_funds':'연도별 예산을 평가기간 전체 재원으로 합치기 전에 회계연도별 설치·지급 일정과 이월 조건을 확인해야 합니다.',
 'restored_caps':'전용 허용을 철회했습니다. 차량·보일러별 실제 한도를 다시 알려주세요. 참고 배분액을 실제 한도로 임의 복구하지 않습니다.',
 'reserve_amount':'사업에 따로 남길 금액이 여러 개입니다. 이번에 적용할 금액과 사업을 알려주세요.',
}
PENDING.update({name+'_amount':label+' 한도가 여러 값 또는 정정 표현입니다. 실제 적용할 금액을 다시 알려주세요.' for name,label in [('vehicle','차량'),('boiler','보일러'),('national','국비'),('city','시비'),('district','구비'),('province','도비'),('county','군비'),('local','지방비')]})

def extract(text):
 raw,issues,quotes=_roles(text);patch={};pending=[]
 for key in _RESERVATION_KEYS & raw.keys():patch[key]=raw[key]
 if raw.get('reserve_amount_recheck'):pending.append('reserve_amount')
 if _RELEASE_RESERVATION.search(text):patch['funding_release']='reservation'
 for name,val in raw.get('policy_fund_caps_krw',{}).items():patch[name+'_fund_krw']=val
 for name,val in raw.get('source_fund_caps_krw',{}).items():patch[name+'_fund_krw']=val
 for name,val in raw.get('advisory_policy_amounts_krw',{}).items():patch['advisory_'+name+'_fund_krw']=val
 if 'fund_transfer' in raw:patch['fund_transfer']=raw['fund_transfer']
 if 'source_fund_caps_krw' in raw:pending.append('source_shares')
 if re.search(r'(?:국비|시비|구비|도비|군비|지방비)\s*\d+(?:\.\d+)?\s*%',text):pending.append('share_base')
 if re.search(r'연말까지\s*집행|이월할\s*수\s*없|이월\s*불가',text):pending.append('cashflow')
 if re.search(r'매칭\s*지방비.{0,14}(?:못|없|미확보|(?<![\d,])0\s*원)',text):pending.append('matching')
 if re.search(r'공고|장치\s*사업',text) and re.search(r'PMNOx|PM.?NOx|배출가스\s*저감장치',text,re.I):pending.append('program_scope')
 if re.search(r'운영\s*예산|운영비.{0,14}(?:한도|까지만|이하)',text):pending.append('operating_budget')
 if raw.get('fund_transfer')=='recheck':pending.append('transfer')
 specific=bool(raw.get('policy_fund_caps_krw') or raw.get('source_fund_caps_krw') or raw.get('advisory_policy_amounts_krw') or raw.get('amount_recheck') or raw.get('fund_transfer'))
 if raw.get('aggregate_recheck') and specific:pending.append('aggregate')
 pending.extend(name+'_amount' for name in raw.get('amount_recheck',[]))
 annual=r'(?:예산|재원|지원금)\s*(?:은|는|이|가)?\s*(?:매년|연간)\s*'+MONEY_NUM+r'\s*(?:원|억)|(?:매년|연간)\s*(?:(?:차량|버스|보일러|운영|설치|공공|지원)\s*){0,3}(?:예산|재원|지원금)\s*(?:은|는|이|가)?\s*'+MONEY_NUM+r'\s*(?:원|억)'
 specific_year=r'20\d{2}\s*년(?:에|도에는|도에)?\s*(?:만|까지만|한해만).{0,25}(?:쓰|쓸|사용|집행|지출)'
 if re.search(annual,text) or re.search(specific_year,text):pending.append('annual_funds')
 if pending:patch['funding_pending']='|'.join(sorted(set(pending)))
 if patch:
  patch['funding_mode']='earmarked_calendar_v1'
  if 'public_total_krw' in raw:patch['budget_million']=raw['public_total_krw']/1_000_000
 return patch,dict(aggregate_present='public_total_krw' in raw,money_roles=bool(quotes),quotes=quotes,
                   reservation_present=bool(raw.keys()&_RESERVATION_KEYS or raw.get('reserve_amount_recheck')))

def adjust_context(old,patch,text=None):
 old=deepcopy(old);patch=deepcopy(patch)
 if not (old.get('funding_mode') or patch.get('funding_mode')):return old,patch
 pending=set(filter(None,old.get('funding_pending','').split('|')))|set(filter(None,patch.get('funding_pending','').split('|')))
 if patch.pop('funding_release',None)=='reservation':
  for key in _RESERVATION_KEYS:old.pop(key,None)
  old.pop('funding_reservation_kind',None)
  pending.discard('reserve_amount')
 if (old.keys()|patch.keys())&_RESERVATION_KEYS and text:
  minimum,holdback=bool(_ACTUAL_SPEND.search(text)),bool(_HOLDBACK.search(text))
  if minimum!=holdback:
   patch['funding_reservation_kind']='minimum_spend' if minimum else 'holdback'
 if patch.keys()&_RESERVATION_KEYS and 'reserve_amount' not in patch.get('funding_pending','').split('|'):
  pending.discard('reserve_amount')
 for name in (*POLICY,*SOURCES):
  if name+'_fund_krw' in patch and name+'_amount' not in patch.get('funding_pending','').split('|'):pending.discard(name+'_amount')
 if 'budget_million' in patch and 'aggregate' not in patch.get('funding_pending','').split('|'):pending.discard('aggregate')
 if patch.get('fund_transfer') in ('allowed','forbidden'):pending.discard('transfer')
 if patch.get('fund_transfer')=='forbidden' and old.get('fund_transfer')=='allowed' and not all(name+'_fund_krw' in patch for name in POLICY):pending.add('restored_caps')
 if all(name+'_fund_krw' in patch for name in POLICY):pending.discard('restored_caps')
 if patch.get('fund_transfer')=='allowed':
  for name in POLICY:
   key=name+'_fund_krw'
   if key in old:patch.setdefault('advisory_'+key,old.pop(key))
 if pending or 'funding_pending' in old:patch['funding_pending']='|'.join(sorted(pending))
 return old,patch


LABELS={name+'_fund_krw':label+' 예산 한도' for name,label in [('vehicle','차량'),('boiler','보일러'),('national','국비'),('city','시비'),('district','구비'),('province','도비'),('county','군비'),('local','지방비')]}
LABELS.update({'advisory_'+name+'_fund_krw':label+' 참고 배분액 · 한도 적용 아님' for name,label in [('vehicle','차량'),('boiler','보일러')]})
LABELS.update(fund_transfer='목적별 재원 전용 의사',funding_pending='미확인 재원 조건',funding_mode='재원 제약 계산 버전')
LABELS['funding_reservation_kind']='목적별 예약액의 적용 방식'
LABELS.update({name+'_reserve_krw':label+' 최소 예약액' for name,label in _RESERVATION_NAMES.items()})

def policy_caps(f):return {name:int(f[name+'_fund_krw']) for name in POLICY if name+'_fund_krw' in f}

def validate_fields(f):
 for key in NUMBERS&f.keys():
  value=f[key]
  if type(value) not in (int,float) or not math.isfinite(value) or not float(value).is_integer():
   raise ValueError('재원 한도는 정수 원 단위입니다.')
  if not 0<=value<=1_000_000_000_000:raise ValueError('재원 한도는0~1조원입니다.')
 if f.get('funding_mode') not in (None,'earmarked_calendar_v1'):raise ValueError('재원 제약 계산 버전을 확인하세요.')
 if f.get('fund_transfer') not in (None,'allowed','forbidden','recheck'):raise ValueError('재원 전용 의사를 확인하세요.')
 if f.get('funding_reservation_kind') not in (None,'holdback','minimum_spend'):raise ValueError('재원 예약의 적용 방식을 확인하세요.')
 if 'funding_pending' in f and (not isinstance(f['funding_pending'],str) or set(filter(None,f['funding_pending'].split('|')))-PENDING.keys()):raise ValueError('미확인 재원 조건을 확인하세요.')

def clarification(f):
 pending=list(filter(None,f.get('funding_pending','').split('|')))
 if 'reserve_amount' in pending:
  return dict(prompt=PENDING['reserve_amount'],choices=[],reason='금액이 확정되기 전에 가용 예산을 계산하지 않습니다.')
 if held:=[(label,f[name+'_reserve_krw']) for name,label in _RESERVATION_NAMES.items() if name+'_reserve_krw' in f]:
  details=', '.join(f'{label} {amount:,.0f}원' for label,amount in held)
  total=None if 'aggregate' in pending else f.get('budget_million')
  guidance=f'사업에 따로 남길 예산을 확인했습니다. {details}. '
  if total is None:
   guidance+='예약액을 포함한 전체 예산은 얼마인가요?'
  else:
   remaining=total*1_000_000-sum(amount for _,amount in held)
   if remaining<0:
    guidance+='예약 합계가 전체 예산을 넘습니다. 전체 예산이나 예약액을 확인해 주세요.'
   else:
    guidance+=f'예약액을 먼저 남겨두면 다른 사업에 쓸 수 있는 금액은 최대 {remaining:,.0f}원입니다. '
    mode=f.get('funding_reservation_kind')
    if mode=='minimum_spend':
     guidance+='실제 최소 지출로 기록했습니다. 각 사업의 지출 단가와 지원 가능 물량을 확인해야 실행 조합을 비교할 수 있습니다.'
    elif mode=='holdback':
     guidance+='다른 사업에 전용할 수 없는 유보액으로 기록했습니다. 실제 사업 물량은 해당 사업의 단가와 실행 상한에 따라 달라집니다.'
    else:
     guidance+='예약액을 실제로 지출해야 하는 최소액인지, 다른 사업에 배정하지 않고 남겨둘 금액인지 알려주세요.'
  other=[PENDING[key] for key in pending if key not in ('reserve_amount','aggregate')]
  if other:guidance+=' '+' '.join(other)
  return dict(prompt=guidance,choices=[],reason='별도 예약액과 전체 예산은 집행 가능성과 다릅니다.')
 if not pending:return None
 return dict(prompt=' '.join(PENDING[key] for key in pending),choices=[],reason='합계 예산이 맞더라도 재원별·시점별 조건을 무시해 실행 가능하다고 표시하지 않습니다.')
