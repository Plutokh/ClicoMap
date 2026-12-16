"""Screen declared projects against concurrent emission and delivery constraints."""

from math import fsum, isfinite, ulp

from .portfolio_optimizer import MAX_ACTIONS, solve
from clicomap.scenarios.emission_inventory import SPECIES


SECTORS = {'vehicle':'차량', 'industrial':'산업', 'shop':'소규모 상가', 'road':'도로',
           'port':'항만', 'heating':'난방', 'construction':'공사장', 'farm':'농축산', 'other':'기타'}
UNITS = {'대', '곳', '구간', '척', '건'}
SCOPES = {'municipal':'지자체 부담', 'public':'공공지원금', 'project':'총사업비'}
SCOPES['allocation'] = '지원금·직접 발주액'
SITE_SECTORS = {'industrial','shop','construction','farm'}
SECTOR_UNITS = {'vehicle':'대', 'industrial':'곳', 'shop':'곳', 'construction':'곳', 'farm':'곳', 'road':'구간', 'port':'척'}
REQUIRED = {'region','region_name','years','scope','budget'}
SPEND_RELATIONS = {'budget':('budget_relation',{'le','lt'}), 'budget_min':('budget_min_relation',{'ge','gt'})}
CASE_PREFIX = 'budget_case:'
CASE_LIMITS = {'site_cap':'전체 사업장', 'industry_cap':'산업시설'}
AVERAGE_TARGET_PREFIX = 'target_average:'


def candidate_cost_field(key):
    return key.startswith('candidate:') and key.endswith(':cost') and bool(key[10:-5]) and key.count(':')==2


def _case_value(slot,value):
    if slot in CASE_LIMITS:
        return value is None or _number(value,0,1e6,integer=True)
    if slot=='decision':
        return bool(decision_parts(value)[0])
    if candidate_cost_field(slot):
        return value is None or _number(value,1,1e12,integer=True)
    return slot.startswith('target:') and slot[7:] in SPECIES and (value is None or _number(value,0,1e9))


def decision_parts(decision):
    if decision in ('','min_cost'):
        return decision,()
    if isinstance(decision,str):
        mode,_,raw=decision.partition(':')
        foci=tuple(raw.split(','))
        limits={'max':(1,1),'compare':(1,4),'separate':(2,4)}
        if (mode in limits and limits[mode][0]<=len(foci)<=limits[mode][1]
                and len(set(foci))==len(foci) and set(foci)<=set(SPECIES)):
            return mode,foci
    raise ValueError('최소비용 또는 우선 감축할 물질을 확인해 주세요.')


def unpack(fields):
    candidates,targets,floors,pending={},{},{},[]
    for key,value in fields.items():
        slot,_,rest=key.partition(':')
        if slot=='candidate':
            name,_,field=rest.partition(':')
            row=candidates.setdefault(name,{'name':name,'effects':{},'sources':{}})
            if field in SPECIES:
                row['effects'][field]=value
            elif field.startswith('source_'):
                row['sources'][field.removeprefix('source_')]=value
            else:
                row[field]=value
        elif slot=='target':
            targets[rest]=value
        elif slot=='floor' and value:
            floors[rest]=value
        elif slot=='required' and value:
            pending.append(rest)
    return candidates,{s:targets[s] for s in SPECIES if s in targets},floors,pending


def average_targets(fields):
    return {species:fields[key] for species in SPECIES if (key:=AVERAGE_TARGET_PREFIX+species) in fields}


def _number(value,min_value,max_value,*,integer=False):
    return type(value) in (float,int) and isfinite(value) and min_value<=value<=max_value and (not integer or int(value)==value)


def spend_limits(fields):
    """Return inclusive limits on integer won, retaining the entered bounds in fields."""
    minimum=int(fields.get('budget_min',0))+(fields.get('budget_min_relation')=='gt')
    maximum=int(fields['budget'])-(fields.get('budget_relation')=='lt')
    return minimum,maximum


