"""Save transit demand estimates and exhaust components as replayable results."""

from clicomap.planning.transit_demand import (ACTIVITY_INPUTS, ALTERNATIVES, SHIFT_INPUTS, activity_distances, emission_keys, estimate_shift,
                                             estimate_shift_range, exhaust_balance, exhaust_threshold,
                                             positive_threshold_actions, required_emission_keys)

from .extraction_grounding import ALIASES

SHIFT_TABLE = '환승 할인 수단 전환 과정'
EXHAUST_TABLE = '대안별 배기관 배출 수지(kg)'
DISTANCE_TABLE = '대체 통행과 추가 운행의 거리 환산'
SHIFT_OUTPUTS = {
    'baseline':'기존 이용자 비중 0% 가정',
    'displaced':'입력한 기존 이용자 비중 적용',
    'difference':'가정 변경에 따른 차이',
}
EXHAUST_OUTPUTS = {'avoided':'회피한 승용차 배출', 'added':'추가 버스 배출', 'net':'순감축'}


def format_value(value):
    if value and abs(value)<0.001:
        return f'{value:.5g}'
    return f'{value:,.5f}'.rstrip('0').rstrip('.')


def _shift_range(fields, question, scope, inputs, source):
    from .conversation_models import _envelope, _input, _metric

    values=estimate_shift_range(fields)
    given='shift_car_share_range' in fields
    basis='사용자 입력 범위' if given else '미입력 · 가능한 전환 비중 0~100% 적용'
    share='~'.join(map(format_value,values['share']))
    low, high=map(format_value,values['displaced'])
    inputs.extend(_input(label,fields[key],unit,source=source) for key,(label,unit) in SHIFT_INPUTS.items() if key in fields)
    inputs.append(_input('나머지 중 승용차 전환 비중 범위',share,'%',basis=basis,source='질문·후속 응답' if given else '비율 정의의 하한·상한'))
    metrics=[_metric(label,value,'건',basis=basis) for label,value in zip(('대체 차량통행 하한','대체 차량통행 상한'),values['displaced'])]
    rows=[{'승용차 전환 비중(%)':s,'대체 통행(건)':n} for s,n in zip(values['share'],values['displaced'])]
    document={'source_snapshot':{'sources':[]},'results':values,'evaluation':'share_range','range_basis':basis,
              'method':'기존 대중교통을 제외한 인통행에 전환 비중의 두 끝값을 적용하고 평균 승차 인원으로 나눕니다.'}
    assumption='입력한 비중 범위' if given else '전환 비중이 미확인이라 0–100%를 적용한 범위'
    summary=f'{scope}에서 대체 차량통행은 {low}–{high}건입니다. {assumption}입니다.'
    notes=['이 범위는 비중 경계의 조건부 결과입니다. 관측이나 확률·신뢰구간으로 해석할 수 없습니다.',
           '전체 인통행은 환승에 따른 태그 중복을 정리한 횟수여야 합니다. 이전 이동수단 조사로 전환 비중을 좁힐 수 있습니다.']
    return _envelope('transit_shift','환승 할인 · 승용차 전환 가능 범위',summary,metrics,rows,inputs,document,notes,
                     adapter_request={'fields':fields,'question':question},tables={SHIFT_TABLE:rows})


def _distance_rows(fields,distances,inputs,source):
    from .conversation_models import _input

    rows=[]
    for key,parts in distances.items():
        action = ALTERNATIVES[key]
        for vehicle,data in parts.items():
            car = vehicle=='car'
            count = sum(data['counts']) if car else data['count']
            mean_key = 'car_trip_km' if car else 'bus_run_km'
            mean_label,mean_unit = ACTIVITY_INPUTS[mean_key]
            inputs.append(_input(f'{action} · '+('대체 차량통행' if car else '추가 버스 운행'),count,'건' if car else '회',source=source))
            if f'emission_{key}_{mean_key}' in fields:
                inputs.append(_input(f'{action} · {mean_label}',data['mean'],mean_unit,source=source))
            rows.append({'대안':action,'구분':'회피 승용차' if car else '추가 버스','합계 차량통행·회차':count,
                         '평균 거리(km)':data['mean'] if car or count>0 else None,'누적 거리(km)':data['distance']})
    return rows


