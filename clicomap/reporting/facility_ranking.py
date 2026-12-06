"""Rank facilities only where comparable annual emission bounds establish order."""

from calendar import isleap
from decimal import Decimal

from .stack_coverage import LABELS as PERIOD_LABELS, SOURCES as STACK_SOURCES, _number, period_evidence, shown
from .worked_model import EquationValue


KIND = 'facility_ranking'
FACILITIES = {'a':'A 공장','b':'B 공장'}
BASES = {'mass':'연간 총배출량','intensity':'생산량당 배출량'}
CHOICES = {key:label+'으로 비교' for key,label in BASES.items()}
SAME = '같은 연도·물질·배출 집계 범위입니다'
SAME_INTENSITY = '같은 연도·물질·집계 범위이며 생산량 기준도 같습니다'
LABELS = PERIOD_LABELS | {'annual':('공표 연간 배출량','kg/년'), 'upper':('미관측 배출률 상한','kg/h'),
                          'production':('연간 실제 생산량','톤/년')}
METHOD = '관측 합계와 미관측 가동시간의 가능한 배출량을 합칩니다. 한 공장의 하한이 다른 공장의 상한보다 높을 때에만 배출량 순서가 확정됩니다.'
SOURCES = [STACK_SOURCES[1],
           dict(title='한국환경공단 CleanSYS 공개 API · 사업장별 연간 물질 배출량',url='https://www.data.go.kr/data/15074658/openapi.do'),
           dict(title='Manski · 결측 자료에서 관측과 가정으로 식별할 수 있는 범위',url='https://doi.org/10.1016/j.ijar.2004.10.006')]


def _bounds(values):
    lower,upper = values
    if lower is None:
        return '입력 필요'
    if upper is None:
        return f'{shown(lower)} 이상 · 상한 미확인'
    return shown(lower) if lower==upper else f'{shown(lower)} ~ {shown(upper)}'


def _site(fields,side,label,year):
    prefix = side+'_'
    upper = fields.get(prefix+'upper')
    if upper is not None and prefix+'bounds' in fields:
        raise ValueError(f'{label} 미관측 배출률의 범위 또는 상한 중 하나를 골라주세요.')
    applied = fields if upper is None else fields|{prefix+'bounds':[0,upper]}
    row = period_evidence(applied,side,label,maximum_hours=8784 if not year or isleap(year) else 8760)
    annual,production = (fields.get(prefix+key) for key in ('annual','production'))
    if annual is not None and not _number(annual,1e15):
        raise ValueError(f'{label} 공표 연간 배출량을 확인해 주세요.')
    if production is not None and (not _number(production,1e15) or production<=0):
        raise ValueError(f'{label} 생산량당 배출량을 계산하려면 연간 생산량이 0보다 커야 합니다.')
    covered,limits = row['covered'],row['annual']
    origin = '미관측 배출률 가정 포함' if limits and row['unseen'] else '유효 관측 구간 합계'
    if annual is not None:
        point = Decimal(str(annual))
        if (covered is not None and covered>point) or (limits and not limits[0]<=point<=limits[1]):
            raise ValueError(f'{label} 공표 연간 배출량과 입력한 관측 합계·배출 범위를 함께 확인해 주세요.')
        limits = [point,point]
        origin = '사용자 입력 공표값 · 원문 대조 전'
    if limits is None:
        limits = [covered,None]
        origin = '관측 합계로 하한 확인' if covered is not None else '배출량 자료 필요'
    score = limits
    if fields.get('basis')=='intensity':
        score = [value/Decimal(str(production)) if production and value is not None else None for value in limits]
    return row,limits,score,origin


def assess(fields):
    year = fields.get('year')
    if 'basis' in fields and fields['basis'] not in BASES:
        raise ValueError('순위에 적용할 배출 지표를 확인해 주세요.')
    if year is not None and (type(year) is not int or not 1990<=year<=2199):
        raise ValueError('같은 연간 집계의 기준연도를 네 자리로 알려주세요.')
    sites, scoring = {},{}
    for side,label in FACILITIES.items():
        row,limits,score,origin = _site(fields,side,label,year)
        sites[side] = dict(coverage=row['coverage'],covered=float(row['covered']) if row['covered'] is not None else None,
                           unseen=float(row['unseen']) if row['unseen'] is not None else None,
                           mass=[float(value) if value is not None else None for value in limits],
                           score=[float(value) if value is not None else None for value in score],origin=origin)
        scoring[side] = score
    status,gap = 'pending',None
    if all(fields.get(key) for key in ('basis','pollutant','year','matched')) and all(x[0] is not None for x in scoring.values()):
        a,b = scoring.values()
        if b[1] is not None and a[0]>b[1]:
            status,gap = 'a',float(a[0]-b[1])
        elif a[1] is not None and b[0]>a[1]:
            status,gap = 'b',float(b[0]-a[1])
        elif a[0]==a[1]==b[0]==b[1]:
            status,gap = 'tie',0
        else:
            status = 'overlap' if a[1] is not None and b[1] is not None else 'open'
    return dict(sites=sites,status=status,gap=gap)