def budget_case_fields(fields,position):
    """Resolve one comparison by its ordinal, independently of its budget."""
    prefix=f'{CASE_PREFIX}{position}:'
    case={key:value for key,value in fields.items() if key not in ('budget_cases','budget_relation') and not key.startswith(CASE_PREFIX)}
    for key,value in fields.items():
        if key.startswith(prefix):
            slot=key[len(prefix):]
            if value is None:
                case.pop(slot,None)
            else:
                case[slot]=value
    return {**case,'budget':fields['budget_cases'][position-1]}


def case_limits(fields,position):
    return {key:fields[path] for key in CASE_LIMITS if (path:=f'{CASE_PREFIX}{position}:{key}') in fields}


def shared_case_basis(fields):
    """Inputs a budget case normally inherits from the current comparison."""
    case_fields={'budget','budget_relation','budget_cases','decision','review','trade',*CASE_LIMITS}
    return {key:value for key,value in fields.items() if key not in case_fields
            and not key.startswith((CASE_PREFIX,'target:'))}


def basis_changes(current,historical):
    before,after=shared_case_basis(historical),shared_case_basis(current)
    return {key:(before.get(key),after.get(key)) for key in sorted(before.keys()|after.keys())
            if before.get(key)!=after.get(key)}


def restore_budget_case(current,historical,*,budget=None,cost_basis=None):
    differences=basis_changes(current,historical)
    if current.get('budget_relation')=='lt' or any(not candidate_cost_field(key) for key in differences):
        raise ValueError('제외 전과 현재의 공통 계산 조건이 달라요. 기록에서 제외 전 분석과 해당 안의 조건을 확인할 수 있습니다.')
    if differences and cost_basis not in ('historical','current'):
        raise ValueError('제외 전과 현재의 공통 계산 조건이 달라요. 복원에 적용할 단가 기준을 알려주세요.')
    cases=current.get('budget_cases',[current['budget']])
    if len(cases)>=3:
        raise ValueError('현재 비교에 이미 세 안이 있어요. 한 안을 제외하면 기록의 안을 추가할 수 있습니다.')
    amount=historical['budget'] if budget is None else budget
    if not _number(amount,0,1e12,integer=True):
        raise ValueError('복원한 안의 예산을 원 단위 정수로 알려주세요.')
    fields={**current,'budget_cases':[*cases,int(amount)]}
    prefix=f'{CASE_PREFIX}{len(cases)+1}:'
    slots={*CASE_LIMITS,*(key for key in current if key.startswith('target:')),
           *(key for key in historical if key.startswith('target:'))}
    for slot in sorted(slots):
        if current.get(slot)!=historical.get(slot):
            fields[prefix+slot]=historical.get(slot)
    if (old_goal:=historical.get('decision','min_cost'))!=current.get('decision','min_cost'):
        fields[prefix+'decision']=old_goal
    if cost_basis=='historical':
        candidates=unpack(historical)[0]
        fields.update({f'{prefix}candidate:{name}:cost':candidate.get('cost') for name,candidate in candidates.items()})
    return fields


