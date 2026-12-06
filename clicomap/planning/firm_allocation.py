"""Compare industrial grants with firm-level caps and a protected spending share."""

from fractions import Fraction
from math import ceil, fsum, isfinite, ulp

from .portfolio_optimizer import solve


SPECIES=('NOx','PM2.5')
SCOPES={'support':'공공지원금', 'project':'총사업비'}
DENOMINATORS={'spent':'실제 집행액', 'budget':'총예산'}
GROUPS={'small':'소규모', 'other':'그 외 참여 후보'}
PLANS={'NOx':'NOx 우선', 'PM2.5':'PM2.5 우선', 'joint':'두 감축 목표 충족'}
FIELDS={'share':'소규모 최소 배분율', 'budget':'총예산', 'firm_cap':'업체별 지원 상한', 'years':'평가 기간',
        'support':'공공지원금', 'project':'총사업비', 'hours':'가동시간', 'days':'가동일', 'group':'기업 규모', 'source':'후보 자료'}


def items(fields):
    projects={}
    for key,value in sorted(fields.items()):
        if key.startswith('item:'):
            _,firm,project,slot=key.split(':')
            projects.setdefault((firm,project),{})[slot]=value
    return projects


def proportion(value):
    return Fraction(str(value))/100


def update(previous,changes):
    fields={**previous,**changes}
    if 'scope' in previous and 'scope' in changes and previous['scope']!=changes['scope'] and 'budget' not in changes:
        fields.pop('budget',None)
    if 'years' in previous and 'years' in changes and previous['years']!=changes['years']:
        for key in previous:
            if key.startswith('target:') and key not in changes:
                fields.pop(key,None)
            if not key.startswith('item:') or key in changes:
                continue
            prefix,slot=key.rsplit(':',1)
            if slot in ('hours','days','source') or slot in SPECIES and previous.get(prefix+':basis_'+slot)=='total':
                fields.pop(key,None)
    for key in changes:
        if not key.startswith('item:'):
            continue
        prefix,slot=key.rsplit(':',1)
        if slot in SPECIES and prefix+':mass_unit_'+slot not in changes:
            fields.pop(prefix+':mass_unit_'+slot,None)
        if changes[key]!=previous.get(key) and slot in ('support','project',*SPECIES,'hours','days') and prefix+':source' not in changes:
            fields.pop(prefix+':source',None)
    return fields


def _check_number(value,lo,hi,integer=False):
    return type(value) in (int,float) and isfinite(value) and lo<=value<=hi and (not integer or int(value)==value)


def validate(fields,projects):
    ranges={'share':(0,100,False), 'budget':(0,10**11,True),'firm_cap':(0,10**11,True),'years':(1,50,True),
            'support':(0,10**10,True),'project':(1,10**10,True),'hours':(0,50*8784,False),'days':(0,50*366,False)}
    if len(projects)>12:
        raise ValueError('한 번에 12개 이하의 설비 후보를 비교할 수 있습니다.')
    for key,value in fields.items():
        slot=key.rsplit(':',1)[-1]
        if slot in ranges and not _check_number(value,*ranges[slot]):
            raise ValueError(FIELDS[slot]+'의 값과 단위를 확인해 주세요.')
        if key.startswith('target:') and not _check_number(value,0,1e10):
            raise ValueError('물질별 최소 감축 목표를 0 이상의 kg으로 알려주세요.')
        if key.startswith('item:') and slot in SPECIES and not _check_number(value,-1e9,1e9):
            raise ValueError('공장별 단위 감축량의 범위를 확인해 주세요.')
        if slot.startswith('basis_') and value not in ('total','hours','days','years'):
            raise ValueError('감축량의 기간 단위를 확인해 주세요.')
        if slot.startswith('mass_unit_') and value not in ('t','g'):
            raise ValueError('감축량의 질량 단위를 확인해 주세요.')
        if key=='scope' and value not in SCOPES or key=='denominator' and value not in DENOMINATORS or slot=='group' and value not in GROUPS:
            raise ValueError('예산 범위와 배분율의 기준 또는 기업 구분을 확인해 주세요.')
    if 'share' in fields and proportion(fields['share']).denominator>10000:
        raise ValueError('배분율은 0.01% 단위까지 알려주세요.')
    groups={}
    for (firm,project),row in projects.items():
        if 'group' in row:
            if firm in groups and groups[firm]!=row['group']:
                raise ValueError(f'{firm}의 소규모 여부가 후보마다 다릅니다. 업체 단위로 한 가지를 확인해 주세요.')
            groups[firm]=row['group']
        if 'project' in row and 'support' in row and row['project']<row['support']:
            raise ValueError(f'{firm} {project}의 공공지원금과 자부담 포함 총사업비를 확인해 주세요.')
        if 'years' in fields:
            if row.get('hours',0)>8784*fields['years'] or row.get('days',0)>366*fields['years']:
                raise ValueError(f'{firm} {project}의 실제 가동 기간이 평가기간보다 깁니다.')
            if 'hours' in row and 'days' in row and row['hours']>24*row['days']:
                raise ValueError(f'{firm} {project}의 가동시간과 가동일 수를 확인해 주세요.')
    return groups