def missing(fields,work):
    if not fields.get('basis'):
        return ['basis'],'어떤 기준으로 배출량을 비교할까요? 전체 배출량과 같은 제품 생산량당 배출량은 순서가 달라질 수 있습니다.',list(CHOICES.values())
    if not fields.get('pollutant') or not fields.get('year'):
        return [key for key in ('pollutant','year') if not fields.get(key)],'비교할 배출물질과 두 공장의 공통 기준연도를 알려주세요.',[]
    absent = [side for side,row in work['sites'].items() if row['mass'][0] is None]
    if absent:
        names = '·'.join(FACILITIES[side] for side in absent)
        hours = any(work['sites'][side]['unseen'] is None for side in absent)
        quantity = '연간 가동시간·유효 관측시간·관측 배출량(kg)' if hours else '관측 배출량(kg)이나 관측 평균 배출률(kg/h)'
        return [side+'_mass' for side in absent],f'{names}의 {quantity}을 알려주세요. 같은 범위의 공표 연간 배출량도 입력할 수 있습니다.',[]
    intensity = fields['basis']=='intensity'
    production = [side+'_production' for side in FACILITIES if side+'_production' not in fields]
    if intensity and production:
        return production,'같은 제품 기준으로 공장별 연간 생산량을 톤으로 알려주세요.',[]
    if not fields.get('matched'):
        scope = ' 그리고 같은 제품과 생산량 단위인가요?' if intensity else ''
        return ['matched'],'두 값은 같은 연도·물질·배출구 집계 범위에 해당하나요?'+scope,[SAME_INTENSITY if intensity else SAME]
    if work['status']=='open':
        sides = [side for side,row in work['sites'].items() if row['mass'][1] is None]
        names = '·'.join(FACILITIES[side] for side in sides)
        bounds = ('미관측 가동시간과 배출률 상한(kg/h)' if any(work['sites'][side]['unseen'] is None for side in sides) else
                  '미관측 배출률 상한(kg/h)')
        return [key for side in sides for key in (side+'_total',side+'_observed',side+'_bounds') if key not in fields],(
            f'{names}의 {bounds} 또는 같은 범위의 공표 연간 배출량을 확인해 주세요.'),[]
    return [],None,[]


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    unit = 'kg/생산톤' if fields.get('basis')=='intensity' else 'kg/년'
    inputs,metrics,table = [],[],[]
    if 'place' in fields:
        inputs.append(_input('검토 지역',fields['place']['name']))
    if 'basis' in fields:
        inputs.append(_input('순위 기준',BASES[fields['basis']]))
    if 'pollutant' in fields:
        inputs.append(_input('배출물질',fields['pollutant']))
    if 'year' in fields:
        inputs.append(_input('공통 기준연도',fields['year'],'년'))
    if fields.get('matched'):
        inputs.append(_input('비교 범위',SAME_INTENSITY if fields['basis']=='intensity' else SAME,'','사용자 확인'))
    for side,row in work['sites'].items():
        label = FACILITIES[side]
        for key,(name,field_unit) in LABELS.items():
            if (value:=fields.get(side+'_'+key)) is not None:
                origin = '사용자 가정' if key in ('bounds','upper') else '사용자 제출값 · 원문 대조 전'
                inputs.append(_input(label+' '+name,_bounds(value) if key=='bounds' else value,field_unit,origin))
        table.append({'사업장':label,'유효 관측 비중(%)':row['coverage'],'관측 배출(kg)':row['covered'],
                      '미관측 가동(h)':row['unseen'],'연간 배출(kg/년)':_bounds(row['mass']),
                      '비교 지표('+unit+')':_bounds(row['score']),'값 구분':row['origin']})
        if row['score'][0] is not None and fields.get('basis'):
            display = shown(row['score'][0])+' 이상' if row['score'][1] is None else _bounds(row['score'])
            metrics.append(_metric(label+' 비교 범위',display,unit,row['origin']))
    summary = '결측이 많은 공장도 같은 기준으로 비교할 수 있습니다. 관측 비중을 먼저 확인하고, 미관측 배출이 순서를 바꿀 수 있는지 계산합니다.'
    status,gap = work['status'],work['gap']
    if status in FACILITIES:
        other = 'b' if status=='a' else 'a'
        summary = f'{FACILITIES[status]}의 하한이 {FACILITIES[other]}의 상한보다 {shown(gap)}{unit} 높습니다. 현재 근거 범위에서 {FACILITIES[status]}의 {BASES[fields["basis"]]}이 더 높습니다.'
        metrics.insert(0,_metric('배출량이 더 높은 공장',FACILITIES[status],'','공통 기준에서 하한과 상한 분리'))
    elif status=='tie':
        summary = '입력한 범위에서 두 공장의 배출 지표 값이 같습니다.'
        metrics.insert(0,_metric('순위 판단','동률','','두 범위가 같은 단일 값'))
    elif status in ('overlap','open'):
        summary = ('두 배출 범위가 겹치므로 순위를 확정할 수 없습니다.' if status=='overlap' else
                   '미확인 상한에 따라 순서가 바뀔 수 있어 순위를 보류합니다.')
        metrics.insert(0,_metric('순위 판단','보류','','범위 중첩 또는 상한 미확인'))
    if any(row['coverage'] is not None for row in work['sites'].values()):
        evidence = [f"{FACILITIES[side]} {shown(row['coverage'])}%" for side,row in work['sites'].items() if row['coverage'] is not None]
        summary += ' 가동시간 대비 유효 관측 비중은 '+', '.join(evidence)+'입니다.'
    return _envelope(KIND,'사업장 배출량과 결측을 고려한 순위',summary,metrics,[],inputs,
        dict(method=METHOD,work=work,source_snapshot={'sources':SOURCES}),
        ['미관측 배출은 음수가 될 수 없으므로, 별도 하한이 없을 때 관측 합계가 연간 배출량의 하한입니다. 미관측 배출률 상한만 받은 경우 하한은 0kg/h입니다.',
         '입력 범위에 따른 비교입니다. 공표값은 해당 사업장과 배출구 집계 범위를 확인하고 사용합니다.',
         '총배출량과 생산량당 배출량은 각각 비교합니다. 정책 우선순위에는 감축 잠재량, 비용과 노출 영향이 추가로 필요합니다.'],
        adapter_request={'fields':fields,'question':question},tables={'공장별 자료와 배출 범위':table} if inputs else {})


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'],request['question'])!=result:
        raise ValueError('사업장 배출량 비교 조건과 계산 기록이 다릅니다.')


