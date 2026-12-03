"""Paired road-cleaner distance scenarios with cost and PM10 boundaries."""

from math import isfinite

from clicomap.data_access.road_distance_references import DISTANCE_KM, DISTANCE_SOURCE, cost_reference, effect_reference

from .worked_model import EquationValue, _n


KIND = 'road_distance_range'
SOURCE = {'title':'미국 EPA OTM 34 · 도로 재비산 먼지와 활동량의 측정',
          'url':'https://www.epa.gov/sites/default/files/2020-08/documents/otm34.pdf'}
LABELS = {
    'share': ('실제 청소 비중','%'), 'deadhead': ('하루 공차 이동거리','km'),
    'cost_rate': ('주행거리당 운행비','원/km'), 'fixed': ('하루 고정운영비','원'),
    'day_cost': ('일당 총비용','원'), 'avoided': ('청소거리당 재비산 PM10 감축계수','kg/km'),
    'work_emit': ('작업주행 PM10 배출계수','kg/km'), 'travel_emit': ('공차주행 PM10 배출계수','kg/km'),
    'days': ('작업일수','일'),
}
DISTANCE_BASIS = {'work':'실제 청소 거리', 'total':'공차를 포함한 총 주행거리'}
METHOD = '입력 거리의 양끝에서 작업·이동 거리를 나누고, 비용과 직접 PM10 산식에 각각 대입합니다.'
DISTANCE_CHOICE = '환경공단 작업거리 30~40km 적용'
EFFECT_CHOICE = 'KIST·대전 작업거리의 PM10 대용계수 적용'
COST_CHOICE = '울산항 55일 계약의 일당 대용값 적용'


def effective_fields(inputs):
    fields = inputs.copy()
    if fields.get('distance_reference') and 'distance' not in fields:
        if fields.get('vehicle_type') not in ('vacuum','sweeper') or fields.get('basis')!='work':
            raise ValueError('환경공단 작업거리 참고값은 분진흡입차 또는 노면청소차의 실제 청소 거리로 적용할 수 있습니다.')
        fields['distance'] = list(DISTANCE_KM)
    if fields.get('effect_reference') and 'avoided' not in fields:
        if fields.get('vehicle_type')!='vacuum':
            raise ValueError('KIST·대전 PM10 대용계수는 분진흡입차의 경우에만 적용할 수 있습니다.')
        fields['avoided'] = effect_reference()['value']
    if fields.get('cost_reference') and not {'day_cost','cost_rate','fixed'}&fields.keys():
        if fields.get('vehicle_type')!='vacuum' or fields.get('own_fleet'):
            raise ValueError('울산항 계약 일당 대용값은 분진흡입차 임차를 검토할 때 적용할 수 있습니다.')
        fields['day_cost'] = cost_reference()['value']
    return fields


def _valid_number(value, maximum, *, integer=False):
    return (type(value) in (int,float) and isfinite(value) and 0<=value<=maximum
            and (not integer or int(value)==value))