def validate(fields):
    candidates,targets,floors,pending=unpack(fields)
    averages=average_targets(fields)
    sizes={'budget':(0,1e12),'budget_min':(0,1e12),'years':(1,50),'site_cap':(0,1e6),'industry_cap':(0,1e6)}
    for key,value in fields.items():
        if key in sizes and not _number(value,*sizes[key],integer=True):
            raise ValueError('기간·예산·사업장 수의 범위와 단위를 확인해 주세요.')
        if key=='scope' and (value not in SCOPES or value=='allocation' and not fields.get('catalog_mode')):
            raise ValueError('사업비가 어느 부담 범위인지 확인해 주세요.')
        if key=='decision':
            if not decision_parts(value)[0]:
                raise ValueError('최소비용 또는 우선 감축할 물질을 확인해 주세요.')
    if any(relation in fields and (amount not in fields or not isinstance(fields[relation],str) or fields[relation] not in allowed)
           for amount,(relation,allowed) in SPEND_RELATIONS.items()):
        raise ValueError('예산 상한과 최소 지출의 경계 조건을 확인하세요.')
    if 'budget_cases' in fields:
        cases=fields['budget_cases']
        if (not isinstance(cases,list) or not 2<=len(cases)<=3
                or any(not _number(amount,0,1e12,integer=True) for amount in cases)):
            raise ValueError('비교안 두 개 또는 세 개의 예산을 원 단위로 알려주세요.')
    positions={str(index) for index in range(1,len(fields.get('budget_cases',()))+1)}
    for key,value in fields.items():
        if key.startswith(CASE_PREFIX):
            _,position,slot=key.split(':',2)
            if position not in positions or not _case_value(slot,value):
                raise ValueError('비교안에 적용할 목표·기준·사업장 상한·단가를 확인해 주세요.')
            if candidate_cost_field(slot) and slot.split(':')[1] not in candidates:
                raise ValueError('단가를 적용할 비교안의 후보를 확인해 주세요.')
    if len(candidates)>MAX_ACTIONS or len(targets.keys()|averages.keys())>4 or any(
            key.startswith(('target:',AVERAGE_TARGET_PREFIX)) and key.split(':',1)[1] not in SPECIES for key in fields):
        raise ValueError(f'한 번에 후보 {MAX_ACTIONS}개와 물질별 목표 4개까지 검토할 수 있습니다.')
    if any(not _number(value,0,1e9) for value in (*targets.values(),*averages.values())):
        raise ValueError('최소 순감축 목표를 0 이상의 kg으로 알려주세요.')
    if any(not _number(value,1,1e6,integer=True) for value in floors.values()) or set(pending)-set(SECTORS):
        raise ValueError('필수 후보와 최소 수량을 확인해 주세요.')
    for row in candidates.values():
        sector,unit=row.get('sector'),row.get('unit')
        if sector not in SECTORS or unit is not None and (unit not in UNITS or SECTOR_UNITS.get(sector,unit)!=unit):
            raise ValueError(row['name']+'의 정책 종류와 실행 단위를 확인해 주세요.')
        if 'cost' in row and not _number(row['cost'],1,1e12,integer=True) or 'capacity' in row and not _number(row['capacity'],0,1e6,integer=True):
            raise ValueError(row['name']+'의 양의 원화 단가와 정수 수량 상한이 필요합니다.')
        if any(value is not None and not _number(value,-1e9,1e9) for value in row['effects'].values()):
            raise ValueError(row['name']+'의 순감축량과 단위를 확인해 주세요.')
        if row.get('effect_basis','period') not in ('period','annual') or any(s not in SPECIES or v is not None and not isinstance(v,str)
                                                                         for s,v in row['sources'].items()):
            raise ValueError('감축계수의 기간과 출처 유형을 확인해 주세요.')
    return candidates,targets,floors,pending


