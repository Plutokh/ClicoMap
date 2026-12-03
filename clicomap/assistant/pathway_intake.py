"""Scoped literal conditions for a monthly plan, including unresolved requirements."""
from copy import deepcopy
import re

from .extraction_grounding import MONEY_NUM,number_value

TIMING={
 'lead_months':r'(?:설치\s*준비(?:\s*기간)?|준비\s*기간|준공까지|납품까지)\s*(?:은|는|이|가|을|를|에|도|:)?\s*(\d+)\s*개월',
 'lag_months':r'(?:효과\s*(?:지연|시차)\s*(?:기간)?\s*(?:은|는|이|가|을|를|:)?|효과가?\s*나타나기까지)\s*(\d+)\s*개월',
 'ramp_months':r'(?:상승\s*시간상수|반응\s*시간상수)\s*(?:은|는|이|가|을|를|:)?\s*(\d+(?:\.\d+)?)\s*개월',
 'life_months':r'수명\s*(?:은|는|이|가|을|를|:)?\s*(\d+)\s*(개월|년)'}
AMBIGUOUS_RESPONSE=r'(\d+(?:[.]\d+)?)\s*개월\s*(?:동안|에\s*걸쳐)\s*(?:천천히|서서히).{0,20}?(?:효과|성능)'
LABELS={'lead_months':'설치 준비','lag_months':'효과 지연','ramp_months':'상승 시간상수','life_months':'수명',
    'stock':'신규 적격 재고','participation':'참여율','duty':'가동률','capacity':'월 설치 상한'}
SCOPES={'bus':'버스','boiler':'보일러','both':'두 정책'}
SPECIES_NAMES={s.lower():s for s in ('NOx','SOx','PM2.5','VOC','NH3','CO','PM10','TSP','BC')}


def _clauses(text):
    # Decimal points and number-group commas are not sentence boundaries.
    return [part.strip() for part in re.split(r'[;\n]|(?<!\d)\.(?!\d)|,(?!\d)|(?<=하고)\s+|\s+그리고\s+',text) if part.strip()]


def _scope(prefix):
    matches=list(re.finditer(r'버스|보일러|두\s*정책|모든\s*정책|공통',prefix))
    if not matches:return None
    last=matches[-1]
    # A policy in an introductory budget sentence does not own later scalars.
    gap=prefix[last.end():]
    gap=re.sub(r'(?:매년\s*(?:\d{1,2}\s*(?:월\s*)?[,·와과~–-]\s*)*\d{1,2}\s*월|20\d{2}년\s*\d{1,2}월(?:부터\s*(?:20\d{2}년\s*)?\d{1,2}월까지)?)','',gap)
    if len(gap)>22 or re.search(r'\d|원|첫해|년차|둘째|셋째',gap):return None
    if re.fullmatch(r'두\s*정책|모든\s*정책|공통',last[0]):return 'both'
    if len(matches)>1 and re.fullmatch(r'\s*(?:와|과|및|·)\s*',prefix[matches[-2].end():last.start()]):return 'both'
    return 'bus' if last[0]=='버스' else 'boiler'


