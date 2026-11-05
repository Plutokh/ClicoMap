"""Literal, provider-independent funding obligations; the solver owns arithmetic."""
from copy import deepcopy
import math
import re

from .extraction_grounding import MONEY_NUM,number_value

ALL_COMPONENTS=['capex','variable_opex','fixed_opex']
PRESETS={
 '전체 기간 · 각 정책별 · 매월 · 설치·운영비 항목별 매칭':dict(policies='all',window='all',timing='monthly',scope='per_policy',cost_basis='each_component',components=ALL_COMPONENTS),
 '전체 기간 · 각 정책별 · 매월 · 설치비만 매칭':dict(policies='all',window='all',timing='monthly',scope='per_policy',cost_basis='each_component',components=['capex']),
 '전체 기간 · 정책 합산 · 기간 합계 · 설치·운영비 합산 매칭':dict(policies='all',window='all',timing='window_total',scope='aggregate',cost_basis='combined_components',components=ALL_COMPONENTS)}


def is_update(text):
    from .pathway_source_funds import NAME
    return bool(re.search(NAME,text) or re.search(r'매칭|최소\s*집행|전액\s*집행|재원\s*변경|모든\s*재원|전체\s*재원|매월\s*실제\s*지급액|기간\s*합계\s*지급액',text))


def requires_v4(state):return bool(state.get('mode')=='matching' or state.get('shares') or state.get('minimum_spend') or state.get('component_eligibility'))