def update(previous,changes):
    scoped={key:value for key,value in changes.items() if key.startswith(CASE_PREFIX)}
    changes={key:value for key,value in changes.items() if key not in scoped}
    fields={**previous,**changes}
    scope_changed='scope' in changes and 'scope' in previous and changes['scope']!=previous['scope']
    if 'budget_cases' not in changes and ('budget' in changes or scope_changed and not changes.get('keep_budget')):
        fields.pop('budget_cases',None)
    if 'budget_cases' in changes or 'budget_cases' not in fields:
        fields={key:value for key,value in fields.items() if not key.startswith(CASE_PREFIX)}
    removed=set()
    if scoped:
        cases=list(fields.get('budget_cases',()))
        if not cases or {'budget_cases','scope','budget'} & changes.keys():
            raise ValueError('기존 비교안 수정과 새 예산 비교는 각각 요청해 주세요.')
        copies=[(key,value) for key,value in scoped.items() if key.endswith(':copy')]
        removals=[key for key in scoped if key.endswith(':remove')]
        if copies and removals:
            raise ValueError('복사할 안과 제외할 안을 별도 요청으로 알려주세요.')
        if copies:
            if len(copies)!=1:
                raise ValueError('한 번에 복사할 비교안을 하나만 알려주세요.')
            [(key,source)]=copies
            _,destination,_=key.split(':',2)
            if len(cases)>=3 or destination!=str(len(cases)+1) or type(source) is not int or not 1<=source<=len(cases):
                raise ValueError('복사할 기존 안과 추가할 비교안을 확인해 주세요. 최대 세 안을 비교할 수 있습니다.')
            cases.append(cases[source-1])
            prefix=f'{CASE_PREFIX}{source}:'
            fields.update({f'{CASE_PREFIX}{destination}:{name[len(prefix):]}':value
                           for name,value in previous.items() if name.startswith(prefix)})
        for key,value in scoped.items():
            _,position,slot=key.split(':',2)
            if position not in {str(index) for index in range(1,len(cases)+1)}:
                raise ValueError('수정할 비교안과 적용할 항목을 확인해 주세요.')
            if slot=='copy':
                continue
            if slot=='remove':
                if value is not True or any(other.startswith(f'{CASE_PREFIX}{position}:') and other!=key for other in scoped):
                    raise ValueError(f'{position}번 안을 제외할지, 조건을 수정할지 하나만 알려주세요.')
                removed.add(int(position))
            elif slot=='budget':
                if not _number(value,0,1e12,integer=True):
                    raise ValueError('변경 후 예산을 원 단위 정수로 알려주세요.')
                cases[int(position)-1]=int(value)
            elif value is None and slot in CASE_LIMITS:
                fields.pop(key,None)
            elif not _case_value(slot,value):
                raise ValueError('비교안에 적용할 목표·기준·사업장 상한을 확인해 주세요.')
            else:
                fields[key]=value
        fields['budget_cases']=cases
    for amount,(relation,_) in SPEND_RELATIONS.items():
        if amount in fields and (fields[amount] is None or scope_changed and amount not in changes and not changes.get('keep_budget')):
            fields.pop(amount)
        if amount not in fields or amount in changes and relation not in changes:
            fields.pop(relation,None)
    fields.pop('keep_budget',None)
    for frame,slots in (('scope',{'cost'}),('years',{'cost',*SPECIES})):
        if frame not in changes or frame not in previous or changes[frame]==previous[frame]:
            continue
        for key in tuple(fields):
            if key.startswith(CASE_PREFIX) and candidate_cost_field(key.split(':',2)[2]):
                fields.pop(key)
        candidates,_,_,_=unpack(previous)
        for name,row in candidates.items():
            for slot in slots:
                key=f'candidate:{name}:{slot}'
                if key not in changes and (slot not in SPECIES or row.get('effect_basis')!='annual'):
                    fields.pop(key,None)
                    if slot in SPECIES:
                        fields.pop(f'candidate:{name}:source_{slot}',None)
        if frame=='years':
            for key in previous:
                if key.startswith('target:') and key not in changes:
                    fields.pop(key,None)
    for key,value in changes.items():
        if key.startswith(('target:',AVERAGE_TARGET_PREFIX)):
            species=key.split(':',1)[1]
            other=(AVERAGE_TARGET_PREFIX if key.startswith('target:') else 'target:')+species
            if other not in changes:
                fields.pop(other,None)
            if value is None:
                fields.pop(key,None)
        if key.startswith('candidate:') and key.endswith(':effect_basis') and key in previous and value!=previous[key]:
            name=key.split(':')[1]
            for species in SPECIES:
                old_effect=f'candidate:{name}:{species}'
                if old_effect not in changes:
                    fields.pop(old_effect,None)
                    fields.pop(f'candidate:{name}:source_{species}',None)
        if key.startswith('candidate:') and key.rsplit(':',1)[-1] in SPECIES and previous.get(key)!=value:
            item,species=key.rsplit(':',1)
            source=f'{item}:source_{species}'
            if source not in changes:
                fields.pop(source,None)
    candidates,_,floors,_=unpack(fields)
    for name in floors:
        if row:=candidates.get(name):
            fields.pop('required:'+row['sector'],None)
    if removed:
        kept=[index for index in range(1,len(cases)+1) if index not in removed]
        if not kept:
            raise ValueError('계산에 남길 비교안을 하나 이상 알려주세요.')
        if len(kept)==1:
            return budget_case_fields(fields,kept[0])
        overrides={}
        for index,source in enumerate(kept,1):
            prefix=f'{CASE_PREFIX}{source}:'
            overrides.update({f'{CASE_PREFIX}{index}:{key[len(prefix):]}':value
                              for key,value in fields.items() if key.startswith(prefix)})
        fields={key:value for key,value in fields.items() if not key.startswith(CASE_PREFIX)}
        fields.update(overrides,budget_cases=[cases[index-1] for index in kept])
    return fields