def _exhaust_thresholds(fields, question, scope, inputs, source, actions, *, effective, distances):
    from .conversation_models import _envelope, _input, _metric

    species=fields['emission_species']
    if species not in ALIASES:
        raise ValueError('검토 물질을 확인해 주세요.')
    values={key:exhaust_threshold(effective,key) for key in actions}
    inputs.append(_input('검토 물질',species,source='사용자 입력'))
    inputs.extend(_input(f'{action} · {label}',fields[key],unit,source=source)
                  for key,(action,label,unit) in emission_keys(fields).items()
                  if action in [ALTERNATIVES[name] for name in actions] and key in fields)
    metrics=[_metric(f'{ALTERNATIVES[key]} · {label}',row[name],unit)
             for key,row in values.items() for name,label,unit in (('avoided','회피한 승용차 배출','kg'),('break_even','순감축 0인 버스 거리','km'))]
    rows=[{'대안':ALTERNATIVES[key],'회피한 승용차 배출(kg)':row['avoided'],'순감축 0인 버스 거리(km)':row['break_even'],
           '순배출 판정':'추가 버스 주행거리 필요'} for key,row in values.items()]
    labels=', '.join(f"{ALTERNATIVES[key]} {format_value(row['break_even'])}km" for key,row in values.items())
    summary=f'{scope}의 {species} 배기관 배출에서 순감축이 0이 되는 추가 버스 거리는 {labels}입니다. 실제 추가 거리를 입력하면 순배출을 계산합니다.'
    notes=['아래쪽 거리는 순감축, 위쪽 거리는 순증가이며 경계에서는 회피량과 추가 배출이 같습니다.',
           '표에 나온 대안의 입력으로 계산한 경계입니다. 배기관 이외의 배출과 농도·건강 영향에는 별도 근거가 필요합니다.']
    document={'source_snapshot':{'sources':[]},'results':values,'evaluation':'emission_threshold',
              'method':'회피할 승용차 배출(g)을 버스의 거리당 배출(g/km)로 나눠 순감축이 0인 거리를 구합니다.'}
    tables = {EXHAUST_TABLE:rows}
    if distances:
        document['distance_derivation'] = distances
        tables[DISTANCE_TABLE] = _distance_rows(fields,distances,inputs,source)
    return _envelope('transit_emission','대중교통 · 순배출이 바뀌는 버스 거리',summary,metrics,rows,inputs,document,notes,
                     adapter_request={'fields':fields,'question':question},tables=tables)


