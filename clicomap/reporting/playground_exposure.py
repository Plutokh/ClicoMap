"""Render playground exposure comparisons with their applied conditions."""

from clicomap.planning.playground_exposure import CONCENTRATIONS, SPECS, assess, missing
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'playground_exposure'
TITLE = '학교 운동장 표면 개선·이용시간 비교'
STUDY = dict(title='국내 학교 2곳의 운동장·교실 농도 현장 연구',
             url='https://pmc.ncbi.nlm.nih.gov/articles/PMC10882030/',
             scope='2022년 4월 경기·서울 학교의 장소별 농도. 대상 학교 표면 교체의 정책 효과는 제공하지 않음.')
EPA = dict(title='미국 EPA · Exposure Factors Handbook §1.10.1',
           url='https://www.epa.gov/system/files/documents/2025-01/efh-chapter01_508_0.pdf',
           scope='활동시간 농도를 이용한 시간적분 노출의 정의')
SENSORS = dict(title='미국 EPA · 대기 센서 배치와 병행 측정 안내',
               url='https://www.epa.gov/air-sensor-toolbox/guide-siting-and-installing-air-sensors',
               scope='같은 입경·평균시간·시간대·기기 및 배치 조건 확인')
HOURS = '학생·시간'
UNIT = 'µg·학생·h/m³'
LABELS = {'surface':'표면 개선안 노출지표 감소', 'restriction':'시간 제한안 건조일 노출지표 감소',
          'lost':'건조일 운동장 이용 감소', 'net':'대체활동 포함 노출지표 감소', 'difference':'운동장 − 정문 농도'}
PLANS = {'baseline':'기준안','surface':'표면 개선안','restriction':'건조일 시간 제한안'}
METHOD = ('같은 평가기간과 참여 학생 수를 적용합니다. 표면 개선안은 이용시간을 유지하고, 시간 제한안은 건조일에만 줄입니다. '
          '노출지표는 활동시간 평균 농도에 학생·시간을 곱한 값입니다.')
BOUNDARY = ('운동장 밖에서 보낸 시간은 대체 장소의 농도와 이동한 시간이 확인될 때 반영합니다. '
            '지표는 활동시간대의 농도와 이용량을 함께 보여주며 흡입량·건강효과·대기 중 배출 질량은 별도입니다.')
MONITOR = ('학생이 운동장을 쓰는 시간의 노출에는 운동장 센서 자료를 우선합니다. 정문 센서는 출입구·도로 주변 상황을 따로 보여줍니다. '
           '두 값을 비교하려면 같은 날·시간대·입경·평균시간과 장비 조건을 맞추고, 차이의 원인을 판단하려면 풍향·교통·활동 기록을 함께 봐야 합니다.')