def missing(fields,candidates,targets,floors,pending,mode):
    lines=[]
    labels={'region':'지역','years':'공통 평가 기간','scope':'예산 범위(지자체 부담·공공지원금·총사업비)','budget':'예산 금액'}
    basic=[value for field,value in labels.items() if field not in fields]
    if basic:
        lines.append('다음 값을 알려주세요. '+', '.join(basic)+'.')
    if not targets and mode not in ('max','separate'):
        lines.append('물질별 최소 감축 목표를 알려주세요. 예를 들어 “최소 NOx 2톤, PM10 1톤”이라고 적을 수 있습니다.')
    if pending or floors.keys()-candidates.keys():
        names=', '.join([*(SECTORS[key] for key in pending),*sorted(floors.keys()-candidates.keys())])
        lines.append(f'반드시 포함할 {names} 후보의 이름과 수량을 알려주세요.')
    if not candidates:
        lines.append('후보마다 이름, 단위 비용, 실행 가능 수량, 단위당 직접 감축량을 알려주세요. '
                     '예시 · 산업 A공장: 단위 비용 1억원, 최대 1곳, NOx 300kg, PM10 200kg.')
    elif set(fields.get('sectors',()))-{item['sector'] for item in candidates.values()} and not fields.get('partial_menu'):
        types=set(fields.get('sectors',()))-{item['sector'] for item in candidates.values()}
        lines.append(' · '.join(SECTORS[key] for key in sorted(types))+' 후보를 추가하거나 “입력한 후보만 비교”라고 알려주세요.')
    return lines


def _evidence_gaps(row, pollutants):
    gaps=[title for key,title in (('cost','비용'),('capacity','가능 수량'),('unit','실행 단위')) if key not in row]
    gaps.extend(s+' 계수' for s in pollutants if row['effects'].get(s) is None)
    return gaps