def columns(result):
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    scope = [str(fields['year'])+'년'] if 'year' in fields else []
    if 'pollutant' in fields:
        scope.append(fields['pollutant'])
    if 'basis' in fields:
        scope.append(BASES[fields['basis']])
    place = fields.get('place',{}).get('name','사업장 비교')
    inputs = [EquationValue(place,' · '.join(scope) or '비교 기준 확인 중')]
    equations = []
    for side,row in work['sites'].items():
        label = FACILITIES[side]
        amount = fields.get(side+'_annual')
        if amount is not None:
            inputs.append(EquationValue(label+' 공표 연간 배출량',shown(amount)+' kg/년 · 사용자 입력'))
        raw = [(name,fields.get(side+'_'+key),unit) for name,key,unit in (('연간 가동','total','h'),('유효 관측','observed','h'),
               ('관측 평균','rate','kg/h'),('생산량','production','톤/년'))]
        if row['covered'] is not None:
            raw.append(('관측 배출',row['covered'],'kg'))
        if (text:=' · '.join(f'{name} {shown(value)}{unit}' for name,value,unit in raw if value is not None)):
            inputs.append(EquationValue(label,text))
        bounds = fields.get(side+'_bounds')
        if bounds is None and side+'_upper' in fields:
            bounds = [0,fields[side+'_upper']]
        if bounds is not None:
            inputs.append(EquationValue(label+' 미관측 가정',_bounds(bounds)+' kg/h'))
        if amount is not None:
            equations.append(EquationValue(label+' 연간 배출량',shown(amount)+' kg/년 · 공표값 입력'))
        elif row['mass'][0] is not None:
            observed = shown(row['covered'])
            if side+'_rate' in fields:
                observed = f"({shown(fields[side+'_observed'])} × {shown(fields[side+'_rate'])})"
            expression = f'{observed} kg · 관측 범위의 합계'
            if row['mass'][1] is None:
                expression = f'≥ {observed} kg · 미관측 상한 미확인'
            elif row['unseen']:
                expression = f"{observed} + ({shown(fields[side+'_total'])} − {shown(fields[side+'_observed'])}) × ({_bounds(bounds)}) = {_bounds(row['mass'])} kg"
            equations.append(EquationValue(label+' 연간 배출 범위',expression))
        if fields.get('basis')=='intensity' and row['score'][0] is not None:
            equations.append(EquationValue(label+' 생산량당 배출',f"({_bounds(row['mass'])}) ÷ {shown(fields[side+'_production'])} = {_bounds(row['score'])} kg/생산톤"))
    if (status:=work['status']) in FACILITIES:
        other = 'b' if status=='a' else 'a'
        high,low = work['sites'][status]['score'][0],work['sites'][other]['score'][1]
        equations.append(EquationValue('순서 판정',f'{FACILITIES[status]} 하한 {shown(high)} > {FACILITIES[other]} 상한 {shown(low)}'))
    elif status=='overlap':
        a,b = [row['score'] for row in work['sites'].values()]
        equations.append(EquationValue('순서 판정',f'공통 범위 {_bounds([max(a[0],b[0]),min(a[1],b[1])])}'))
    outputs = [EquationValue(row['label'],f"{shown(row['value'])} {row['unit']}".strip()) for row in result['metrics']]
    if prompt:=missing(fields,work)[1]:
        outputs.append(EquationValue('추가 입력',prompt))
    return inputs,equations or [EquationValue('순서 판정','한 공장의 하한 > 다른 공장의 상한')],outputs