def collect(text):
    """Operations carry quotes; ambiguity remains a keyed, sticky requirement."""
    operations={};issues={};cleared=set()
    def add(field,scope,command,source,period='constant',value=None):
        key=field+':'+(scope or '?')+':'+period
        lower,upper=(1,240) if field=='life_months' else (0,120) if field in TIMING else (0,100) if field in ('participation','duty') else (0,100000)
        if value is not None and not lower<=value<=upper:
            issues[key]={'field':field,'invalid':True,'prompt':LABELS[field]+f'의 허용 범위는{lower}~{upper}입니다. 정책·단위를 포함한 적용 값 하나를 다시 알려주세요.'}
            return
        if scope is None:
            when='' if period=='constant' else period+' '
            prior=issues.get(key,{})
            values=set(prior.get('values',[]))
            if value is not None:values.add(value)
            issues[key]={'field':field,'prompt':LABELS[field]+'은 어느 정책에 적용할까요? 예: 버스 '+source+' 또는 두 정책 '+source+'.',
                'choices':[when+name+' '+source for name in SCOPES.values()],'values':sorted(values)}
            if len(values)>1:issues[key].update(conflict=True,prompt=LABELS[field]+'에 서로 다른 값이 있습니다. 적용할 최종 값 하나와 정책을 알려주세요.',choices=[])
            return
        record=dict(field=field,scope=scope,command=command,quote=source,value=value)
        same=key in operations and (operations[key]['value']==value if value is not None else operations[key]['command']==command)
        if key in operations and not same:
            issues[key]={'field':field,'prompt':SCOPES[scope]+'의 '+LABELS[field]+'에 서로 다른 값이 있습니다. 적용할 값 하나를 알려주세요.'}
        else:operations[key]=record
        cleared.update([key,field+':?:'+period])
    for clause in _clauses(text):
        for field,pattern in TIMING.items():
            for match in re.finditer(pattern,clause):
                scope=_scope(clause[:match.start()]);source=match[0]
                command=(SCOPES.get(scope,'')+' '+source).strip()
                value=float(match[1])*(12 if field=='life_months' and match[2]=='년' else 1)
                period='constant'
                if field in ('lag_months','ramp_months') and re.search(r'신규\s*(?:설치분?|발주분?|지원분?|설비|자산)|새로\s*(?:설치|발주|지원)',clause):
                    command=source=clause
                    date=re.search(r'(20\d{2})\s*년\s*(\d{1,2})\s*월',clause)
                    if date:period='vintage:'+date[1]+'-'+date[2]
                add(field,scope,command,source,period=period,value=value)
        # Conditional thresholds are not participation settings.
        conditional=bool(re.search(r'성과|미만|이상.*이면|실측|관측',clause) or '가정' in clause and not re.search(r'버스|보일러',clause))
        if not conditional:
            for field,word in [('participation','참여율'),('duty','가동률')]:
                matches=list(re.finditer(word+r'\s*(?:은|는|을|를|이|가|:)?\s*(-?\d+(?:\.\d+)?)\s*%',clause))
                if word in clause and not matches:
                    scope=_scope(clause[:clause.index(word)])
                    issues[field+':'+(scope or '?')+':value']={'field':field,'prompt':word+'의 적용 정책·기간·값을 알려주세요. 예: 보일러 전체 기간 참여율50%. 이전 가정을 그대로 사용하지 않습니다.'}
                for match in matches:
                    scope=_scope(clause[:match.start()]);prefix=clause[:match.start()]
                    periods=list(re.finditer(r'(전체\s*기간|매년\s*(?:\d{1,2}\s*(?:월\s*)?[,·와과~–-]\s*)*\d{1,2}\s*월|20\d{2}년\s*\d{1,2}월(?:부터\s*(?:20\d{2}년\s*)?\d{1,2}월까지)?)',prefix))
                    period=periods[-1] if periods else None
                    if period:
                        when=period[0]
                        add(field,scope,when+' '+SCOPES.get(scope,'')+' '+match[0],match[0],when.replace(' ',''),float(match[1]))
                    else:issues[field+':'+(scope or '?')+':period']={'field':field,'prompt':word+'을 적용할 기간도 알려주세요. 예: 보일러 전체 기간 참여율50% 또는 버스 매년6~8월 가동률0%.'}
        for field,pattern in [('stock',r'(?:신규\s*)?적격\s*재고\s*(?:는|은|이|가|:)?\s*(?:총\s*)?(\d+)\s*(?:대|가구|개소|곳)'),
            ('capacity',r'월\s*(?:설치|시공)\s*상한\s*(?:은|는|을|를|:)?\s*(\d+)\s*(?:대|개소|곳)')]:
            for match in re.finditer(pattern,clause):
                scope=_scope(clause[:match.start()]);word='신규 적격 재고' if field=='stock' else '월 설치 상한'
                add(field,scope,SCOPES.get(scope,'')+' '+word+match[1]+'대',match[0],value=int(match[1]))
        install=re.search(r'(매년\s*(?:\d{1,2}\s*(?:월\s*)?[,·와과]\s*)*\d{1,2}\s*월)\s*(?:에)?만\s*(?:설치|발주|시공)',clause)
        if install:
            scope=_scope(clause[:install.start()]) or _scope(clause[install.end():])
            if scope:
                key='install:'+scope
                operations[key]=dict(field='install',scope=scope,command=install[1]+'만 '+SCOPES[scope]+' 설치',quote=install[0])
                cleared.add(key)
                cleared.add('install:?')
            else:issues['install:?']={'field':'install','prompt':'어느 정책의 설치 월인지 알려주세요. 예: 버스는 매년1·3·5월에만 설치.'}
        elif re.search(r'매년.{0,40}월.{0,15}(?:설치|발주|시공)',clause):
            scope=_scope(clause[:clause.index('매년')])
            issues['install:'+(scope or '?')]={'field':'install','prompt':'설치 월 조건을 빠짐없이 다시 알려주세요. 예: 버스는 매년1·3·5월에만 설치. 읽지 못한 월을 생략하고 계산하지 않습니다.'}
    from .pathway_source_funds import NAME as SOURCE_NAME
    carry_text=re.sub(SOURCE_NAME+r'[^.;\n]{0,60}?이월\s*(?:가능|불가|금지|허용|해줘|한다|없음)', '', text)
    if re.search(r'이월\s*(?:하지\s*(?:마|않)|금지|불가|없|안\s*해)|이월하지',carry_text):
        operations['carryover']=dict(field='carryover',value=False,quote=text);cleared.add('carryover')
    elif re.search(r'이월\s*(?:허용|가능|해줘|한다|하도록)',carry_text):
        operations['carryover']=dict(field='carryover',value=True,quote=text);cleared.add('carryover')
    for key,pattern,prompt in [
      ('earmark',r'(?:버스|보일러)\s*예산\s*'+MONEY_NUM+r'\s*원|용도를?\s*바꾸지|전용\s*금지',
       '정책별 용도 지정 예산은 전체 예산과 구분해야 합니다. 현재 자동 계획은 합산 재원 제약이며 정책별 지출 한도를 판정하지 못합니다. 용도별 제약을 유지한 사업 입력으로 검토할지, 합산 예산만 별도로 볼지 확인해 주세요.'),
      ('performance',r'성과.*(?:확인|미만|이상)|참여율.*미만|예산.*(?:성공|실패)',
       '성과 조건의 판단 연도·월, 지표·기준, 예산 변경 시작 월·배수와 판단 월의 미래 가정값을 알려주세요. 예: 2027년12월 참여율70%미만이면 2028년1월부터 전체 예산50%, 2027년12월 참여율60%로 가정. 미래 실적을 관측으로 만들지 않습니다.'),
      ('shared_source',r'같은\s*배출원|공통\s*배출원|감축량.*겹',
       '같은 배출원의 중복 조건을 보존했습니다. 사업별 배출원 연결과 물질별 월 상한이 필요합니다. 현재 공개 참고의 독립 배출원 가정을 그대로 적용하지 않습니다.'),
      ('existing',r'이미.*(?:설치|장치)|기존.*(?:설치|장치|설비)',
       '기존 설치분은 신규 재고와 별도입니다. 정책·기존 대수·준공 후 경과 개월·기사용 주행량을 알려주세요. 공개 기본 신규 계획에 기존 자산을 제외한 채 답하지 않습니다.'),
      ]:
        if re.search(pattern,text,re.I):issues[key]={'field':key,'prompt':prompt}
    if 'earmark' in issues:issues['earmark']['choices']=['용도별 제약은 충족 판정에서 제외하고 합산 예산만 별도 검토']
    if text=='용도별 제약은 충족 판정에서 제외하고 합산 예산만 별도 검토':
        issues.pop('earmark',None);cleared.add('earmark')
        cleared.add('earmark_funding');cleared.add('policy_cap:bus');cleared.add('policy_cap:boiler')
        operations['earmark_scope']=dict(field='assumption',exclusion='earmark',quote='사용자가 용도별 예산 제약의 충족 판정을 제외하고 합산 예산만 별도 검토하도록 선택함. 원래 용도별 제약을 충족했다는 결과가 아님.')
    if 'shared_source' in issues:issues['shared_source']['choices']=['공통 배출원 조건을 제외하고 독립 배출원 가정으로 별도 검토']
    if text=='공통 배출원 조건을 제외하고 독립 배출원 가정으로 별도 검토':
        issues.pop('shared_source',None);cleared.add('shared_source')
        operations['source_scope']=dict(field='assumption',exclusion='shared_source',quote='사용자가 공통 배출원 조건을 충족 판정에서 제외하고 독립 배출원 가정으로 별도 검토하도록 선택함. 중복 감축을 검증했다는 결과가 아님.')
    species=r'NOx|SOx|PM2\.5|VOC|NH3|CO|PM10|TSP|BC'
    for match in re.finditer(r'(?<![A-Za-z0-9])('+species+r')(?![A-Za-z0-9]).{0,15}?(?:증가하면\s*안|늘면\s*안|비증가)',text,re.I):
        name=SPECIES_NAMES[match[1].lower()];key='nonincrease:'+name
        issues[key]=dict(field='nonincrease',prompt=name+' 비증가 조건은 매월인가요, 전체 평가기간 누적인가요?',
            choices=[name+' 매월 최소0kg',name+' 전체기간 누적 최소0kg'])
    for match in re.finditer(r'(?<![A-Za-z0-9])('+species+r')(?![A-Za-z0-9])\s*(?:는|은|을|를)?\s*(매월|전체\s*기간\s*누적)\s*최소\s*0\s*kg',text,re.I):
        name=SPECIES_NAMES[match[1].lower()];key='nonincrease:'+name
        operations[key]=dict(field='nonincrease',species=name,kind='monthly' if match[2]=='매월' else 'cumulative',quote=match[0])
        issues.pop(key,None);cleared.add(key)
    if re.search(r'CO2.{0,15}(?:증가하면\s*안|늘면\s*안|비증가)',text,re.I):
        issues['unsupported_co2']={'field':'unsupported_co2','prompt':'CO2 제약을 CO로 바꾸지 않았습니다. 현재9종 직접 배출 계획에는 CO2가 없으므로 온실가스 계수·평가 범위를 별도 모델에서 연결해야 합니다.'}
    existing=re.search(r'기존\s*(버스|보일러)\s*(?:장치|설비)?\s*(\d+)\s*(?:대|개소|가구)',text)
    age=re.search(r'준공\s*(?:후)?\s*(\d+)\s*개월',text)
    activity=re.search(r'기사용\s*(?:주행량|량)\s*(\d+(?:\.\d+)?)\s*(?:km)?',text)
    if existing and age and activity:
        pid='bus' if existing[1]=='버스' else 'boiler'
        operations['existing:'+pid]=dict(field='existing',policy=pid,quantity=int(existing[2]),age_months=int(age[1]),activity_used=float(activity[1]),quote=text)
        issues.pop('existing',None);cleared.add('existing')
    # Explicit future branches use percentages in the same indicator units.
    rule=re.search(r'(20\d{2})년\s*(\d{1,2})월\s*참여율\s*(\d+(?:\.\d+)?)%\s*(미만|이상)이면\s*(20\d{2})년\s*(\d{1,2})월부터\s*전체\s*예산\s*(\d+(?:\.\d+)?)%',text)
    if rule:
        at=f'{rule[1]}-{int(rule[2]):02d}';start=f'{rule[5]}-{int(rule[6]):02d}'
        operations['performance_rule']=dict(field='performance_rule',at=at,start=start,threshold=float(rule[3]),operator='lt' if rule[4]=='미만' else 'ge',multiplier=float(rule[7])/100,quote=rule[0])
        issues.pop('performance',None);cleared.add('performance')
    scoped=re.search(r'(20\d{2})년\s*(\d{1,2})월\s*참여율\s*(\d+(?:\.\d+)?)%\s*(미만|이상)이면\s*(20\d{2})년\s*(\d{1,2})월부터\s*(공통|버스\s*전용|보일러\s*전용)\s*(?:계정|재원)\s*예산\s*(\d+(?:\.\d+)?)%',text)
    if scoped:
        name=scoped[7].replace(' ','');fid={'공통':'shared','버스전용':'conversation_bus','보일러전용':'conversation_boiler'}[name]
        operations['performance_rule']=dict(field='performance_rule',at=f'{scoped[1]}-{int(scoped[2]):02d}',start=f'{scoped[5]}-{int(scoped[6]):02d}',threshold=float(scoped[3]),operator='lt' if scoped[4]=='미만' else 'ge',multiplier=float(scoped[8])/100,fund=fid,quote=scoped[0])
        issues.pop('performance',None);cleared.add('performance')
    observed=re.search(r'(20\d{2})년\s*(\d{1,2})월\s*참여율\s*(\d+(?:\.\d+)?)%로\s*가정',text)
    if observed:
        operations['performance_value']=dict(field='performance_value',at=f'{observed[1]}-{int(observed[2]):02d}',value=float(observed[3]),quote=observed[0]);cleared.add('performance_value')
    from .pathway_fiscal import collect as fiscal_conditions
    fiscal_ops,fiscal_issues=fiscal_conditions(text)
    from .pathway_funds import collect as fund_conditions
    fund_ops,fund_issues,fund_cleared=fund_conditions(text)
    for key in fund_cleared:
        issues.pop(key,None);fiscal_issues.pop(key,None);cleared.add(key)
    for op in fund_ops.values():
        if op['field']=='fund_grant':fiscal_issues.pop('policy_cap:'+op['policy'],None)
    operations.update(fund_ops);issues.update(fund_issues)
    if any(op['field']=='policy_cap' for op in fiscal_ops.values()) or any(key.startswith('policy_cap:') for key in fiscal_issues):
        issues.pop('earmark',None);cleared.add('earmark')
    for key,op in fiscal_ops.items():
        operations[key]=op;cleared.add(key)
        cleared.add(('policy_cap:' if op['field']=='policy_cap' else 'fixed_cost:')+op['policy'])
    issues.update(fiscal_issues)
    return dict(operations=operations,issues=issues,cleared=sorted(cleared))


