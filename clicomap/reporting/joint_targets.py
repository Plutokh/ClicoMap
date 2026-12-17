"""Replay the first-screen portfolio choices and the evidence behind each row."""

from copy import deepcopy

from clicomap.planning.documents import fingerprint
from clicomap.planning.joint_targets import CASE_LIMITS,SCOPES,SECTORS,assess,case_limits,decision_parts


KIND='joint_targets'
TITLE='여러 감축 목표와 실행 조합'
COMMON_MENU_VERSION='joint-targets-v1'
PLAN_EVIDENCE_VERSION='joint-targets-v2'
CASE_CONDITIONS_VERSION='joint-targets-v3'
LIMITS=(
    '같은 기간과 비용 범위의 사업 후보를 비교합니다. 단위 비용은 평가기간 전체입니다. 기간 표기가 없는 감축량은 평가기간 누계이며 연간으로 표시한 값에는 기간을 곱합니다.',
    '후보의 대상과 직접 감축 효과가 독립이라고 가정합니다. 같은 배출원에 대한 중복 효과나 지역 농도·주민 건강효과는 이 계산에 합산하지 않습니다.',
    '산업·상가·공사장·농축산의 선택 수량을 사업장 수로 합산합니다. 차량·선박·도로구간 수와 별도로 계산합니다.',
    '후보별 출처를 사용자가 제시할 수 있습니다. 제출 자료의 원문과 관내 실적을 확인하기 전까지 현장 선택을 확정할 수 없습니다.',
)


def n(value):
    return '자료 미확보' if value is None else f'{value:,.8f}'.rstrip('0').rstrip('.')


def spend_check(fields,amount='비용',*,scale=1,unit='원'):
    upper='<' if fields.get('budget_relation')=='lt' else '≤'
    comparison=f"{amount} {upper} {n(fields['budget']/scale)}{unit}"
    if 'budget_min' in fields:
        lower='<' if fields.get('budget_min_relation')=='gt' else '≤'
        comparison=f"{n(fields['budget_min']/scale)}{unit} {lower} {comparison}"
    return comparison


def evidence_text(items):
    return ' · '.join(f'{name} {", ".join(gaps)}' for name,gaps in items.items())


def case_index(work,plan):
    if not plan or 'budget_case' not in plan:
        return None
    if 'case_index' in plan:
        return plan['case_index']
    return work['budget_cases'].index(plan['budget_case'])+1


def case_profile(work,position):
    profiles=work.get('case_profiles')
    return profiles[position-1] if profiles and position else None


def case_rows(work,position):
    prices=(case_profile(work,position) or {}).get('unit_costs',{})
    return {name:{**row,'cost':prices[name]} if name in prices else row for name,row in work['rows'].items()}


def case_unit_costs(work,position):
    names=dict.fromkeys(name for profile in work.get('case_profiles',()) for name in profile.get('unit_costs',{}))
    rows=case_rows(work,position)
    return {name:rows[name].get('cost') for name in names}


def unit_cost_text(name,value):
    return f'{name} 단가 '+(f'{n(value)}원' if value is not None else '자료 미확보')


def case_title(work,position):
    amount=n(work['budget_cases'][position-1])+'원'
    profile=case_profile(work,position)
    return f'{position}번 안 · {amount}' if profile and 'case_index' in profile else amount


def goal_text(targets):
    return ' · '.join(f'{species} ≥ {n(value)}kg' for species,value in targets.items()) or '감축 하한 없음'


def average_goal_conversion(work,years,species):
    rate=work.get('average_targets',{}).get(species)
    if rate is None or not years:
        return ''
    total=work.get('declared_total_targets',{}).get(species)
    conversion=f'{n(rate)}kg/년 × {n(years)}년 = {n(rate*years)}kg'
    if total is not None:
        conversion+=f' · 누적 하한 {n(total)}kg도 적용 → 최종 하한 {n(work["targets"][species])}kg'
    return conversion


def cap_text(key,value):
    return f'{CASE_LIMITS[key]} 상한 없음' if value is None else f'{CASE_LIMITS[key]} ≤ {n(value)}곳'