def assess(fields, *, common_menu=False):
    if 'budget_cases' not in fields:
        return _assess(fields,common_menu=common_menu)
    validate(fields)
    cases=fields['budget_cases']
    numbered=len(set(cases))<len(cases)
    inputs=[budget_case_fields(fields,position) for position in range(1,len(cases)+1)]
    profiles=numbered or any(key.startswith(CASE_PREFIX) and key.split(':',2)[2] not in CASE_LIMITS for key in fields)
    species=list(dict.fromkeys(s for entry in inputs for s in (
        *unpack(entry)[1],*average_targets(entry),*decision_parts(entry.get('decision',''))[1]))) if profiles else []
    # An implicit minimum-cost case still needs the same evidence checks when a
    # neighboring case introduces an explicit objective.
    if profiles:
        inputs=[{**entry,'decision':entry.get('decision','min_cost')} for entry in inputs]
    runs=[_assess(entry,common_menu=common_menu,reporting_species=species) for entry in inputs]
    plans=[]
    for position,(budget,entry,run) in enumerate(zip(cases,inputs,runs,strict=True),1):
        mode,foci=decision_parts(entry.get('decision',''))
        count={'separate':len(foci),'compare':len(foci)+1}.get(mode,1)
        limits=case_limits(fields,position)
        for plan in run['plans'][:count]:
            title=f'{position}번 안 · {budget:,}원' if numbered else f'{budget:,}원'
            plans.append({**plan,**({'case_limits':limits} if limits else {}),'budget_case':budget,'criterion':plan['label'],
                          **({'case_index':position} if numbered else {}),'label':f"{title} · {plan['label']}"})
    if profiles:
        case_profiles=[dict(budget=amount,targets=run['targets'],decision=entry['decision'],questions=run['questions'],
                            limits=case_limits(fields,index),status=run['status'],**({'case_index':index} if numbered else {}))
                       for index,(amount,entry,run) in enumerate(zip(cases,inputs,runs,strict=True),1)]
        shared={s:v for s,v in runs[0]['targets'].items() if all(run['targets'].get(s)==v for run in runs)}
        rows=runs[0]['rows']
        if any(candidate_cost_field(key.split(':',2)[2]) for key in fields if key.startswith(CASE_PREFIX)):
            for profile,run in zip(case_profiles,runs,strict=True):
                varied={name:row.get('cost') for name,row in run['rows'].items()
                        if row.get('cost')!=fields.get(f'candidate:{name}:cost')}
                if varied:
                    profile['unit_costs']=varied
            rows={name:({**row,'cost':fields[f'candidate:{name}:cost']} if f'candidate:{name}:cost' in fields
                        else {key:value for key,value in row.items() if key!='cost'}) for name,row in rows.items()}
        rows={name:{**row,'gaps':_evidence_gaps(row,species)} for name,row in rows.items()}
        return {**runs[0],'rows':rows,'targets':shared,'budget_cases':cases,'plans':plans,'case_profiles':case_profiles,
                'species':species,'questions':[f'{case["case_index"]}번 안 · {q}' if numbered else f'{case["budget"]:,}원 안 · {q}'
                                             for case in case_profiles for q in case['questions']]}
    questions=list(dict.fromkeys(question for run in runs for question in run['questions']))
    return {**runs[0],'budget_cases':cases,'plans':plans,'questions':questions}