def merge(draft,text):
    result=deepcopy(draft);patch=collect(text)
    operations=result.setdefault('literal_operations',{});issues=result.setdefault('literal_issues',{})
    pending_scope=result.get('pending_cohort_scope')
    if pending_scope and text.strip()=='신규 설치분만':
        for key in pending_scope['keys']:
            if key in operations:operations[key]['command']+=' 신규 설치분만'
        result.pop('pending_cohort_scope',None)
    for key in patch['cleared']:issues.pop(key,None)
    if any(op.get('exclusion')=='earmark' for op in patch['operations'].values()):
        for key in list(operations):
            if operations[key]['field'] in ('policy_cap','fund_grant','fund_mode'):operations.pop(key)
        for key in list(issues):
            if key.startswith('fund_') and key!='fund_spending_commitment':issues.pop(key)
    operations.update(patch['operations']);issues.update(patch['issues'])
    pending=result.setdefault('ambiguous_response',[])
    for match in re.finditer(AMBIGUOUS_RESPONSE,text):
        item=dict(months=float(match[1]),quote=match[0])
        if item not in pending:pending.append(item)
    if re.search(r'뜻|의미',text):
        confirmed={op.get('value') for op in patch['operations'].values() if op['field'] in ('lag_months','ramp_months') and op.get('scope') in SCOPES}
        pending[:]=[item for item in pending if item['months'] not in confirmed]
    if pending:issues['response_definition']=dict(field='response_definition',prompt='천천히 효과가 나타나는 기간은 효과 시작 전 지연과 상승 시간상수가 다릅니다. 적용 정책과 뜻을 알려주세요. 예: 버스만 효과 지연6개월이라는 뜻이야. 임의로 수학식에 넣지 않습니다.')
    else:issues.pop('response_definition',None)
    if 'fund_mode' in operations:issues.pop('fund_confirmation',None)
    # An unscoped constant is safe only when the question names one candidate.
    question=result.get('policy_text','')+'\n'+text;result['policy_text']=question[-4000:]
    named=[pid for pid,word in [('bus','버스'),('boiler','보일러')] if word in question]
    if len(named)==1:
        for key in list(issues):
            if ':?:constant' in key:
                if issues[key].get('conflict') or issues[key].get('invalid'):continue
                field=issues[key]['field']
                matches=list(re.finditer(TIMING.get(field,r'(?!)'),question))
                if matches:
                    source=matches[-1][0];pid=named[0];operations[field+':'+pid+':constant']=dict(field=field,scope=pid,command=SCOPES[pid]+' '+source,quote=source)
                    issues.pop(key)
    for op in patch['operations'].values():
        if op.get('scope'):
            issues.pop(op['field']+':'+op['scope']+':period',None)
            issues.pop(op['field']+':'+op['scope']+':value',None)
    if 'performance_rule' in operations:
        rule=operations['performance_rule'];value=operations.get('performance_value')
        if not value or value['at']!=rule['at']:issues['performance_value']={'field':'performance_value','prompt':rule['at']+' 판단 월의 참여율을 미래 가정값으로 알려주세요. 예: '+rule['at'].replace('-','년')+'월 참여율60%로 가정.'}
        else:issues.pop('performance_value',None)
    from .pathway_source_funds import merge as merge_sources
    return merge_sources(result,text)


