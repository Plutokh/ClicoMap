"""Purpose-aware projection of a validated review; never a second calculator.

The caller validates the sealed review once. This module only reads stored
effects/constraints and converts display units; it never optimizes or reranks.
"""
from copy import deepcopy
import json
from urllib.parse import urlsplit

from clicomap.scenarios.emission_inventory import SPECIES
from .result_purpose import resolve
from .policy_portfolio import number

STATUS_LABELS={'pass':'충족 · 조건 내','fail':'미충족','unknown':'근거 확인 필요','not_set':'미설정',
    'effect_only':'효과 산정 · 비용 미확인',
    'reduction':'조건부 감축','increase':'조건부 증가','mixed':'경우별 부호 다름','no_change':'변화 없음',
    'partial':'일부만 산정 · 전체 미평가'}
LABELS=dict(id='대안 ID',label='대안',name='실행 계획',kind='구성',quantity_text='실행량',
    quantity_basis='물량의 의미',cost_krw='계획 지출 (원)',cost_label='비용 범위',cost_kind='비용 관점',
    net_present_cost_krw='순현재비용 (원)',remaining_budget_krw='예산 잔액·초과 (원)',status='판정',
    unit_cost_krw_per_tonne='조건부 순감축1t당 비용 (원/t)',unit_cost_basis='원/t 비용 범위',
    plan='대안',pollutant='물질',minimum_tonnes='최소 경우 순감축 (t)',maximum_tonnes='최대 경우 순감축 (t)',
    known_component_min_kg='알려진 구성 최소 (kg)',known_component_max_kg='알려진 구성 최대 (kg)',
    known_actions='산정한 정책',unknown_actions='추가 근거가 필요한 정책',basis='근거·범위',
    constraint='제약',required='기준',calculated='계산값',unit='단위',note='설명',
    year='연도',active_days='설치 준비 후 일수',vehicle_km='대당 주행거리 (km)',reference_gas_m3='대당 기준 가스량 (m³)',
    label_input='입력 항목',value='값',source='출처',stage='평가 단계',reason='이유',field='사용하지 않은 항목',
    case_id='명시한 경우',reference_kg='기준 배출 (kg/대)',scenario_kg='대안 배출 (kg/대)',reduction_kg='순감축 (kg/대)',
    weighted_ef_g_km='기초 배출계수 (g/km)',device_fraction='장치 시험기준 비율',factor_id='공개 계수 ID',
    reference_ef_kg_1000m3='기준 계수 (kg/1000m³)',scenario_ef_kg_1000m3='대안 계수 (kg/1000m³)',source_id='근거 ID',locator='원문 위치')
LABELS.update(policy='정책 ID',quantity='지정 실행량 (대)',public_cost_krw='정책별 공공지원예약액 (원)',
    source_boundary='공개자료 적용 경계',accounting_basis='산술 귀속 경계',scenario_effects_kg='명시한 경우별 지정량 순감축 (kg)',
    physical_effect_validated='현장 효과 검증',assessed_species='효과를 연결한 물질',increases='조건부 증가 물질')


def _status(p):
    if p.get('constraint_status') in ('pass','fail','unknown','not_set'):return p['constraint_status']
    if p.get('status') in ('pass','fail','unknown','not_set'):return p['status']
    v=p.get('feasible')
    return 'pass' if v is True else 'fail' if v is False else 'unknown'


def _money(value):return '한도 미설정' if value is None else number(value/10000)+'만원'


def _range(low,high):
    if low is None:return '효과 근거 필요'
    return number(low)+'t' if low==high else number(low)+'–'+number(high)+'t'


def _period(r,execution):
    if not r.get('start'):return '기간 확인 필요'
    if execution:
        from clicomap.planning.portfolio_units import window
    else:
        from clicomap.planning.integrated_policy import window
    start,end=window(r)
    return start.isoformat()+' – '+end.isoformat()


def _source_links(doc):
    raw=doc.get('source_snapshot',{}).get('catalog',{}).get('sources',[]);out=[]
    for source in raw:
        url=source.get('url','')
        if not isinstance(url,str):continue
        parts=urlsplit(url)
        if parts.scheme in ('http','https') and parts.netloc and not parts.username and not parts.password:
            out.append({k:deepcopy(source.get(k,'')) for k in ('id','title','url','sha256')})
    return out