def collect(state,text):
    """Keep invalid amendments pending; unrelated replies never reuse an old value."""
    from .pathway_source_funds import NAME,NAMES,SOURCES
    errors=state.setdefault('entry_issues',{});definition=state.setdefault('matching_definition',{})
    if text in PRESETS:
        definition.update(deepcopy(PRESETS[text]));errors.pop('matching:definition',None)
    seen={};conflicts=set()
    pattern='('+NAME+r')\s*(?:는|은)?\s*([-−]?\s*\d+(?:[.]\d+)?)\s*%'
    for m in re.finditer(pattern,text):
        key=NAMES[m[1]];amount=float(m[2].replace(' ','').replace('−','-'));error='share:'+key
        state['mode']='matching'
        if not 0<=amount<=100:
            errors[error]=SOURCES[key]+' 매칭 비율은0~100%로 알려주세요. 이전 비율로 대신 계산하지 않습니다.';continue
        if key in seen and seen[key]!=amount:
            conflicts.add(key);errors[error]=SOURCES[key]+' 매칭 비율이 두 값입니다. 최종 비율 하나를 다시 알려주세요.'
        if key in conflicts:continue
        seen[key]=amount;state['shares'][key]=amount;errors.pop(error,None)
    mentions=list(re.finditer(NAME,text))
    for i,m in enumerate(mentions):
        key=NAMES[m[0]];segment=text[m.start():mentions[i+1].start() if i+1<len(mentions) else len(text)]
        segment=re.split(r'[;\n]|(?<!\d)\.(?!\d)',segment)[0]
        exact=re.match(pattern,segment)
        if '%' in segment and (not exact or re.search(r'약|대략|정도|쯤|아니라|말고|않|~|～',segment)):
            errors['share:'+key]=SOURCES[key]+' 매칭 비율이 범위·근삿값·정정 표현입니다. 최종 확정 비율 하나를 알려주세요. 이전 값을 재사용하지 않습니다.'
    # A single active rule can be specified incrementally; multiple distinct
    # rules must use the native contract rather than being flattened here.
    clauses=re.split(r'(?<!\d)\.(?!\d)|[;\n]',text)
    rule_text=';'.join(c for c in clauses if not re.search(r'사용\s*가능',c) and
      ('매칭' in c or state.get('mode')=='matching' and re.search(r'매월\s*실제\s*지급액|기간\s*합계\s*지급액',c)))
    declarations={}
    def add(key,value):
        if key in declarations and declarations[key]!=value:
            errors['matching:definition']='같은 문장에 서로 다른 매칭 적용 기준이 있습니다. 최종 정책·비용·지급 기준 하나씩 알려주세요.'
        else:declarations[key]=value
    if re.search(r'(?:모든|전체)\s*(?:정책|사업|후보)',rule_text):add('policies','all')
    m=re.search(r'매칭\s*대상은?\s*(버스|보일러)(?:\s*(?:와|과|·|,)\s*(버스|보일러))?',rule_text)
    if m:add('policies',sorted({'bus' if x=='버스' else 'boiler' for x in m.groups() if x}))
    if re.search(r'정책별|사업별|각\s*정책',rule_text):add('scope','per_policy')
    if re.search(r'정책\s*합산|사업\s*합산',rule_text):add('scope','aggregate')
    if re.search(r'매월.*(?:지급|매칭)|매칭.*매월',rule_text):add('timing','monthly')
    if re.search(r'기간\s*(?:합계|누적).*(?:지급|매칭)|매칭.*기간\s*(?:합계|누적)',rule_text):add('timing','window_total')
    if re.search(r'설치비\s*만',rule_text):add('components',['capex'])
    if re.search(r'설치\s*[·와/+]\s*운영비|설치비\s*와\s*운영비',rule_text):add('components',ALL_COMPONENTS.copy())
    if re.search(r'항목별|비용별|설치비만',rule_text):add('cost_basis','each_component')
    if re.search(r'비용\s*합산|운영비\s*합산',rule_text):add('cost_basis','combined_components')
    if re.search(r'전체\s*(?:평가)?\s*기간',rule_text):add('window','all')
    m=re.search(r'매칭\s*(?:적용)?\s*기간\s*(?:은|:)?\s*(20\d{2})년\s*(\d{1,2})월부터\s*(20\d{2})년\s*(\d{1,2})월까지',rule_text)
    if m:
        a,b,c,d=map(int,m.groups())
        if not 1<=b<=12 or not 1<=d<=12 or (a,b)>(c,d):errors['matching:window']='매칭 적용의 시작·종료 연도와 월을 다시 알려주세요.'
        else:add('window',[f'{a}-{b:02d}',f'{c}-{d:02d}']);errors.pop('matching:window',None)
    if declarations and 'matching:definition' not in errors:definition.update(declarations)
    # Explicit component eligibility is independent of matching proportions.
    usage=state.setdefault('component_eligibility',{})
    if re.search(r'모든\s*재원.*설치비.*운영비.*(?:모두|전체).*사용\s*가능',text):
        for key in set(state['amounts_krw'])|set(state['shares']):usage[key]=ALL_COMPONENTS.copy()
    for m in re.finditer('('+NAME+r')\s*(?:은|는)?\s*(설치비만|설치비와\s*운영비\s*모두|운영비만)\s*사용\s*가능',text):
        usage[NAMES[m[1]]]=['capex'] if m[2]=='설치비만' else ['variable_opex','fixed_opex'] if m[2]=='운영비만' else ALL_COMPONENTS.copy()
    minimum=state.setdefault('minimum_spend',[])
    if '최소 집행 조건 초기화' in text:
        minimum.clear()
        for key in list(errors):
            if key.startswith('minimum:'):errors.pop(key)
    target='('+NAME+r'|전체\s*재원)\s*(?:은|는)?\s*(20\d{2})년\s*(\d{1,2})월부터\s*(20\d{2})년\s*(\d{1,2})월까지\s*최소\s*('+MONEY_NUM+r')\s*원\s*집행'
    found=False;seen_min={};minimum_conflicts=set()
    for m in re.finditer(target,text):
        found=True;fund=None if m[1].replace(' ','')=='전체재원' else NAMES[m[1]]
        a,b,c,d=map(int,m.group(2,3,4,5));amount=number_value(m[6]);key='minimum:'+str((fund,a,b,c,d))
        if not 1<=b<=12 or not 1<=d<=12 or (a,b)>(c,d) or not math.isfinite(amount) or amount<0 or amount!=int(amount):
            errors[key]='최소 집행의 재원·시작월·마감월·0원 이상 확정 금액을 다시 알려주세요.';continue
        item=dict(fund=fund,start=f'{a}-{b:02d}',end=f'{c}-{d:02d}',minimum_krw=int(amount),basis='사용자 명시 실제 지급 하한 · '+m[0])
        identity=(fund,item['start'],item['end'])
        if identity in seen_min and seen_min[identity]!=amount:
            minimum_conflicts.add(identity);errors[key]='같은 재원·기간의 최소 집행액이 두 값입니다. 최종 금액 하나를 알려주세요.';continue
        if identity in minimum_conflicts:continue
        seen_min[identity]=amount
        minimum[:]=[x for x in minimum if (x['fund'],x['start'],x['end'])!=identity];minimum.append(item);errors.pop(key,None)
    definition_change=bool(re.search(r'전액\s*(?:집행)?\s*의무\s*대신\s*최소\s*집행',text))
    if '최소' in text and '집행' in text and not found and '초기화' not in text and not definition_change:
        errors['minimum:unparsed']='최소 집행은 재원·시작월·마감월·금액을 함께 알려주세요. 예: 전체 재원은2027년1월부터2027년12월까지 최소5억원 집행.'
    elif found:errors.pop('minimum:unparsed',None)
    if definition_change:state['spending_rule']='minimum_explicit'