def apply(request,draft,*,preview=False,objective_sources=None):
    from .pathway_edits import edit_request
    from clicomap.planning.pathway_service import months,validate_request
    if draft.get('literal_issues') and not preview:raise ValueError(next(iter(draft['literal_issues'].values()))['prompt'])
    r=deepcopy(request);clock=months(r['start'],r['months']);ops=draft.get('literal_operations',{})
    # Establish all existing cohorts before interpreting any timing operation;
    # insertion order in the user's sentences must not change asset scope.
    for op in ops.values():
        if op['field']=='existing':
            p=next((p for p in r['policies'] if p['id']==op['policy']),None)
            if p is None:raise ValueError('기존 자산에 해당하는 정책 후보가 필요합니다.')
            p['existing']=[{key:op[key] for key in ('quantity','age_months','activity_used')}]
    if 'carryover' in ops:r['carryover']=ops['carryover']['value']
    for field,value in draft.get('timing',{}).items():
        if not any(op.get('field')==field for op in ops.values()):
            if len(r['policies'])!=1:raise ValueError(LABELS[field]+'을 적용할 정책을 알려주세요. 두 정책에 자동 복사하지 않습니다.')
            r['policies'][0][field]=value
    fiscal=[op for op in ops.values() if op['field'] in ('policy_cap','fixed_cost')]
    if fiscal:
        from .pathway_fiscal import apply as apply_fiscal
        r=apply_fiscal(r,fiscal)
    funds=[op for op in ops.values() if op['field']=='fund_grant']
    if funds and (not preview or 'fund_mode' in ops):
        from .pathway_funds import apply as apply_funds
        sources={op['source'] for op in funds if 'source' in op}
        source=ops.get('fund_source',{}).get('source',next(iter(sources)) if len(sources)==1 else 'allocation')
        if len(sources)>1 and 'fund_source' not in ops:raise ValueError('전용 재원의 기존 배정과 추가 교부가 섞여 있습니다. 적용할 재원 출처를 구분해 주세요.')
        r=apply_funds(r,funds,ops.get('fund_mode',{}).get('carryover'),source=source)
    for key,op in ops.items():
        field=op['field']
        if 'command' in op:
            try:r,_=edit_request(r,op['command'])
            except ValueError as error:
                from .pathway_cohorts import ScopeRequired
                if isinstance(error,ScopeRequired):error.operation_keys=[key]
                raise
        elif field=='carryover':r['carryover']=op['value']
        elif field=='existing':
            p=next((p for p in r['policies'] if p['id']==op['policy']),None)
            if p is None:raise ValueError('기존 자산에 해당하는 정책 후보가 필요합니다.')
            p['existing']=[{key:op[key] for key in ('quantity','age_months','activity_used')}]
        elif field=='nonincrease':
            targets=range(r['months']) if op['kind']=='monthly' else [r['months']-1]
            r['targets']=[t for t in r['targets'] if t['species']!=op['species']]
            r['targets'].extend(dict(month=t,species=op['species'],minimum_kg=0.,kind=op['kind']) for t in targets)
        elif op.get('exclusion'):
            excluded=r['provenance'].setdefault('conversation_scope_exclusions',[])
            if op['exclusion'] not in excluded:excluded.append(op['exclusion'])
    if 'performance_rule' in ops or 'performance_value' in ops:
        from .pathway_performance import apply as apply_performance
        r=apply_performance(r,ops,preview=preview)
    if window := draft.get('support_window'):
        from .pathway_order_windows import apply as apply_support_window

        r=apply_support_window(r,window,continues=draft.get('support_keeps_operation',False))
    from .pathway_source_funds import apply as apply_sources
    from .pathway_objective_intake import apply as apply_objective

    r=apply_sources(r,draft,preview=preview)
    r=apply_objective(r,draft,sources=objective_sources)
    r['provenance'].setdefault('conversation_assumptions',[]).extend('명시한 계획 조건·현장 실측 아님: '+(op['command']+' / 원문 값: '+op['quote'] if 'command' in op else op['quote']) for op in ops.values())
    return validate_request(r)