NOT_BANNED = '전면 이용 금지 제외'


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode, work = fields['mode'], assess(fields)
    active = ('yard_sensor','gate_sensor') if mode=='monitor' else tuple(
        key for key in SPECS if key not in ('yard_sensor','gate_sensor')
        and (mode=='compare' or key not in ('dry_surface','other_surface','other_base','other_days')))
    inputs = []
    for key in active:
        if key not in fields:
            continue
        label,unit = SPECS[key]
        basis = '사용자 입력 · 활동시간 관측 또는 가정' if key in CONCENTRATIONS else '사용자 입력 · 운영 조건'
        inputs.append(_input(label,fields[key],unit,basis))
    for key,label in (('pollutant','입경'),('region','대상 지역')):
        if key in fields:
            inputs.insert(0,_input(label,fields[key]))
    metrics, tables = [], {}

    def metric(key,value,unit,basis):
        if value is not None:
            metrics.append(_metric(LABELS[key],value,unit,basis))

    if mode=='monitor':
        if fields.get('pair'):
            inputs.append(_input('측정 조건','같은 날·시간대·입경·평균시간',basis='사용자 확인'))
        metric('difference',work['pair'],'µg/m³','같은 조건의 지점 차이')
        summary = MONITOR if work['pair'] is None else f"동시간대 {fields['pollutant']} 운동장 − 정문은 {n(work['pair'])}µg/m³입니다. "+MONITOR
        tables['측정 위치와 사용 범위'] = [
            {'위치':'운동장','적용':'학생들이 실제 활동하는 수용점의 농도'},
            {'위치':'정문','적용':'정문 주변 노출 및 인접 도로 영향 확인'},
        ]
    else:
        if fields.get('keep_open'):
            inputs.append(_input('이용 조건',NOT_BANNED,basis='사용자가 명시한 운영 제약'))
        if work['assumed']:
            inputs.append(_input(SPECS['dry_restriction'][0],work['dry_after'],'µg/m³','사용자 선택 가정 · 기준 건조일 농도 유지'))
        if fields.get('relocate'):
            inputs.append(_input('대체 범위','줄인 이용시간 전부 이동',basis='사용자 선택 가정'))
        if mode=='compare':
            metric('surface',work['surface_drop'],UNIT,'동일 참여·운영시간의 시나리오 차이')
        metric('restriction',work['yard_drop'],UNIT,'건조일의 운동장 활동시간과 농도 차이')
        metric('lost',work['lost'],HOURS,'건조일 운동장에서 줄어든 이용량')
        metric('net',work['net_drop'],UNIT,'전부 이동 시 대체 장소 노출을 포함한 건조일 차이')
        cases = PLANS if mode=='compare' else {key:PLANS[key] for key in ('baseline','restriction')}
        use, exp = ('use','exposure') if mode=='compare' else ('dry_hours','dry_exposure')
        rows = []
        for key,name in cases.items():
            values = work['plans'][key]
            rows.append({'대안':name,'운동장 이용 (학생·시간)':values[use],
                         '운동장 노출지표 (µg·학생·h/m³)':values[exp]})
        tables['기간별 이용량·노출지표' if mode=='compare' else '건조일 이용량·노출지표'] = rows
        summary = METHOD
        if metrics:
            summary = ' · '.join(f"{item['label']} {n(item['value'])} {item['unit']}" for item in metrics)+'.'
            if work['net_drop'] is None and work['lost'] not in (None,0):
                summary += ' 대체 장소 노출은 별도입니다.'
        if fields.get('keep_open'):
            summary += ' 전면 금지 없이 이용시간을 남기는 안을 평가합니다.'
    return _envelope(KIND,TITLE,summary,metrics,[],inputs,
                     dict(work=work,method=MONITOR if mode=='monitor' else METHOD,scope_pending=not metrics,
                          source_snapshot={'sources':[STUDY,SENSORS] if mode=='monitor' else [EPA,STUDY]}),
                     [BOUNDARY, '활동일을 건조일과 기타일로 중복 없이 나눕니다. 농도는 각 대안의 활동시간 평균값을 쓰고, '
                                '공개 연구 수치를 대상 학교의 개선 효과나 정문 보정값으로 적용하지 않습니다.'],
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result != build(**result['adapter_request']):
        raise ValueError('운동장 노출 계산 기록과 결과가 일치하지 않습니다.')
    return result


def columns(result):
    fields, work = result['adapter_request']['fields'], result['document']['work']
    row = EquationValue
    inputs = []
    for item in result['inputs']:
        shown = n(item['value']) if isinstance(item['value'],(int,float)) else item['value']
        suffix = ' · 기준과 동일 가정' if item['basis'].startswith('사용자 선택 가정 ·') else ''
        inputs.append(row(item['label'],f"{shown} {item['unit']}".strip()+suffix))
    stages = []
    mode = fields['mode']
    if mode=='monitor' and work['pair'] is not None:
        stages.append(row(LABELS['difference'],f"{n(fields['yard_sensor'])} − {n(fields['gate_sensor'])} = {n(work['pair'])} µg/m³"))
    elif mode!='monitor':
        base, surface, limit = work['plans'].values()

        def term(hours, concentration):
            return '0' if hours==0 else f'{n(hours)} × {n(concentration)}'

        if mode=='compare' and work['surface_drop'] is not None:
            old = f"{term(base['dry_hours'],fields.get('dry_base'))} + {term(base['other_hours'],fields.get('other_base'))}"
            new = f"{term(surface['dry_hours'],fields.get('dry_surface'))} + {term(surface['other_hours'],fields.get('other_surface'))}"
            stages.extend((row('기준안 → 표면 개선안',f"({old}) → ({new})"),
                           row(LABELS['surface'],f"{n(base['exposure'])} − {n(surface['exposure'])} = {n(work['surface_drop'])} {UNIT}")))
        if work['lost'] is not None:
            d,s,b,r = (fields.get(key) for key in ('dry_days','students','base_minutes','restricted_minutes'))
            factor = f'{n(d)} × {n(s)} × ({n(b)} − {n(r)}) ÷ 60' if None not in (d,s,b,r) else '0'
            stages.append(row(LABELS['lost'],f"{factor} = {n(work['lost'])} {HOURS}"))
        if work['yard_drop'] is not None:
            start = term(base['dry_hours'],fields.get('dry_base'))
            end = term(limit['dry_hours'],work['dry_after'])
            stages.append(row(LABELS['restriction'],f"({start}) − ({end}) = {n(work['yard_drop'])} {UNIT}"))
        if work['net_drop'] is not None:
            stages.append(row(LABELS['net'],f"{n(work['yard_drop'])} − ({n(work['lost'])} × {n(fields['replacement'])}) = {n(work['net_drop'])} {UNIT}"))
    outputs = [row(item['label'],f"{n(item['value'])} {item['unit']}") for item in result['metrics']]
    return (inputs or [row('검토 대상','같은 운동장과 방과후 학생 집단')],
            stages or [row('검토 기준',result['document']['method'])],
            outputs or [row('다음 확인',missing(fields,work)[1] or result['summary'])])


def summary_columns(result,record):
    inputs,steps,outputs = record
    if result['adapter_request']['fields']['mode']=='monitor':
        return record
    values = {r.label:r.expression for r in inputs}
    short = {key:values[label] for key,(label,_) in SPECS.items() if label in values}
    groups = (
        ('대상',[values.get('대상 지역'),values.get('입경')]),
        ('이용일·참여',[f'{label} {short[key]}' for key,label in (('dry_days','건조'),('other_days','기타'),('students','참여')) if key in short]),
        ('하루 이용시간',[f'{label} {short[key]}' for key,label in (('base_minutes','기준'),('restricted_minutes','제한'),('min_minutes','최소')) if key in short]
         + [values.get('이용 조건')]),
        ('기준·표면안 농도',[f'{label} {short[key]}' for key,label in (('dry_base','기준 건조'),('other_base','기준 기타'),
                                                            ('dry_surface','표면안 건조'),('other_surface','표면안 기타')) if key in short]),
        ('제한안·대체 장소',[f'{label} {short[key]}' for key,label in (('dry_restriction','제한안 건조'),('replacement','대체 장소')) if key in short]
         + [values.get('대체 범위')]),
    )
    compact = [EquationValue(label,' · '.join(filter(None,parts))) for label,parts in groups if any(parts)]
    return compact or inputs,steps,outputs