def _comparison_explanations(doc,purpose,plans):
    """Explain recorded decisions and differences, without selecting any winner."""
    if purpose['purpose'] not in ('comparison','budget'):return []
    if doc.get('kind')=='fixed_policy_effects':
        return ['지정한 실행량의 조건부 효과를 검토하는 기록입니다. 이 실행안을 다른 정책보다 우선하는 추천 순위로 해석하지 않습니다.']
    if doc.get('kind')!='municipal_policy_portfolio':return []
    r=doc['request'];species=doc.get('primary_pollutant');focus_id=purpose['focus_id']
    if r.get('goal')=='tradeoffs':
        return ['NOx와 직접 PM2.5의 대표 대안을 함께 기록했습니다. 물질 간 우선순위·가중치를 정하지 않아 종합 우승안을 선택하지 않습니다.']
    focus=next((p for p in doc['candidates'] if p['id']==focus_id),None)
    if focus is None:return ['현재 계산 기록에 조건을 충족하는 우선 검토안이 없습니다. 예산·물질별 목표와 효과 근거 판정을 먼저 확인하세요.']
    if r.get('mode')=='min_cost':
        out=['계산 목적은 입력한 물질별 최소 순감축 목표를 충족하면서 공공지원 예약액을 최소화하는 것입니다. 목표 달성과 비용을 함께 확인하세요.']
    else:
        out=['계산 목적은 입력 예산·물량·물질별 제약 안에서 '+str(species)+'의 최소 경우 순감축량을 최대화하는 것입니다. 원/t 비용효율 순위는 별도로 해석해야 합니다.']
    labels={p['id']:p['label'] for p in plans};seen={tuple(focus['quantities'])}
    low=focus['minimum_reductions'].get(species)
    for other in doc['candidates']:
        quantities=tuple(other['quantities'])
        if quantities in seen or not any(quantities) or other.get('feasible') is not True:continue
        seen.add(quantities);value=other['minimum_reductions'].get(species)
        if low is None or value is None:
            out.append(labels[other['id']]+'은 '+str(species)+' 전체 효과의 근거가 부족해 같은 물질의 감축량 차이를 제시하지 않습니다.');continue
        change=low-value;cost=focus['public_cost_krw']-other['public_cost_krw']
        effect_text='같고' if change==0 else number(abs(change))+'t 더 '+('크고' if change>0 else '작고')
        cost_text='같습니다' if cost==0 else number(abs(cost)/10000)+'만원 더 '+('큽니다' if cost>0 else '작습니다')
        out.append('기록된 '+labels[other['id']]+' 대비 우선 검토안의 '+str(species)+' 최소 경우 순감축량은 '+effect_text+', 공공지원 예약액은 '+cost_text+'.')
    if len(out)>1:out.append('이 차이는 보존된 후보의 조건부 산정값 비교입니다. 현장 인과효과·건강편익·사회적 B/C 우위를 판정하지 않습니다.')
    return out


def _contributions(doc,fixed):
    """Project native exact-quantity accounting without multiplying unit effects."""
    policies=deepcopy(doc.get('policy_contributions',[])) if fixed else []
    rows=[]
    for policy in policies:
        for species in SPECIES:
            low=policy['minimum_reductions'].get(species);high=policy['maximum_reductions'].get(species)
            status='unknown' if low is None else 'mixed' if low<0<high else 'increase' if low<0 else 'no_change' if low==high==0 else 'reduction'
            rows.append(dict(policy=policy['policy'],name=policy['name'],quantity=policy['quantity'],pollutant=species,
                minimum_tonnes=low,maximum_tonnes=high,status=status,
                scenario_effects_kg={case:deepcopy(values.get(species)) for case,values in policy['scenario_effects_kg'].items()},
                basis=policy['accounting_basis'],source_boundary=deepcopy(policy['source_boundary']),
                physical_effect_validated=policy['physical_effect_validated']))
    return policies,rows