def plan_status(plan,work):
    if work.get('plan_evidence'):
        if plan['blocking']:
            return '자료 부족으로 계산 보류'
        if not plan['feasible']:
            return '근거가 있는 후보 범위에서 조합 없음' if plan['omitted'] else '입력 조건 내 불가'
        goal=plan['meets_goal']
        profile=case_profile(work,case_index(work,plan))
        status=('하한 없음 · 실행 조건 충족' if not (profile['targets'] if profile else work['targets']) else
                '목표 충족 여부 확인 필요' if goal is None else '모든 목표 충족' if goal else '일부 목표 미달')
        return status+' · 자료 확보 후보 기준' if plan['omitted'] else status
    if not plan['feasible']:
        return '자료 있는 후보에서 불가' if work['status']=='partial' else '입력 조건 내 불가'
    return '모든 목표 충족' if plan['meets_goal'] else '일부 목표 미달'


def _budget_case_summary(work,*,modern=False):
    cases=work['budget_cases']
    grouped={index:[] for index in range(1,len(cases)+1)}
    for plan in work['plans']:
        grouped[case_index(work,plan)].append(plan)
    scoped=any(plan.get('case_limits') for plan in work['plans'])
    profiles=work.get('case_profiles')
    mixed=profiles and any((case['targets'],case['decision'])!=(profiles[0]['targets'],profiles[0]['decision']) for case in profiles)
    unlike_costs=any(case.get('unit_costs') for case in profiles or ())
    unlike_caps=modern and len({tuple(plans[0].get('case_limits',{}).items()) if plans else ()
                               for plans in grouped.values()})>1
    lines=['각 비교안에 표시된 조건과 기준으로 계산했습니다.' if mixed or unlike_caps or unlike_costs else
           '같은 후보·기간·감축 목표로 비교안별 한도를 적용했습니다.' if scoped else
           '같은 후보·기간·감축 목표에 예산별 한도를 적용했습니다.']
    for index,plans in grouped.items():
        parts=[]
        for plan in plans:
            criterion=plan['criterion'].split(' · ')[0] if not plan['criterion'].endswith('최소 비용') else '최소 비용'
            if plan['feasible']:
                if criterion=='최소 비용':
                    effect=', '.join(f'{name} {n(value)}kg' if value is not None else f'{name} 자료 미확보'
                                     for name,value in plan['totals'].items())
                else:
                    value=plan['totals'][plan['primary']]
                    effect=n(value)+'kg' if value is not None else '자료 미확보'
                detail=f'{effect}, 지출 {n(plan["cost"])}원'
            else:
                detail=plan_status(plan,work)
            parts.append(f'{criterion} {detail}')
        label=f'{case_title(work,index)} 한도'
        if settings:=plans[0].get('case_limits') if plans else None:
            label+=' · '+' · '.join(cap_text(key,value) for key,value in settings.items())
        if profile:=case_profile(work,index):
            if mixed:
                label+=' · '+goal_text(profile['targets'])
            if unlike_costs:
                label+=' · '+' · '.join(unit_cost_text(name,value) for name,value in case_unit_costs(work,index).items())
            if not parts:
                parts.append('조건 확인 · '+' '.join(profile['questions']))
        lines.append(f'- **{label}** · '+' / '.join(parts))
    if mixed or unlike_caps or unlike_costs or len(set(cases))<len(cases):
        return '\n\n'.join(lines)
    first={plan['criterion']:plan for plan in work['plans'] if plan['budget_case']==cases[0] and plan['feasible']}
    differences=[]
    for plan in work['plans']:
        if plan['budget_case']!=cases[-1] or not plan['feasible'] or plan['criterion'] not in first:
            continue
        before=first[plan['criterion']]
        if plan['criterion'].endswith('최소 비용'):
            differences.append(f'최소 비용 {plan["cost"]-before["cost"]:+,}원')
        else:
            species=plan['primary']
            delta=plan['totals'][species]-before['totals'][species]
            differences.append(f'{species} 최대 감축 {"+" if delta>0 else ""}{n(delta)}kg')
    if differences:
        lines.append(f'{n(cases[0])}원 → {n(cases[-1])}원 · '+' · '.join(differences))
    return '\n\n'.join(lines)