def issues(state):
    """One reviewable question at a time; no inferred match or spending amount."""
    from .pathway_source_funds import SOURCES
    out={}
    if state['shares'] or state.get('mode')=='matching':
        shares=state['shares'];definition=state.get('matching_definition',{})
        missing=[k for k in ('policies','components','scope','timing','cost_basis','window') if k not in definition]
        if not shares or not math.isclose(sum(shares.values()),100.,rel_tol=0,abs_tol=1e-8):
            out['matching']=dict(field='source_funding',prompt='매칭 비율의 합계가100%가 되도록 재원별 확정 비율을 알려주세요. 미확보 비율을 다른 재원에 자동 배분하지 않습니다.')
        elif missing:
            out['matching']=dict(field='source_funding',prompt='매칭의 대상 정책·비용과 지급 시점·적용 기간을 확인해 주세요. 설치비만인지 운영비도 포함하는지, 매월인지 기간 합계인지에 따라 가능한 계획이 달라집니다. 아래 기준을 선택하거나 직접 명시할 수 있습니다.',choices=list(PRESETS))
        for key in set(state['amounts_krw'])|set(shares):
            if key not in state.get('component_eligibility',{}):
                out['components:'+key]=dict(field='source_funding',prompt=SOURCES[key]+'가 설치비·운영비 중 어디에 사용 가능한지 알려주세요. 예: '+SOURCES[key]+'는설치비만 사용 가능, 또는 모든 재원은 설치비와 운영비 모두 사용 가능. 매칭 대상 비용과 재원 사용 범위는 별개입니다.')
    if state.get('deadline_question') and state.get('spending_rule')!='expiry_only':
        minimum=state.get('minimum_spend',[])
        full=sum(state['amounts_krw'].values())
        satisfied=bool(minimum) and (state.get('spending_rule')!='mandatory' or any(x['fund'] is None and x['minimum_krw']>=full for x in minimum))
        if not satisfied:
            out['spending']=dict(field='source_funding',prompt='잔액 소멸과 반드시 지급할 최소 금액을 구분해 주세요. 예: 전체 재원은2027년1월부터2027년12월까지 최소5억원 집행. 전액 의무를 낮은 최소액으로 바꾸려면 “전액 집행 의무 대신 최소 집행”이라고 명시해 주세요. 불가능하면 부족액을 계산합니다.')
    return out


def build(request,state,*,existing=False):
    """Compile declared obligations to the existing version-four contract."""
    from clicomap.planning.financing_contracts import defaults,validate_request
    from clicomap.planning.policy_pathways import months
    pending=issues(state)
    if state.get('entry_issues'):raise ValueError(next(iter(state['entry_issues'].values())))
    if pending:raise ValueError(next(iter(pending.values()))['prompt'])
    r=deepcopy(request);r['schema']=4;finance=defaults(r);clock=months(r['start'],r['months'])
    ids={p['id'] for p in r['policies']};funds={f['id'] for f in r['funds']}
    def window(value):
        if value=='all':return 0,len(clock)-1
        if not isinstance(value,list) or len(value)!=2 or any(at not in clock for at in value):raise ValueError('매칭·집행 기간이 평가 기간 밖입니다. 기간을 자르거나 이동하지 않습니다.')
        a,b=map(clock.index,value)
        if a>b:raise ValueError('매칭·집행 종료 월이 시작 월보다 빠릅니다.')
        if a<r['frozen_months'] and not existing:raise ValueError('확정된 과거의 재원별 지급 조건을 대화로 다시 배정하지 않습니다.')
        return a,b
    if state.get('mode')=='matching' or state['shares']:
        d=state['matching_definition'];a,b=window(d['window']);selected=sorted(ids) if d['policies']=='all' else d['policies']
        if not selected or not set(selected)<=ids:raise ValueError('매칭 대상 정책이 현재 후보에 없습니다.')
        shares={'source_'+key:value/100 for key,value in state['shares'].items()}
        if not set(shares)<=funds:raise ValueError('매칭 부담 재원의 확정 교부액·일정이 없습니다. 비율로 재원 금액을 만들지 않습니다.')
        finance['matching']=[dict(policies=selected,components=d['components'],from_month=a,through_month=b,timing=d['timing'],scope=d['scope'],cost_basis=d['cost_basis'],shares=shares,
           basis='사용자가 명시한 매칭 범위·비율·지급 기준 · 실제 교부·회계 관측 아님')]
    for key,components in state.get('component_eligibility',{}).items():
        fid='source_'+key
        if fid not in funds:raise ValueError('비용 사용 범위에 해당하는 재원 계정이 없습니다.')
        finance['eligible_components'][fid]=components.copy()
    for item in state.get('minimum_spend',[]):
        a,b=window([item['start'],item['end']]);fid=None if item['fund'] is None else 'source_'+item['fund']
        if fid is not None and fid not in funds:raise ValueError('최소 집행의 재원 계정이 없습니다.')
        finance['minimum_spend'].append(dict(fund=fid,from_month=a,through_month=b,minimum_krw=item['minimum_krw'],basis=item['basis']))
    if existing:finance['fixed_allocations']=deepcopy(request.get('financing',{}).get('fixed_allocations',[]))
    r['financing']=finance
    return validate_request(r)