def assess(inputs):
    fields = effective_fields(inputs)
    basis = fields.get('basis')
    if basis not in (None,*DISTANCE_BASIS):
        raise ValueError('입력 거리가 실제 청소 거리인지 공차 포함 총 주행거리인지 확인해 주세요.')
    limits = {'share':100,'deadhead':10_000,'cost_rate':1e7,'fixed':1e11,'day_cost':1e11,
              'avoided':1e3,'work_emit':1e3,'travel_emit':1e3,'days':1_000}
    for key,limit in limits.items():
        if key in fields and not _valid_number(fields[key],limit,integer=key=='days'):
            raise ValueError(f'{LABELS[key][0]}의 값과 단위를 확인해 주세요.')
    if 'day_cost' in fields and {'fixed','cost_rate'}&fields.keys():
        raise ValueError('일당 총비용과 거리 단가·고정비를 같은 비용에 합산할 수 없습니다. 적용할 방식을 하나 선택해 주세요.')
    if basis=='total' and 'deadhead' in fields or basis=='work' and 'share' in fields:
        raise ValueError('총 주행거리에는 청소 비중을, 실제 청소 거리에는 공차 이동거리를 함께 입력해 주세요.')
    bounds = fields.get('distance')
    if bounds is None:
        return []
    if not isinstance(bounds,list) or len(bounds)!=2 or not all(_valid_number(value,10_000) for value in bounds) or bounds[0]>bounds[1]:
        raise ValueError('하루 거리의 하한과 상한을 낮은 값부터 km로 알려주세요.')
    if not basis:
        return []
    rows = []
    for distance in bounds:
        if basis=='work':
            work = distance
            travel = fields.get('deadhead')
            total = None if travel is None else work+travel
        else:
            total = distance
            work = total*fields['share']/100 if 'share' in fields else None
            travel = total-work if work is not None else None
        cost = fields.get('day_cost')
        if cost is None and total is not None and 'cost_rate' in fields:
            cost = total*fields['cost_rate']+fields.get('fixed',0)
        gross = work*fields['avoided'] if work is not None and 'avoided' in fields else None
        tailpipe = [(0 if km==0 else None if km is None or key not in fields else km*fields[key])
                    for km,key in ((work,'work_emit'),(travel,'travel_emit'))]
        net = gross-sum(tailpipe) if gross is not None and None not in tailpipe else None
        rows.append(dict(distance=distance,work=work,travel=travel,total=total,cost=cost,gross=gross,net=net))
    return rows


def missing(inputs):
    fields = effective_fields(inputs)
    if 'distance' not in fields:
        return 'distance','하루 거리의 하한과 상한을 km로 알려주세요. 예를 들어 하루 30~60km입니다.'
    if 'basis' not in fields:
        return 'basis','말씀하신 거리는 실제 청소한 거리인가요, 차고지 등 공차 이동을 포함한 총 주행거리인가요?'
    if fields['basis']=='total' and 'share' not in fields:
        return 'share','전체 거리 중 실제 청소한 비중은 몇 %인가요? 이 비중으로 작업 거리와 공차 이동을 나눕니다.'
    if 'day_cost' not in fields and 'cost_rate' not in fields:
        return 'cost_rate','주행거리당 운행비(원/km)와 하루 고정운영비 또는 일당 총비용을 알려주세요.'
    if fields['basis']=='work' and 'deadhead' not in fields and ('cost_rate' in fields or fields.get('wants_net')):
        return 'deadhead','하루 공차 이동거리는 몇 km인가요? 공차 이동이 없으면 0km로 알려주세요.'
    if 'avoided' not in fields:
        return 'avoided','대상 도로의 청소거리당 재비산 PM10 감축계수를 g/km 또는 kg/km로 알려주세요.'
    if fields.get('wants_net'):
        rows = assess(inputs)
        if any(row['work'] for row in rows) and 'work_emit' not in fields:
            return 'work_emit','작업주행 때 차량 자체의 PM10 배출계수를 g/km 또는 kg/km로 알려주세요.'
        if any(row['travel'] for row in rows) and 'travel_emit' not in fields:
            return 'travel_emit','공차 이동 때 차량 자체의 PM10 배출계수를 g/km 또는 kg/km로 알려주세요.'
    return None,None


def _range(values, digits=4):
    if None in values:
        return '계산 전'
    lower,upper = [_n(value,digits) for value in (min(values),max(values))]
    return lower if lower==upper else f'{lower}~{upper}'


def _cost_label(fields):
    return '거리 비례 운행비' if 'cost_rate' in fields and 'fixed' not in fields else '입력 조건 운영비'