def _assess(fields, *, common_menu=False, reporting_species=()):
    candidates,targets,floors,pending=validate(fields)
    averages=average_targets(fields)
    decision=fields.get('decision','')
    mode,foci=decision_parts(decision)
    species=list(dict.fromkeys([*targets,*averages,*foci]))
    details=dict(decision=decision,species=species) if decision else {}
    if averages:
        details.update(average_targets=averages,declared_total_targets=targets.copy())
        if years:=fields.get('years'):
            for pollutant,rate in averages.items():
                targets[pollutant]=max(targets.get(pollutant,0),rate*years)
    independent=bool(decision) and not common_menu
    if independent:
        details['plan_evidence']=True
    questions=missing(fields,candidates,{**averages,**targets},floors,pending,mode)
    if fields.get('overlap'):
        questions.insert(0,'겹치는 배출원을 후보별 감축량에서 어떻게 배분했는지 알려주세요. 성과가 서로 독립인 경우 “후보별 배출원은 서로 다릅니다”라고 확인할 수 있습니다.')
    rows={}
    for name,row in sorted(candidates.items()):
        factor=fields.get('years') if row.get('effect_basis')=='annual' else 1
        gaps=_evidence_gaps(row,species)
        rows[name]={**row,'period_factor':factor,'floor':floors.get(name,0),'gaps':gaps}
    if questions:
        return dict(rows=rows,targets=targets,plans=[],questions=questions,status='setup',**details)
    common={name:row for name,row in rows.items() if not row['gaps']}
    if not independent and (not common or floors.keys()-common.keys()):
        items=[row['name']+' '+', '.join(row['gaps']) for row in rows.values() if row['gaps'] and (not common or row['floor'])]
        return dict(rows=rows,targets=targets,plans=[],questions=[' · '.join(items)+'를 확인해 주세요.'],status='missing_evidence',**details)
    spend_min,spend_max=spend_limits(fields)
    constraints=dict(budget_krw=spend_max,minimum_spend_krw=spend_min,
                     pool_caps={'sites':int(fields['site_cap'])} if 'site_cap' in fields else {},
                     minimum_quantities={name:int(q) for name,q in floors.items()})
    plans=[]
    minimum_label='두 목표 충족 · 최소 비용' if len(targets)==2 else '모든 목표 충족 · 최소 비용'
    minimum_plan=[(minimum_label,species[0],targets,True)] if targets else []
    focus_limit=' · 최소 목표 충족' if targets else ''
    focus_plan=[(focus+' 감축 최대'+focus_limit,focus,targets,False) for focus in foci]
    requested=focus_plan+minimum_plan if mode in ('max','separate') else minimum_plan+focus_plan
    alternatives=[(s+' 감축 최대',s,{},False) for s in targets if s not in foci]
    active_count={'separate':len(foci),'compare':len(foci)+1}.get(mode,1)
    for index,(label,primary,minima,minimize_cost) in enumerate((*requested,*alternatives)):
        plan=dict(label=label,primary=primary,feasible=False)
        if decision:
            plan['applied_minima']=minima
        eligible=common
        if independent:
            needed=[s for s in species if s==primary or s in minima]
            omitted={name:gaps for name,row in rows.items() if (gaps:=_evidence_gaps(row,needed))}
            eligible={name:row for name,row in rows.items() if name not in omitted}
            blocking={name:gaps for name,gaps in omitted.items() if not eligible or name in floors}
            plan.update(eligible=list(eligible),omitted=omitted,blocking=blocking)
            if blocking:
                if index<active_count:
                    items=' · '.join(f'{name} {", ".join(gaps)}' for name,gaps in blocking.items())
                    questions.append(f'{label} 계산에 필요한 {items}를 확인해 주세요.')
                plans.append(plan)
                continue
        actions=[dict(id=name,capacity=int(row['capacity']),public_cost_krw=int(row['cost']),
                      pool='sites' if row['sector'] in SITE_SECTORS else row['sector'],
                      effects_kg={'declared':{s:None if (value:=row['effects'].get(s)) is None else value*row['period_factor']
                                               for s in (reporting_species or species)}})
                 for name,row in eligible.items()]
        if spend_min>spend_max:
            plans.append(plan)
            continue
        industry=({'industry_sites':(int(fields['industry_cap']),
                                    {name:1 for name,row in eligible.items() if row['sector']=='industrial'})}
                  if 'industry_cap' in fields else None)
        choice=solve(actions,['declared'],primary=primary,minimum_kg=minima,minimize_cost=minimize_cost,
                     resource_caps=industry,**constraints)
        plan['feasible']=choice['feasible']
        if choice['feasible']:
            quantities=dict(zip(eligible,choice['quantities'],strict=True))
            totals=choice['effects_kg']['declared']
            margins={s:None if totals[s] is None else fsum((totals[s],-v)) for s,v in targets.items()}
            meets=all(totals[s]>=v-64*ulp(max(v,abs(totals[s]))) for s,v in targets.items() if totals[s] is not None)
            plan.update(quantities=quantities,totals=totals,cost=choice['public_cost_krw'],
                        site_count=sum(q for name,q in quantities.items() if rows[name]['sector'] in SITE_SECTORS),
                        margins=margins,meets_goal=None if meets and None in margins.values() else meets)
            if industry:
                plan['industry_count']=sum(q for name,q in quantities.items() if rows[name]['sector']=='industrial')
        plans.append(plan)
    partial=any(plan['omitted'] for plan in plans) if independent else len(rows)!=len(common)
    return dict(rows=rows,targets=targets,plans=plans,questions=questions,status='partial' if partial else 'calculated',**details)