def summary(fields,work,*,modern=False):
    if not work['plans']:
        return '비교할 감축 목표와 후보 자료를 확인하고 있습니다.'
    if work.get('budget_cases'):
        return _budget_case_summary(work,modern=modern)
    plan=work['plans'][0]
    decision=fields.get('decision','')
    mode,foci=decision_parts(decision)
    count={'separate':len(foci),'compare':len(foci)+1}.get(mode,1)
    requested=work['plans'][:count]
    if work.get('plan_evidence') and any(choice['omitted'] for choice in requested):
        lines=[]
        for choice in requested:
            species=choice['primary']
            detail=plan_status(choice,work)
            if choice['feasible']:
                amount=f"{n(choice['totals'][species])}kg · {SCOPES[fields['scope']]} {n(choice['cost'])}원"
                detail=f'{amount} · {detail}'
            if items:=choice['blocking'] or choice['omitted']:
                detail+=f' ({evidence_text(items)})'
            lines.append(f"- {choice['label']} · {detail}")
        return '\n\n'.join(lines)
    if mode=='separate' or len(foci)>1:
        lines=['같은 예산과 실행 조건으로 요청하신 조합을 각각 계산했습니다.']
        for choice in requested:
            species=choice['primary']
            detail=(f"{n(choice['totals'][species])}kg · {SCOPES[fields['scope']]} {n(choice['cost'])}원"
                    if choice['feasible'] else plan_status(choice,work))
            lines.append(f"- {choice['label']} · **{detail}**")
        unchecked=[row['name'] for row in work['rows'].values() if row['gaps']]
        if unchecked:
            lines.append('모든 비교안에 공통으로 필요한 계수를 갖춘 후보를 사용했습니다. '
                         +', '.join(unchecked)+'의 자료를 확인하면 다시 비교할 수 있습니다.')
        return '\n\n'.join(lines)
    if decision.startswith('max:') and plan['feasible']:
        species=plan['primary']
        text=(f"{plan['label']} 기준으로 **{n(plan['totals'][species])}kg**을 감축하는 조합입니다. "
              f"{SCOPES[fields['scope']]} {n(plan['cost'])}원.")
    elif not plan['feasible']:
        text='자료가 갖춰진 후보 중 동시에 목표를 충족하는 조합을 찾지 못했습니다.'
        maxima=[(p['primary'],p['totals'][p['primary']]) for p in work['plans'][1:] if p['feasible']]
        short=[f'{s} 최대 {n(value)}kg / 목표 {n(work["targets"][s])}kg'
               for s,value in maxima if s in work['targets'] and value<work['targets'][s]]
        if short:
            text+=' · '.join([' 제약을 적용한 결과',*short])+'.'
        elif maxima:
            text+=' 각 물질의 개별 최대안과 전체 목표 판정을 표에서 비교할 수 있습니다.'
    else:
        targets=' · '.join(f'{key} {n(value)}kg' for key,value in plan['totals'].items())
        text=f"모든 목표를 충족하는 최소비용은 **{n(plan['cost'])}원**입니다. {SCOPES[fields['scope']]} 기준 · {targets}."
    if decision.startswith('compare:'):
        focus=work['plans'][1]
        if focus['feasible']:
            text+=f" {focus['label']}안은 **{n(focus['totals'][focus['primary']])}kg**, {n(focus['cost'])}원입니다."
        else:
            text+=f" {focus['label']} 조건에도 실행 가능한 조합을 찾지 못했습니다."
    unchecked=[row['name'] for row in work['rows'].values() if row['gaps']]
    if unchecked:
        text+=' '+', '.join(unchecked)+'은 입력 자료를 확인하면 다시 비교할 수 있습니다.'
    return text


def effect_source(row,species):
    if row['effects'].get(species) is None:
        return '자료 미확보'
    source=row['sources'].get(species)
    return f'{source} · 사용자 제시, 원문 미검증' if source else '사용자 가정'