def build(declared, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(declared)
    fields = effective_fields(declared)
    references = {}
    sources = [SOURCE]
    if 'distance' in fields and 'distance' not in declared:
        references['distance'] = ['공개 매뉴얼 기준 · 현장 실적과 별도',DISTANCE_SOURCE['title']]
        sources.append(DISTANCE_SOURCE)
    for key,reference,basis in (('avoided',effect_reference,'공개 계수 × 다른 지역 활동량 환산 · 대용 추정'),
                                ('day_cost',cost_reference,'공개 계약의 일당 환산 · 임차비 대용')):
        if key in fields and key not in declared:
            rows = reference()['sources']
            references[key] = [basis,' · '.join(row['title'] for row in rows)]
            sources.extend(rows)
    inputs = []
    if place := fields.get('place'):
        inputs.append(_input('대상 지역',place['name'],'','시 전체 시나리오 범위' if place.get('whole') else '사용자 지정 범위'))
    if 'distance' in fields:
        inputs.append(_input('하루 거리',_range(fields['distance']),'km',*references.get('distance',())))
    if 'basis' in fields:
        inputs.append(_input('거리 구분',DISTANCE_BASIS[fields['basis']],'',*references.get('distance',('사용자 확인',))))
    inputs.extend(_input(label,fields[key],unit,*references.get(key,())) for key,(label,unit) in LABELS.items() if key in fields)
    metrics = []
    summary = '하루 거리의 하한과 상한에서 비용과 직접 PM10 효과를 각각 계산합니다.'
    if work:
        days = fields.get('days')
        scale = days if days is not None else 1
        time = '' if days is not None else '/일'
        items = [('cost','임차비 대용' if 'day_cost' in references else _cost_label(fields),'원'),
                 ('gross','재비산 PM10 감축 대용' if 'avoided' in references else '재비산 PM10 감축','kg'),
                 ('net','차량 배출 차감 후 순감축 대용' if 'avoided' in references else '차량 배출 차감 후 순감축','kg')]
        scope = f'{days:.0f}일 가정' if days is not None else '입력 범위의 하루'
        for key,label,unit in items:
            values = [row[key] for row in work]
            if None not in values:
                metrics.append(_metric(label,_range([scale*value for value in values],digits=0 if key=='cost' else 4),unit+time,scope))
        if not metrics and all(row['work'] is not None for row in work):
            metrics.append(_metric('하루 실제 청소 거리',_range([row['work'] for row in work]),'km/일',
                                   '공개 매뉴얼 작업거리' if 'distance' in references else '입력 가정'))
        if metrics:
            summary = ', '.join(f"{row['label']} {row['value']}{row['unit']}" for row in metrics)+f' ({scope})'
        if work[0]['gross'] is not None and work[0]['net'] is None:
            summary += ' · 차량 자체 배출 차감 전'
    tables = {}
    if work:
        names = {'distance':'입력 거리 km','work':'청소 km','travel':'공차 km','total':'총 주행 km',
                 'cost':'하루 비용 원','gross':'하루 재비산 감축 kg','net':'하루 순감축 kg'}
        tables['거리별 하루 계산'] = [{name:row[key] for key,name in names.items()} for row in work]
    notes = []
    if 'avoided' in references:
        notes.append('KIST 신규 보급 연간 PM10 산정계수를 대전 작업거리로 나눈 대용값입니다. 운행 대상지의 감축 실측과 별도로 봅니다.')
    if 'day_cost' in references:
        notes.append('울산항 계약 금액을 계약 작업일수로 나눈 값입니다. 별도 지역의 입찰가나 단축 임차의 계약 가능 여부는 확인해야 합니다.')
    return _envelope(KIND,'청소차 거리별 비용과 PM10',summary,metrics,[],inputs,
        dict(method=METHOD,work=work,references=references,source_snapshot={'sources':sources}),
        ['비용과 거리는 모두 동일한 차량 또는 차량군의 하루 단위로 맞춥니다. 일당 총비용은 입력 거리 범위에서도 적용된다는 가정입니다.',
         '입력한 거리 범위를 비교한 시나리오입니다. 실제 시 전체 감축량이나 통계적 신뢰구간을 의미하지 않습니다.',
         '차량 배출계수가 없으면 재비산 감축량을 표시하고 순감축은 보류합니다. 음의 순감축은 PM10 증가입니다.',
         '각 끝점에 같은 단가와 효과계수를 사용합니다. 도로 여건, 재축적, 기상과 중복 작업의 차이는 입력계수에서 확인해야 합니다.',*notes],
        adapter_request={'fields':declared,'question':question},tables=tables)


def validate_result(result):
    req = result['adapter_request']
    if build(req['fields'],req['question']) != result:
        raise ValueError('청소차 거리 범위 입력과 계산 기록이 일치하지 않습니다.')


def columns(result):
    declared = result['adapter_request']['fields']
    fields = effective_fields(declared)
    references = result['document']['references']
    rows = result['document']['work']
    inputs = [EquationValue(fields.get('place',{}).get('name','대상 차량의 하루'),
              DISTANCE_BASIS.get(fields.get('basis'),'거리 구분 확인 중'))]
    if 'distance' in fields:
        inputs.append(EquationValue('하루 거리',_range(fields['distance'])+' km/일'+(' · 공개 매뉴얼' if 'distance' in references else '')))
    short_source = {'avoided':' · KIST·대전 대용', 'day_cost':' · 울산항 계약 대용'}
    for keys,title in ((('share','deadhead'),'청소·공차 구분'),(('day_cost','cost_rate','fixed'),'비용 단가'),
                       (('avoided','work_emit','travel_emit'),'PM10 감축·배출계수'),(('days',),'작업일수')):
        items = []
        for key in keys:
            if key in fields:
                label,unit = LABELS[key]
                value = _n(fields[key],0 if unit.startswith('원') else 8)
                items.append(f'{label} {value} {unit}'+(short_source[key] if key in references else ''))
        if items:
            inputs.append(EquationValue(title,' · '.join(items)))
    equations = []
    outputs = [EquationValue(row['label'],f"{row['value']} {row['unit']}") for row in result['metrics']]
    if 'avoided' in references:
        effect = effect_reference()
        equations.append(EquationValue('거리당 PM10 대용계수',
            f"{_n(effect['annual_kg'])} ÷ {_n(effect['annual_km'])} ≈ {_n(effect['value'],8)} kg/km"))
    if 'day_cost' in references:
        cost = cost_reference()
        equations.append(EquationValue('일당 임차비 대용',f"{_n(cost['contract'])} ÷ {cost['days']} ≈ {_n(cost['value'],0)} 원/일"))
    if rows:
        pair = lambda key: ' / '.join(_n(row[key],4) for row in rows)
        if None not in [row['work'] for row in rows]:
            if fields['basis']=='total':
                expression = f"({_range(fields['distance'])}) × {_n(fields['share'])}% = {pair('work')} km/일"
            else:
                origin = '공개 매뉴얼' if 'distance' in references else '입력한 청소 거리'
                expression = f"{pair('work')} km/일 · {origin}"
            equations.append(EquationValue('실제 청소 거리',expression))
        if rows[0]['cost'] is not None and 'day_cost' not in references:
            if 'day_cost' in fields:
                text = f"{_n(fields['day_cost'])} 원/일 · 동일 일당"
            else:
                fixed = ' + '+_n(fields['fixed']) if 'fixed' in fields else ''
                text = f"({pair('total')}) × {_n(fields['cost_rate'])}{fixed} = {pair('cost')} 원/일"
            equations.append(EquationValue(_cost_label(fields),text))
        if rows[0]['gross'] is not None:
            equations.append(EquationValue('재비산 PM10 감축',f"({pair('work')}) × {_n(fields['avoided'],8)} ≈ {pair('gross')} kg/일"))
        if rows[0]['net'] is not None:
            if not any(row['travel'] for row in rows):
                travel = ' · 공차 0km'
            else:
                travel = f" − ({pair('travel')}) × {_n(fields['travel_emit'],5)}"
            work = f" − ({pair('work')}) × {_n(fields['work_emit'],5)}" if any(row['work'] for row in rows) else ''
            equations.append(EquationValue('순감축(kg/일)',f"{pair('gross')}{work}{travel} → {pair('net')}"))
        if 'days' in fields:
            for key,label in (('cost','기간 비용'),('gross','기간 재비산 감축'),('net','기간 순감축')):
                if rows[0][key] is not None:
                    equations.append(EquationValue(label,f"({pair(key)}) × {fields['days']:.0f}일"))
    if question := missing(declared)[1]:
        outputs.append(EquationValue('추가 입력',question))
    return inputs,equations or [EquationValue('비용·효과','거리 구분 확인 → 작업·공차 거리 × 입력 단가·계수')],outputs
