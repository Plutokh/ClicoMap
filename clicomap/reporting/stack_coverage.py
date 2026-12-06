"""Annual stack-mass bounds that keep missing operation separate from measurements."""

from decimal import Decimal
from math import isfinite

from .worked_model import EquationValue, _n


KIND = 'stack_coverage'
SIDES = {'before':'교체 전','after':'교체 후'}
LABELS = {
    'total': ('연간 실제 가동시간','시간'), 'observed': ('유효 관측시간','시간'),
    'mass': ('관측 구간 배출량 합계','kg'), 'rate': ('관측 평균 배출률','kg/h'),
    'bounds': ('미관측 배출률 범위','kg/h'),
}
SAME = '같은 굴뚝·물질 기준에 전후 각 1년입니다'
REPRESENTATIVE = '관측 평균을 미관측 가동시간에도 적용해 비교'
METHOD = '연간 실제 가동시간에서 유효 관측시간을 빼고, 미관측 구간의 배출률 가정에 따라 연간 감축량의 범위를 계산합니다.'
SOURCES = [
    dict(title='한국환경공단 CleanSYS · 굴뚝 관측 농도, 유량과 상태',
         url='https://www.keco.or.kr/web/lay1/S1T166C1021/contents.do'),
    dict(title='미국 EPA 배출 인벤토리 지침 · 굴뚝 표본과 운전 대표성',
         url='https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P1000MVP.txt'),
]


def _number(value,maximum):
    return type(value) in (int,float) and isfinite(value) and 0<=value<=maximum


def period_evidence(fields,side,label,*,maximum_hours=8_784):
    total,observed,mass,rate,bounds = (fields.get(f'{side}_{key}') for key in LABELS)
    limits = (('total',total,maximum_hours),('observed',observed,maximum_hours),('mass',mass,1e15),('rate',rate,1e10))
    for key,value,limit in limits:
        if value is not None and not _number(value,limit):
            raise ValueError(f'{label} {LABELS[key][0]}의 값과 단위를 확인해 주세요.')
    if bounds is not None and (not isinstance(bounds,list) or len(bounds)!=2 or
            not all(_number(value,1e10) for value in bounds) or bounds[0]>bounds[1]):
        raise ValueError(f'{label} 미관측 배출률을 낮은 값부터 kg/h 단위로 알려주세요.')
    if mass is not None and rate is not None:
        raise ValueError(f'{label} 관측 배출량 합계 또는 관측 평균 배출률 중 하나를 골라주세요.')
    if total is not None and observed is not None and observed>total:
        raise ValueError(f'{label} 유효 관측시간이 연간 실제 가동시간을 넘을 수 없습니다.')
    if (observed==0 or total==0) and (mass not in (None,0) or rate is not None):
        raise ValueError(f'{label} 유효 관측시간이 0시간이면 관측 평균이나 양의 관측 배출량을 적용할 수 없습니다.')
    if total==0 or observed==0:
        covered = Decimal(0)
    elif mass is not None:
        covered = Decimal(str(mass))
    else:
        covered = Decimal(str(observed))*Decimal(str(rate)) if None not in (observed,rate) else None
    unseen = Decimal(str(total))-Decimal(str(observed)) if None not in (total,observed) else (Decimal(0) if total==0 else None)
    annual = None
    if covered is not None and unseen is not None:
        if unseen==0:
            annual = [covered,covered]
        elif bounds is not None:
            annual = [covered+unseen*Decimal(str(value)) for value in bounds]
    extrapolated = None
    if fields.get('representative') and covered is not None and observed and total is not None:
        extrapolated = covered/Decimal(str(observed))*Decimal(str(total))
    return dict(total=total,observed=observed,covered=covered,unseen=unseen,
                coverage=observed/total*100 if observed is not None and total else None,
                annual=annual,extrapolated=extrapolated)


def assess(fields):
    periods = {side:period_evidence(fields,side,label) for side,label in SIDES.items()}
    annual_bounds = {side:row['annual'] for side,row in periods.items()}
    for row in periods.values():
        for key in ('covered','unseen','extrapolated'):
            if row[key] is not None:
                row[key] = float(row[key])
        if row['annual'] is not None:
            row['annual'] = [float(value) for value in row['annual']]
    before,after = annual_bounds.values()
    diff = example = None
    usable = fields.get('matched') and fields.get('pollutant')
    if usable and before is not None and after is not None:
        diff = [float(before[0]-after[1]),float(before[1]-after[0])]
    if usable and all(row['extrapolated'] is not None or row['unseen']==0 for row in periods.values()):
        if fields.get('representative') and all(row['covered'] is not None for row in periods.values()):
            example = sum(sign*(row['covered'] if row['unseen']==0 else row['extrapolated'])
                          for sign,row in zip((1,-1),periods.values(),strict=True))
    return dict(periods=periods,difference=diff,extrapolation=example)