def build(fields,question,*,work=None,version=None):
    if fields.get('catalog_mode'):
        from .catalog_allocation import build as allocate
        return allocate(fields,question,version=version)
    if work is None:
        work=assess(fields,common_menu=version==COMMON_MENU_VERSION)
    if version is None and (work.get('case_profiles') or any(plan.get('case_limits') for plan in work['plans'])):
        version=CASE_CONDITIONS_VERSION
    version=version or (PLAN_EVIDENCE_VERSION if work.get('plan_evidence') else COMMON_MENU_VERSION)
    species=work.get('species',work['targets'])
    evidence=[]
    for name,row in work['rows'].items():
        period='연간' if row.get('effect_basis')=='annual' else '평가기간 누계'
        evidence.append({'후보':name,'부문':SECTORS[row['sector']], '단위 비용(원)':row.get('cost'),
                         '가능 수량':row.get('capacity'),'단위':row.get('unit'),'감축 기간':period,
                         **{s+'(kg)':row['effects'].get(s) for s in species},
                         **{s+' 근거':effect_source(row,s) for s in species},
                         '자료 상태':', '.join(row['gaps']) if row['gaps'] else '계산에 사용'})
    choices,allocations,metrics=[],[],[]
    compare_limits=any(plan.get('case_limits') for plan in work['plans'])
    budget_label={'lt':'예산 상한 · 미만','le':'예산 상한 · 이하'}.get(fields.get('budget_relation'),'예산')
    spend_label='최소 지출 · 초과' if fields.get('budget_min_relation')=='gt' else '최소 지출 · 이상'
    bases=(('평가 지역','region_name',''),('평가 기간','years','년'),('비용 범위','scope',''),
           (budget_label,'budget','원'),(spend_label,'budget_min','원'),('사업장 수 상한','site_cap','곳'),
           ('산업시설 수 상한','industry_cap','곳'))
    inputs=[dict(label=label,value=SCOPES.get(fields[key],fields[key]) if key=='scope' else fields[key],unit=unit,
                 basis='사용자 입력',source='대화') for label,key,unit in bases
            if key in fields and not (key=='budget' and work.get('budget_cases'))]
    inputs.extend(dict(label=f'예산 한도 {index}',value=amount,unit='원',basis='사용자 입력',source='대화')
                  for index,amount in enumerate(work.get('budget_cases',()),1))
    for index,_ in enumerate(work.get('budget_cases',()),1):
        inputs.extend(dict(label=f'{index}번 안 · {CASE_LIMITS[key]} 상한',value=value if value is not None else '상한 없음',
                           unit='곳' if value is not None else '',basis='사용자 입력',source='대화')
                      for key,value in case_limits(fields,index).items())
        if profile:=case_profile(work,index):
            inputs.append(dict(label=f'{index}번 안 · 감축 하한',value=goal_text(profile['targets']),unit='',basis='적용 조건',source='대화'))
            inputs.extend(dict(label=f'{index}번 안 · {name} 단가',value=value,unit='원',basis='비교안 적용 단가',source='계산 조건')
                          for name,value in case_unit_costs(work,index).items())
    averages=work.get('average_targets',{})
    years=fields.get('years')
    inputs.extend(dict(label=s+' 최소 목표',value=value,unit='kg',
                       basis='연평균 기준 기간 환산' if s in averages else '사용자 입력',source='대화')
                  for s,value in work['targets'].items())
    inputs.extend(dict(label=s+' 연평균 최소 목표',value=rate,unit='kg/년',basis='사용자 입력',source='대화')
                  for s,rate in averages.items())
    if fields.get('decision') and work['plans'] and not work.get('case_profiles'):
        mode,foci=decision_parts(fields['decision'])
        first=work['plans'][0]
        criteria=' · '.join(foci)+' 각각 최대 감축' if mode=='separate' else first.get('criterion',first['label'])
        inputs.append(dict(label='우선 비교 기준',value=criteria,unit='',basis='사용자 입력',source='대화'))
    for name,row in work['rows'].items():
        for pollutant in species:
            inputs.append(dict(label=f'{name} {pollutant} 계수',value=row['effects'].get(pollutant),unit='kg/'+row.get('unit','단위'),
                               basis='연간' if row.get('effect_basis')=='annual' else '기간 누계',source=effect_source(row,pollutant)))
    for plan in work['plans']:
        name=plan['label']
        budget_cell={'예산 한도(원)':plan['budget_case']} if 'budget_case' in plan else {}
        if 'case_index' in plan:
            budget_cell={'비교안':f"{plan['case_index']}번 안",**budget_cell}
        criterion=plan.get('criterion',name)
        active=[f"{item} {count}{work['rows'][item]['unit']}" for item,count in plan.get('quantities',{}).items() if count]
        choices.append({**budget_cell,'비교 기준':criterion,'판정':plan_status(plan,work),'비용(원)':plan.get('cost'),
                        **{s+'(kg)':plan.get('totals',{}).get(s) for s in species},
                        '사업장(곳)':plan.get('site_count'),'실행 조합':' · '.join(active) or ('추가 실행 없음' if plan['feasible'] else '해당 없음')})
        if averages and years:
            choices[-1].update({s+' 연평균(kg/년)': value/years if value is not None else None
                                for s in averages for value in (plan.get('totals',{}).get(s),)})
        if work.get('plan_evidence'):
            choices[-1]['자료 범위']=evidence_text(plan['blocking'] or plan['omitted']) or '모든 후보 검토'
        if compare_limits:
            choices[-1]['비교안별 상한']=' · '.join(cap_text(key,value) for key,value in plan.get('case_limits',{}).items()) or '공통 조건 적용'
        if profile:=case_profile(work,case_index(work,plan)):
            choices[-1]['적용 감축 하한']=goal_text(profile['targets'])
        if not plan['feasible']:
            continue
        rows=case_rows(work,case_index(work,plan))
        for item,count in plan['quantities'].items():
            row=rows[item]
            effects={s+'(kg)':count*value*row['period_factor'] if (value:=row['effects'].get(s)) is not None
                     else None if count else 0
                     for s in species}
            allocations.append({**budget_cell,'비교 기준':criterion,'후보':item,'선택 물량':count,
                                '비용(원)':count*row['cost'] if count or row.get('cost') is not None else 0,
                                **effects,
                                '필수 물량':row['floor']})
        metrics.append(dict(label=name+' 비용',value=plan['cost'],unit='원',basis=SCOPES[fields['scope']]))
        metrics.extend(dict(label=name+' '+s,value=value,unit='kg',
                            basis='선택 사업의 계수 미확보' if value is None else '입력 계수에 따른 기간 누계')
                       for s,value in plan['totals'].items())
    title='예산별 감축 목표와 실행 조합' if work.get('budget_cases') else TITLE
    message=summary(fields,work,modern=version==CASE_CONDITIONS_VERSION)
    if averages and years:
        message+='\n\n연평균 목표 · '+' · '.join(f'{s} {average_goal_conversion(work,years,s)}' for s in averages)
    result=dict(kind=KIND,title=title,summary=message,metrics=metrics,inputs=inputs,rows=[],
                tables={'목표별 실행 조합':choices,'후보별 비용과 감축 기여':allocations,'후보 계수와 출처':evidence},
                limitations=list(LIMITS),document=dict(version=version,work=work),
                adapter_request=dict(fields=deepcopy(fields),question=question))
    result['seal']=fingerprint(result)
    return result


def validate_result(result):
    request=result['adapter_request']
    version=result['document']['version']
    if request['fields'].get('catalog_mode'):
        if result!=build(request['fields'],request['question'],version=version):
            raise ValueError('사업별 배분과 계산 기록이 일치하지 않습니다.')
        return
    if version not in (COMMON_MENU_VERSION,PLAN_EVIDENCE_VERSION,CASE_CONDITIONS_VERSION) or result!=build(request['fields'],request['question'],version=version):
        raise ValueError('복합 목표의 조건과 저장된 실행 조합이 일치하지 않습니다.')