def _target_rows(doc,plans,execution):
    r=doc['request'];out=[]
    def add(p,key,status,required=None,calculated=None,unit='',note=''):
        out.append(dict(plan_id=p['id'],plan=p['label'],constraint=key,status=status,
            required=required,calculated=calculated,unit=unit,note=note))
    originals={p['id']:p for p in doc['candidates']}
    for p in plans:
        native=originals[p['id']];fixed=native.get('constraint_statuses')
        if fixed:
            b=fixed['budget'];add(p,'예산',b['status'],b['limit_krw'],b['calculated_krw'],'원','공공지원 예약액 기준')
            for row in fixed['quantity']['items']:add(p,'물량 · '+row['policy'],row['status'],row['maximum'],row['requested'],'대','상한 미설정은 실제 가용물량 확인과 별도')
            m=fixed['mix'];add(p,'동시 실행',m['status'],'허용' if m['allowed'] else '단일 정책만',m['active_policies'],'정책 수')
            for species,row in fixed['species']['items'].items():add(p,species+' 최소 순감축',row['status'],row['minimum_tonnes'],row['calculated_minimum_tonnes'],'t')
            if not fixed['species']['items']:add(p,'물질별 최소 목표','not_set',note='목표가 없으면 효과를 계산하되 달성 판정은 추가하지 않습니다.')
        elif execution:
            budget=r.get('budget_krw');remaining=native.get('remaining_budget_krw')
            add(p,'예산','not_set' if budget is None else 'unknown' if remaining is None else 'pass' if remaining>=0 else 'fail',budget,native['public_cost_krw'],'원','공공지원 예약액 기준')
            for species,value in r.get('minimum_tonnes',{}).items():
                effect=native['minimum_reductions'].get(species)
                status='unknown' if effect is None else 'pass' if native.get('feasible') is True else 'pass' if effect>=value else 'fail'
                add(p,species+' 최소 순감축',status,value,effect,'t')
            if not r.get('minimum_tonnes'):add(p,'물질별 최소 목표','not_set')
        else:
            add(p,'예산',native.get('budget_status','unknown'),None if r.get('budget_million') is None else r['budget_million']*1e6,p['cost_krw'],'원','총지출 기준 · 순현재비용과 별도')
            statuses=native.get('target_status','not_set')
            thresholds=r.get('minimum_tonnes_by_pollutant') or ({'NOx':r['minimum_tonnes']} if r.get('minimum_tonnes') is not None else {})
            if isinstance(statuses,dict):
                for species,status in statuses.items():add(p,species+' 최소 순감축',status,thresholds.get(species),native.get('reductions',{}).get(species),'t')
                if not statuses:add(p,'물질별 최소 목표','not_set')
            else:add(p,'NOx 최소 순감축',statuses,r.get('minimum_tonnes'),native.get('reduction_tonnes'),'t')
    return out