def missing(fields,work=None):
    work = work or assess(fields)
    if not fields.get('pollutant'):
        return ['pollutant'],'어떤 배출물질을 비교할까요? 입경 미지정 먼지, PM10, PM2.5는 구분합니다.',[]
    absent = [f'{side}_{key}' for side in SIDES for key in ('total','observed') if f'{side}_{key}' not in fields]
    if absent:
        return absent,'교체 전후 각 1년의 실제 가동시간과 그중 농도·유량이 함께 유효한 관측시간을 알려주세요.',[]
    uncovered = [f'{side}_mass' for side,row in work['periods'].items() if row['covered'] is None]
    if uncovered:
        return uncovered,'유효 관측 구간의 배출량 합계(kg) 또는 같은 구간의 평균 배출률(kg/h)을 전후로 알려주세요.',[]
    if fields.get('observed_only'):
        return [],None,[]
    if not fields.get('matched'):
        return ['matched'],'전후 자료가 같은 굴뚝·물질·환산 기준이고, 각각 1년의 기록인가요?', [SAME]
    unbounded = [f'{side}_bounds' for side,row in work['periods'].items() if row['annual'] is None]
    if unbounded and work['extrapolation'] is None:
        can_extrapolate = all(row['observed'] or row['unseen']==0 for row in work['periods'].values())
        return unbounded,'연간 차이의 범위를 보려면 미관측 가동시간의 전후 배출률 하한·상한을 kg/h로 알려주세요.', [REPRESENTATIVE] if can_extrapolate else []
    return [],None,[]


def shown(value):
    if type(value) not in (int,float):
        return str(value)
    return f'{value:,.4g}' if 0<abs(value)<1 else _n(value)


def _interval(values):
    return ' ~ '.join(shown(value) for value in values) if values[0]!=values[1] else shown(values[0])


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    inputs,metrics,table = [],[],[]
    if place:=fields.get('place'):
        inputs.append(_input('검토 지역',place['name']))
    if 'pollutant' in fields:
        inputs.append(_input('배출물질',fields['pollutant']))
    if 'quarter_count' in fields:
        inputs.append(_input('분기당 예정 측정 횟수',fields['quarter_count'],'회','사용자 입력 · 실시 횟수와 별도'))
    if fields.get('matched'):
        inputs.append(_input('비교 범위','같은 굴뚝·물질·환산 기준, 전후 각 1년','','사용자 확인'))
    if fields.get('representative'):
        inputs.append(_input('대표성 가정','관측 평균을 미관측 가동시간에 적용','','사용자 선택 · 전후 운전 대표성 가정'))
    if fields.get('observed_only'):
        inputs.append(_input('계산 범위','실제 관측 구간만','','사용자 선택'))
    for side,row in work['periods'].items():
        label = SIDES[side]
        for key,(name,unit) in LABELS.items():
            if (value:=fields.get(f'{side}_{key}')) is not None:
                basis = '사용자 입력 · 미관측 구간의 가정' if key=='bounds' else '사용자 제출 기록 · 원장 대조 전'
                inputs.append(_input(f'{label} {name}',_interval(value) if key=='bounds' else value,unit,basis))
        table.append({'기간':label,'가동시간(h)':row['total'],'유효 관측(h)':row['observed'],
                      '유효 관측 비중(%)':row['coverage'],'관측 배출(kg)':row['covered'],
                      '미관측 가동(h)':row['unseen'],'조건부 연간 배출(kg)':_interval(row['annual']) if row['annual'] is not None else None})
        if row['coverage'] is not None:
            metrics.append(_metric(label+' 유효 관측 비중',row['coverage'],'%','실제 가동시간 대비 농도·유량 유효 시간'))
        if fields.get('observed_only') and row['covered'] is not None:
            metrics.append(_metric(label+' 관측 구간의 배출량',row['covered'],'kg','관측 구간의 합계 · 각 기간의 관측시간 기준'))
    summary = '측정 횟수만으로는 연간 감축량의 정확도를 판단하기 어렵습니다. 실제 가동시간 중 배출량을 확인한 시간을 먼저 계산합니다.'
    if 'quarter_count' in fields:
        count = fields['quarter_count']
        summary = f'분기당 {count:g}회면 연 {4*count:g}회 예정입니다. 횟수로는 유효 관측시간이나 연간 감축량의 신뢰도를 알 수 없습니다.'
        if not metrics:
            metrics.append(_metric('연간 예정 측정',count*4,'회','분기 횟수 × 4 · 실제 관측과 별도'))
    known = [f"{SIDES[side]} {shown(row['coverage'])}%" for side,row in work['periods'].items() if row['coverage'] is not None]
    if known:
        summary = '실제 가동시간 중 유효 관측 비중은 '+', '.join(known)+'입니다.'
    if (bounds:=work['difference']) is not None:
        metrics.insert(0,_metric('연간 배출 차이 · 양수는 감축',_interval(bounds),'kg/년','입력 경계의 연간 배출 범위 비교'))
        summary = f'조건부 연간 배출 차이는 {_interval(bounds)}kg입니다. '
        summary += ('이 입력 범위에서는 감축 방향이 유지됩니다.' if bounds[0]>0 else
                    '이 입력 범위에서는 배출이 증가합니다.' if bounds[1]<0 else
                    '두 기간의 배출량이 같습니다.' if bounds==[0,0] else '범위에 0이 포함되어 감축 방향이 확정되지 않습니다.')
    if (example:=work['extrapolation']) is not None:
        metrics.append(_metric('관측 평균 외삽의 차이',example,'kg/년','관측 평균이 미관측 가동에도 대표적이라는 가정'))
        summary += f' 관측 평균을 나머지 가동시간에도 적용하는 별도 계산에서 배출 차이는 {shown(example)}kg입니다.'
    if fields.get('observed_only'):
        summary = ('실제 관측 구간의 배출과 유효 관측 비중을 표시했습니다. '+ summary if work['difference'] is not None else
                   '실제 관측 구간의 배출과 유효 관측 비중을 표시했습니다. 전체 가동이 관측된 경우 연간 배출 차이도 확인할 수 있습니다.')
    return _envelope(KIND,'굴뚝 관측과 연간 배출 차이',summary,metrics,[],inputs,
        dict(method=METHOD,work=work,source_snapshot={'sources':SOURCES}),
        ['관측 배출량은 농도와 유량의 온도·압력·수분·산소 기준을 맞춰 같은 시각의 질량을 합한 값입니다. 미수신과 실제 0을 분리합니다.',
         '미관측 배출률의 하한·상한을 각각 적용합니다. 계산 범위는 통계적 신뢰구간과 구분합니다. 관측 평균 외삽에는 부하, 원료와 방지설비 가동이 비슷하다는 근거가 필요합니다.',
         '교체 전후 배출 차이를 보여줍니다. 가동량, 연료, 원료, 기상 등 정책 외 변화는 별도 검증이 필요합니다.'],
        adapter_request={'fields':fields,'question':question},tables={'가동·관측·미관측 원장':table} if any(row['가동시간(h)'] is not None for row in table) else {})