def _row(fields,firm,project,row,groups):
    group=groups.get(firm)
    scope=fields.get('scope')
    required=[]
    if group is None:
        required.append('소규모 여부')
    if scope and (scope not in row or row[scope]<=0):
        required.append(SCOPES[scope])
    if 'firm_cap' in fields and 'support' not in row and '공공지원금' not in required:
        required.append('공공지원금')
    effects={}
    for s in SPECIES:
        if s not in row:
            required.append(s+' 감축량')
            continue
        basis=row['basis_'+s]
        multiplier=1 if basis=='total' else fields.get('years') if basis=='years' else row.get(basis)
        if multiplier is None:
            if basis in ('days','hours'):
                required.append(s+' 기준 '+FIELDS[basis])
            continue
        unit=row.get('mass_unit_'+s,'kg')
        conversion={'kg':1,'g':0.001,'t':1000}[unit]
        effects[s]=dict(value=row[s],basis=basis,multiplier=multiplier,kg=row[s]*multiplier,
                        source_value=row[s]/conversion,source_unit=unit,conversion=conversion)
    return dict(id=firm+':'+project,firm=firm,project=project,group=group,cost=row.get(scope),support=row.get('support'),
                source=row.get('source'),effects=effects,missing=required)


def _constraints(fields,rows):
    share=proportion(fields['share'])
    caps={}
    if 'firm_cap' in fields:
        for firm in {row['firm'] for row in rows}:
            caps[firm]=(int(fields['firm_cap']),{row['id']:int(row['support']) for row in rows if row['firm']==firm})
    floor=ceil(int(fields['budget'])*share) if fields['denominator']=='budget' else 0
    if fields['denominator']=='budget':
        weights={row['id']:int(row['cost']) for row in rows if row['group']=='small'}
    else:
        weights={row['id']:int(row['cost'])*(share.denominator*int(row['group']=='small')-share.numerator) for row in rows}
    return caps,{'보호 배분':(floor,weights)}


def _outcome(result,rows,fields,targets):
    selected=[row for row,q in zip(rows,result['quantities'],strict=True) if q]
    spent=sum(row['cost'] for row in selected)
    small=sum(row['cost'] for row in selected if row['group']=='small')
    denominator=fields['budget'] if fields['denominator']=='budget' else spent
    paid={firm:sum(row['support'] for row in selected if row['firm']==firm)
          for firm in sorted({row['firm'] for row in selected})
          if all(row['support'] is not None for row in selected if row['firm']==firm)}
    totals={s:fsum(row['effects'][s]['kg'] for row in selected) for s in SPECIES}
    status={s:(totals[s]>=value-64*ulp(max(value,abs(totals[s])))) for s,value in targets.items()}
    return dict(selected=[row['id'] for row in selected],spent=spent,small=small,denominator=denominator,
                share=(small/denominator*100 if denominator else None),paid=paid,totals=totals,status=status)


def assess(fields):
    projects=items(fields)
    groups=validate(fields,projects)
    rows=[_row(fields,firm,project,row,groups) for (firm,project),row in projects.items()]
    targets={s:fields['target:'+s] for s in SPECIES if 'target:'+s in fields}
    questions=[]
    if 'denominator' not in fields:
        questions.append('소규모 최소 배분율을 총예산에 적용할까요, 실제 집행액에 적용할까요?')
    labels={'region':'지역','share':'최소 배분율','scope':'비용 범위(공공지원금 또는 총사업비)','budget':'예산','years':'평가 기간'}
    missing=[name for key,name in labels.items() if key not in fields]
    if missing:
        questions.append('다음 조건을 알려주세요. '+', '.join(missing)+'.')
    if not rows:
        questions.append('업체와 사업 이름, 소규모 여부, 지원금·사업비, 물질별 감축량을 알려주세요. 예시 · 업체 A사 집진: 소규모, 지원금 1억원, NOx 감축 300kg, PM2.5 감축 100kg.')
    incomplete=[f"{row['firm']} {row['project']} · {', '.join(row['missing'])}" for row in rows if row['missing']]
    if incomplete:
        questions.append('아직 필요한 후보 자료는 다음과 같습니다. '+' / '.join(incomplete)+'.')
    if fields.get('require_targets') and len(targets)!=len(SPECIES):
        questions.append('두 목표를 필수로 쓰려면 NOx와 PM2.5의 최소 감축량을 모두 알려주세요.')
    plans={}
    if not questions:
        caps,floors=_constraints(fields,rows)
        actions=[dict(id=row['id'],capacity=1,public_cost_krw=int(row['cost']),
                      effects_kg={'declared':{s:value['kg'] for s,value in row['effects'].items()}}) for row in rows]
        variants=[(s,s,None) for s in SPECIES]
        if len(targets)==len(SPECIES):
            variants.append(('joint',fields.get('priority','NOx'),targets))
        for ident,primary,minimum in variants:
            result=solve(actions,['declared'],budget_krw=int(fields['budget']),primary=primary,resource_caps=caps,
                         resource_floors=floors,min_policies=1,minimum_kg=minimum,minimize_cost=bool(minimum))
            plans[ident]=_outcome(result,rows,fields,targets) if result['feasible'] else None
    if fields.get('review_targets') and len(targets)!=len(SPECIES) and not fields.get('require_targets'):
        questions.append('어떤 목표를 달성했는지 판정하려면 NOx와 PM2.5의 목표량을 각각 알려주세요.')
    primary='joint' if fields.get('require_targets') else fields.get('priority','NOx')
    return dict(rows=rows,plans=plans,primary=primary,questions=questions,targets=targets)