def build(review):
    result=review['result'];doc=result['document'];r=doc['request'];purpose=resolve(result)
    fixed=doc.get('kind')=='fixed_policy_effects';execution=fixed or doc.get('kind')=='municipal_policy_portfolio'
    history=deepcopy(review['observations']);focus_id=purpose['focus_id'];primary=doc.get('primary_pollutant','NOx')
    actions=doc.get('unit_response',{}).get('actions',[]);names={a['id']:a['name'] for a in actions}
    plans=[];effects=[];matrix=[{'물질':s} for s in SPECIES]
    for index,p in enumerate(doc['candidates'],1):
        kind=p.get('kind','candidate');focused=p['id']==focus_id
        uptake=doc.get('uptake_comparison',{})
        label=('당초 보일러 계획' if p['id']==uptake.get('planned_id') else '확인 실행안' if p['id']==uptake.get('execution_id')
            else '지정 계획' if fixed and p['id']==doc.get('requested_plan_id') else '기준안' if kind=='baseline' or p['id']=='baseline'
            else ('우선 · ' if focused else '')+{'single':'단일','combination':'복합'}.get(kind,p.get('name','후보'))+f' {index}')
        quantities=deepcopy(p.get('quantities'));cost=p.get('public_cost_krw') if execution else None if p.get('gross_cost_million') is None else p['gross_cost_million']*1e6
        npc=None if execution or p.get('net_present_cost_million') is None else p['net_present_cost_million']*1e6
        unit_cost=(p.get('conditional_public_cost_per_tonne',{}).get(primary) if execution else
            None if p.get('primary_unit_cost_million_per_tonne',p.get('unit_cost_million_per_tonne')) is None else p.get('primary_unit_cost_million_per_tonne',p.get('unit_cost_million_per_tonne'))*1e6)
        budget=r.get('budget_krw') if execution else None if r.get('budget_million') is None else r['budget_million']*1e6
        remaining=p.get('remaining_budget_krw') if execution else None if budget is None or cost is None else budget-cost
        quantity_text='실행량 미연결'
        if quantities is not None:quantity_text=' / '.join(('버스' if i==0 else '보일러')+str(n)+'대' for i,n in enumerate(quantities))
        explicit_schedule=r.get('schedule_version')=='explicit_active_dates_v1'
        scheduled=next((x for x in r.get('candidates',[]) if x['id']==p['id']),{}) if explicit_schedule else {}
        if scheduled:quantity_text=str(scheduled['active_days'])+'일 시행'
        row=dict(id=p['id'],label=label,name=p.get('name',label),kind=kind,quantities=quantities,quantity_text=quantity_text,
            quantity_basis='지정 실행량 · 최적화로 변경하지 않음' if fixed else '최적화 선택량 · 입력 물량은 상한' if execution else '부문 순감축 가정 · 설치 대수와 다름',
            cost_krw=cost,cost_kind='public_support_reserve' if execution else 'gross_spend',
            cost_label='공공지원예약액' if execution else '총지출',net_present_cost_krw=npc,remaining_budget_krw=remaining,
            unit_cost_krw_per_tonne=unit_cost,unit_cost_basis='공공지원 예약액 / 명시한 경우 최소 순감축량' if execution else '입력 순현재비용 / 대표물질 조건부 순감축량',
            status='effect_only' if explicit_schedule and cost is None and p['id']!='baseline' and _status(p)=='pass' else _status(p),focused=focused,requested=fixed and p['id']==doc.get('requested_plan_id'))
        plans.append(row)
        for s,m in zip(SPECIES,matrix):
            low=p.get('minimum_reductions',{}).get(s) if execution else p.get('reductions',{}).get(s,p.get('reduction_tonnes') if s=='NOx' else None)
            high=p.get('maximum_reductions',{}).get(s) if execution else low
            part=p.get('component_evidence',{}).get(s,{})
            known=part.get('known_actions',[]);unknown=part.get('unknown_actions',[]);values=list(part.get('known_by_case_kg',{}).values())
            status=('partial' if known else 'unknown') if low is None else 'mixed' if low<0<high else 'increase' if low<0 else 'no_change' if low==high==0 else 'reduction'
            effects.append(dict(plan_id=p['id'],plan=label,pollutant=s,minimum_tonnes=low,maximum_tonnes=high,status=status,
                known_component_min_kg=min(values) if known and values else None,known_component_max_kg=max(values) if known and values else None,
                known_actions=[names.get(k,k) for k in known],unknown_actions=[names.get(k,k) for k in unknown],
                basis='명시한 경우의 범위 · 통계적 신뢰구간 아님' if execution else '명시 입력 가정의 단일 계산값 · 신뢰구간 아님'))
            m[label]=('전체 미평가 · 부분 근거 있음' if status=='partial' else '효과 근거 필요') if low is None else ('↑ ' if status=='increase' else '경우별 증감 ' if status=='mixed' else '↓ ' if status=='reduction' else '변화 없음 ')+_range(low,high)
    focus=next((p for p in plans if p['id']==focus_id),None)
    focus_native=next((p for p in doc['candidates'] if p['id']==focus_id),None)
    notices=[]
    if fixed:notices.append('지정 실행량의 효과 계산입니다. 예산·상한을 넘거나 물질 근거가 부족해도 다른 실행량으로 바꾸지 않습니다.')
    if focus and focus['status']=='fail':notices.append('현재 계획은 입력 제약 중 미충족 항목이 있습니다. 아래 제약 판정을 확인하세요.')
    if focus and focus['status']=='unknown':notices.append('입력한 제약 중 근거가 부족해 판정할 수 없는 항목이 있습니다. 미충족과 구분합니다.')
    if any(e['status']=='partial' for e in effects):notices.append('알려진 구성의 부분 효과는 전체 효과나 하한이 아니며 목표 달성에 사용하지 않습니다.')
    if any(e['status'] in ('increase','mixed') for e in effects):notices.append('증가하는 물질 또는 경우별 부호가 달라지는 효과가 있습니다. 감축량만 선택해 보지 않습니다.')
    if purpose['purpose']=='comparison' and not focus:notices.append('효과별 대표 대안입니다. 현재 기록에서 한 안을 종합 최적으로 선택하지 않습니다.')
    explanations=_comparison_explanations(doc,purpose,plans)
    notices.extend(explanations)
    contributions,contribution_effects=_contributions(doc,fixed)
    if contributions:
        notices.append('정책별 지정 실행량의 직접 배출 산술 귀속을 별도 원장으로 제공합니다. 구성별 값은 전체 계획에 이미 포함되며, 물질별 톤수나 전체 값에 다시 더하지 않습니다.')
    if fixed:headline=focus['name'] if focus else '지정한 실행 계획 확인'
    elif focus:headline=focus['name']
    else:headline='효과별 대안을 확인하세요' if r.get('goal')=='tradeoffs' else '조건과 근거를 보완해 비교하세요'
    summary=result.get('summary') or purpose['lead_note']
    tables={}
    if execution:
        u=doc['unit_response']
        tables['연도별 대당 활동량']=deepcopy(u['yearly_unit_activity'])
        if not fixed or r['bus_quantity']>0:tables['차량 물질별 대당 산정']=deepcopy(u['bus_detail'])
        if not fixed or r['boiler_quantity']>0:tables['보일러 물질별 대당 산정']=deepcopy(u['boiler_detail'])
        from .portfolio_evidence import cost_components,diagnostics
        tables['지원·자부담·유지관리의 비용 경계']=cost_components(doc)
        gaps=diagnostics(doc)
        if fixed:gaps[0]['현재근거']='지정 실행 대수 · 관내 적격 보유·시공 상한은 별도 확인' if r['bus_capacity'] is None or r['boiler_capacity'] is None else '사용자가 제시한 상한 · 현장 적합성 검증 전'
        tables['추가 필요한 자료와 결과 영향']=gaps
        if doc.get('unused_inputs'):tables['실행량0대로 효과에 사용하지 않은 입력']=deepcopy(doc['unused_inputs'])
        partial=[{k:deepcopy(e[k]) for k in ('plan','pollutant','known_component_min_kg','known_component_max_kg','known_actions','unknown_actions')} for e in effects if e['status']=='partial']
        if partial:tables['일부만 알려진 구성요소 · 전체 효과 아님']=partial
    else:
        tables['상세 활동·물리계수 연결 범위']=[dict(현재상태='이전 부문 목표 비교에는 실행 대수·차량 속도·기기 연료량의 상세 계산이 연결되지 않았습니다.',근거=doc.get('cost_basis','입력한 감축·비용 가정'))]
    versions=doc.get('versions',{})
    if versions:tables['보존한 자료 버전']=[dict(항목=k,값=json.dumps(v,ensure_ascii=False,sort_keys=True) if isinstance(v,(dict,list)) else v) for k,v in sorted(versions.items())]
    target_rows=_target_rows(doc,plans,execution)
    current_effects=[e for e in effects if e['plan_id']==focus_id]
    known_count=sum(e['minimum_tonnes'] is not None for e in current_effects)
    effect=next((e for e in current_effects if e['pollutant']==primary),None)
    amount='대안별 확인' if not focus else _money(focus['cost_krw']) if focus['cost_krw'] is not None else '비용 근거 필요'
    remaining='한도 미설정' if budget is None else '대안별 확인' if not focus or focus['remaining_budget_krw'] is None else _money(abs(focus['remaining_budget_krw']))
    remaining_label='예산 초과' if focus and focus['remaining_budget_krw'] is not None and focus['remaining_budget_krw']<0 else '예산 잔액'
    quantity=focus['quantity_text'] if focus else '대안별 확인'
    days=sum(m.get('valid_days',0) for m in history.get('monthly',[]));expected=sum(m.get('expected_days',0) for m in history.get('monthly',[]))
    source_links=_source_links(doc);goal_note='NOx·직접 PM2.5 절충' if r.get('goal')=='tradeoffs' else primary+' 조건부 순감축'
    if r.get('mode')=='min_cost':goal_note='입력 목표의 최소 공공지원 예약액'
    elif r.get('objective')=='min_cost':goal_note='입력 순현재비용 최소'
    elif r.get('objective')=='min_unit_cost':goal_note='조건부 순감축1t당 순현재비용'
    target_cost=['계획 지원예약액' if execution else '총지출',amount,'최소비용 여부는 원래 계산 목적에 따름']
    if not execution and r.get('objective')=='min_cost':
        target_cost=['비교 기준 순현재비용',_money(focus['net_present_cost_krw']) if focus and focus['net_present_cost_krw'] is not None else '비용 근거 필요','총지출 예산과 별도 · 사회적 순편익 아님']
    elif not execution and r.get('objective')=='min_unit_cost':
        target_cost=['조건부 순감축1t당 순현재비용',_money(focus['unit_cost_krw_per_tonne'])+'/t' if focus and focus['unit_cost_krw_per_tonne'] is not None else '비용 근거 필요','명시한 감축 가정의 비용 비율 · 건강편익 아님']
    tiles={
        'budget':[['예산 한도',_money(budget),'공공지원 합계' if execution else '입력 총지출 기준'],
            ['공공지원예약액' if execution else '총지출',amount,'실제 전체 비용·사회적 B/C와 구분'],
            [remaining_label,remaining,'예산 한도가 있을 때의 차액'],['실행량',quantity,'지정량' if fixed else '입력 제약 안의 선택량' if execution else '설치 대수 미연결']],
        'effects':[['평가할 실행량',quantity,'지정량을 보존' if fixed else '기록에 계산된 후보'],
            ['전체 물질 효과' if r.get('goal') in ('all','tradeoffs') else primary+' 조건부 순감축','추가 실행 없음 · 순변화0' if focus and focus['quantities'] is not None and not any(focus['quantities']) else str(known_count)+' /9물질' if r.get('goal') in ('all','tradeoffs') and focus else _range(effect['minimum_tonnes'],effect['maximum_tonnes']) if effect else '대안별 확인','명시한 경우 범위 · 통계적 신뢰구간 아님'],
            ['물질별 근거','추가 실행 없음' if focus and focus['quantities'] is not None and not any(focus['quantities']) else str(known_count)+' /9물질' if focus else '대안별 확인','산정 항목 수 · 신뢰도 점수 아님'],
            ['효과의 범위','조건부 계산','현장 인과효과 검증과 구분']],
        'target':[['현재 제약 판정',STATUS_LABELS.get(focus['status'],'대안별 확인') if focus else '대안별 확인','미평가 제약은 근거 확인 필요'],
            target_cost,
            ['물질별 최소 목표',str(len({x['constraint'] for x in target_rows if x['status']!='not_set' and '순감축' in x['constraint'] and (not focus or x['plan_id']==focus_id)}))+'개','지정한 물질별 목표만 판정'],
            [remaining_label,remaining,'예산 한도가 없으면 판정하지 않음']],
        'comparison':[['비교 대안',str(len(plans))+'개','추가 실행 없는 기준안 포함 여부는 표 확인'],['비교 기준',goal_note,'물질별 톤수 합산 없음'],
            ['물질별 근거','대안별 확인','부분 산정·미평가와 증가를 함께 표시'],['예산 한도',_money(budget),'비용 범위를 같게 맞춰 비교']],
        'evidence':[['효과 검증','조건부 계산','현장 인과효과 검증과 구분'],['과거 관측',f'{days:,} / {expected:,}일' if history.get('available') else '자료 확인 필요','결측 보간·인과효과 환산 없음'],
            ['공개 원문 출처',str(len(source_links))+'개','보존한 URL·해시; 자료 버전은 별도 표'],['입력·자료·가정',str(len(result.get('inputs',[])))+'항목','실제 자료와 대용·가정의 구분 확인']],
    }[purpose['purpose']]
    limits=deepcopy(doc.get('conditions') or result.get('limitations') or [doc.get('limitation','명시한 입력과 근거 범위의 조건부 계산')])
    if not execution:limits.append('총지출과 순현재비용은 사회적 순편익·B/C가 아닙니다. 물질별 감축 가정과 현장 효과를 구분합니다.')
    seal=result.get('seal') or doc.get('seal') or ''
    return dict(purpose=purpose,fixed=fixed,region=r.get('region_name','대상 지역'),period=_period(r,execution),budget_krw=budget,
        primary=primary,focus_id=focus_id,headline=headline,summary=summary,notices=notices,explanations=explanations,tiles=tiles,
        allocation_rows=plans,effects=effects,matrix=matrix,physics_tables=tables,target_rows=target_rows,
        policy_contributions=contributions,contribution_effects=contribution_effects,
        evidence_rows=deepcopy(result.get('inputs',[])),history=history,limits=limits,source_links=source_links,
        stages=deepcopy(result.get('stages') or doc.get('stages') or []),record_id=seal[:12])