def validate_result(result):
    request=result['adapter_request']
    if build(request['fields'],request['question'])!=result:
        raise ValueError('굴뚝 관측의 계산 원장과 입력이 일치하지 않습니다.')


def columns(result):
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    place = fields.get('place',{}).get('name','검토 대상 굴뚝')
    scope = [fields['pollutant']] if 'pollutant' in fields else []
    if fields.get('matched'):
        scope.append('같은 굴뚝·전후 각 1년')
    inputs = [EquationValue(place,' · '.join(scope) or '비교 범위 확인 중')]
    equations = []
    if 'quarter_count' in fields:
        count = fields['quarter_count']
        inputs.append(EquationValue('예정 측정',f'분기당 {count:g}회'))
        if work['difference'] is None and work['extrapolation'] is None:
            equations.append(EquationValue('연간 예정 측정',f'{count:g}회 × 4분기 = {4*count:g}회'))
    for side,row in work['periods'].items():
        label = SIDES[side]
        if row['total'] is not None or row['observed'] is not None:
            labels = [('total','가동','h'),('observed','유효 관측','h'),('covered','관측 배출','kg')]
            text = ' · '.join(f'{name} {shown(row[key])}{unit}' for key,name,unit in labels if row[key] is not None)
            if side+'_rate' in fields:
                text += ' · 관측 '+shown(fields[side+'_rate'])+'kg/h'
            inputs.append(EquationValue(label,text))
        if bounds := fields.get(side+'_bounds'):
            inputs.append(EquationValue(label+' 미관측 가정',_interval(bounds)+' kg/h'))
        if row['coverage'] is not None and row['annual'] is None and work['extrapolation'] is None:
            equations.append(EquationValue(label+' 유효 관측 비중',f"{shown(row['observed'])} ÷ {shown(row['total'])} × 100 = {shown(row['coverage'])}%"))
        if row['annual'] is not None:
            expression = f"{shown(row['covered'])} kg · 미관측 없음"
            if row['unseen']:
                covered = (f"({shown(row['observed'])} × {shown(fields[side+'_rate'])})" if side+'_rate' in fields else shown(row['covered']))
                expression = (f"{covered} + ({shown(row['total'])} − {shown(row['observed'])})"
                              f" × ({_interval(fields[side+'_bounds'])}) = {_interval(row['annual'])} kg")
            equations.append(EquationValue(label+' 연간 배출 범위',expression))
        if work['extrapolation'] is not None and row['unseen']:
            equations.append(EquationValue(label+' 관측 평균 외삽',f"{shown(row['covered'])} ÷ {shown(row['observed'])} × {shown(row['total'])} = {shown(row['extrapolated'])} kg"))
    if work['difference'] is not None:
        before,after = (row['annual'] for row in work['periods'].values())
        equations.append(EquationValue('연간 배출 차이',f'[{shown(before[0])} − {shown(after[1])}, {shown(before[1])} − {shown(after[0])}] kg'))
    outputs = [EquationValue(row['label'],f"{shown(row['value'])} {row['unit']}") for row in result['metrics']]
    if prompt:=missing(fields,work)[1]:
        outputs.append(EquationValue('추가 입력',prompt))
    return inputs,equations or [EquationValue('연간 배출 범위','관측 배출 합계 + 미관측 가동시간 × 배출률 범위')],outputs