def build(fields, question):
    from .conversation_models import _envelope, _input, _metric

    scope = f"{fields['region_name']} · {fields['years']}년"
    inputs = [_input('지역',fields['region_name']),_input('평가 기간',fields['years'],'년')]
    source = '사용자 입력 · 지역·기간 일치 여부는 제공 자료로 확인'
    if 'budget_krw' in fields:
        inputs.append(_input('제시 예산',fields['budget_krw'],'원',source='비교 범위에 제시한 예산'))
    doc = {'source_snapshot':{'sources':[]}}
    detail_tables = {}
    if fields['transit_mode']=='shift':
        if 'shift_car_share' not in fields:
            return _shift_range(fields,question,scope,inputs,source)
        kind,title,table = 'transit_shift','환승 할인 · 승용차 전환 추정',SHIFT_TABLE
        values = estimate_shift(fields)
        summary = (f"{scope}의 입력 가정에서 승용차 대체 통행은 약 {format_value(values['displaced'])}건입니다. "
                   f"기존 대중교통 이용자 비중을 0%로 둘 때와의 차이는 {format_value(values['difference'])}건입니다.")
        inputs.extend(_input(label,fields[key],unit,source=source) for key,(label,unit) in SHIFT_INPUTS.items())
        metrics = [_metric(label,values[key],'건') for key,label in SHIFT_OUTPUTS.items()]
        rows = [{'변환 단계':label,'값':values[key],'단위':unit} for key,label,unit in (
            ('remaining','기존 대중교통을 제외한 이용 인통행','인통행'),
            ('car_people','그중 승용차에서 전환한 인통행','인통행'),
            *( (key,label,'건') for key,label in SHIFT_OUTPUTS.items() ),
        )]
        doc.update(method='전환 전 승용차 탑승 인원으로 나눠 인통행을 차량통행으로 환산합니다.',results=values)
        notes = ['같은 기간의 이용 인통행·이전 이동수단 조사·평균 차량 탑승 인원을 쓰는 조건부 추정입니다.',
                 '이용 인통행은 한 번의 이동을 한 건으로 집계해야 합니다. 환승으로 생긴 중복 승차 태그는 사전에 정리해야 합니다.',
                 '0% 비교에서는 기존 대중교통 비중만 바꾸고 다른 입력을 고정합니다. 정책 효과 관측과 비용 분석에는 별도 자료가 필요합니다.']
    else:
        effective, distances = activity_distances(fields)
        if required_emission_keys(effective).keys()-effective.keys() and (actions:=positive_threshold_actions(effective)):
            return _exhaust_thresholds(fields,question,scope,inputs,source,actions,effective=effective,distances=distances)
        values = exhaust_balance(effective,ALIASES)
        kind,title,table = 'transit_emission','대중교통 · 승용차와 버스 배기관 배출',EXHAUST_TABLE
        species = fields['emission_species']
        inputs.append(_input('검토 물질',species,source='사용자 입력'))
        inputs.extend(_input(f'{action} · {label}',fields[key],unit,source=source)
                      for key,(action,label,unit) in emission_keys(fields).items() if key in fields)
        metrics = [_metric(f"{row['label']} · {label}",row[key],'kg') for row in values.values()
                   for key,label in EXHAUST_OUTPUTS.items()]
        rows = []
        for key,row in values.items():
            threshold, factor = row['break_even'], fields.get(f'emission_{key}_bus_factor')
            display = f'{format_value(threshold)} km' if threshold is not None else ('버스 계수 미입력' if factor is None else '버스 계수 0 g/km')
            rows.append({'대안':row['label'],'물질':species,**{label:row[name] for name,label in EXHAUST_OUTPUTS.items()},
                         '순감축 0이 되는 추가 버스 거리':display})
        def outcome(value):
            return (f'{format_value(value)}kg 순감축' if value>0 else
                    f'{format_value(abs(value))}kg 순증가' if value<0 else '순변화 0kg')
        summary = f'{scope}의 {species} 배기관 배출은 ' + ', '.join(
            f"{row['label']} {outcome(row['net'])}" for row in values.values())+'입니다.'
        doc.update(method='줄어든 승용차 km × 승용차 계수에서 추가 버스 km × 버스 계수를 빼고, 1,000으로 나눠 kg으로 바꿉니다.',results=values)
        if distances:
            doc['distance_derivation'] = distances
            detail_tables[DISTANCE_TABLE] = _distance_rows(fields,distances,inputs,source)
        notes = ['각 대안에서 같은 기간·지역에 줄거나 늘어난 차량 총 주행거리와 해당 차량군의 배기관 배출계수를 입력합니다.',
                 '주행거리 변화가 0이면 해당 차량의 배출 변화도 0입니다. 추가 버스가 1km당 배출하는 양을 알 때만 손익분기 거리를 표시합니다.',
                 '배기관 계산에는 비배기관 먼지·대기농도·건강편익·비용이 포함되지 않습니다.']
    return _envelope(kind,title,summary,metrics,rows,inputs,doc,notes,
                     adapter_request={'fields':fields,'question':question},tables={table:rows,**detail_tables})
