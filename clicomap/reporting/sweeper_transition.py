"""Expose the substitutions behind the same shift, equipment and cost comparison."""

from clicomap.planning.sweeper_transition import (
    BRUSH_BUDGET, CALTRANS, CHUNGJU, COLD, INVENTORY, LOGS, MODES, SPECS, assess, chungju,
)
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'sweeper_transition'
TITLE = '공공 청소차 저감장치·전기차 비교'
METHOD = '같은 작업일에서 비청소 이동, 장치를 끈 공회전, 청소장치 가동을 따로 계산합니다.'
ACTIVITY = '총거리는 거리계로, 청소장치가 켜진 거리와 시간은 장치 신호와 GPS 시각을 맞춰 확인합니다. 정차 중 가동시간도 장치 시간에 포함합니다.'


def _proof(fields,work):
    rows = {}

    def put(key,label,value,unit,formula,basis):
        shown = n(value)
        sign = '=' if float(shown.replace(',',''))==value else '≈'
        rows[key] = dict(label=label,value=value,unit=unit,expression=f'{formula} {sign} {shown} {unit}',basis=basis)

    if work['travel_distance'] is not None:
        put('travel_distance','비청소 이동거리',work['travel_distance'],'km',f"{n(fields['km'])} − {n(fields['work_km'])}",
            '같은 하루의 차량 총거리에서 청소장치를 켠 거리를 뺀 값')
    if 'work' in fields:
        put('work_hours','청소장치 가동시간',fields['work']*60,'분',f"{n(fields['work'])} × 60",'작동시간 기록에서 독립적으로 환산')
    if species:=fields.get('species'):
        components = {}
        for key,label in MODES.items():
            value = work['base'][key]
            if value is not None:
                q,c = work['quantities'][key],work['coefficients'][key]
                formula = f'{n(q)} × {n(c)}' if c is not None else '활동량 0'
                put(key,label+' 직접 '+species,value,'g/일',formula,'기존 경유차 · 구간 간 중복 제외')
            if work['remaining'][key] is not None:
                pct=fields.get(key+'_pct')
                formula = f"{n(value)} × (1 − {n(pct)}%)" if pct is not None else '기존 구간 배출 0'
                put(key+'_remaining',label+' 장치 후 직접 '+species,work['remaining'][key],'g/일',formula,'같은 운전 상태에 해당 감축률 적용')
                components[key] = formula if value else '0'
        if work['baseline'] is not None:
            put('baseline','기존차 직접 '+species,work['baseline'],'g/일',' + '.join(n(work['base'][key]) for key in MODES),'세 구간 합산')
        if work['retrofit'] is not None:
            put('retrofit','저감장치안 직접 '+species,work['retrofit'],'g/일',' + '.join(components.values()),'장치 적용 후 세 구간 합산')
        put('electric','전기차 배기관 '+species,0,'g/일','완전 전기식 구동과 청소장치 0','같은 작업량 · 발전과 도로 재비산 별도')
        if work['grid'] is not None:
            put('grid','전력 생산 간접 '+species,work['grid'],'g/일',f"{n(fields['grid_kwh'])} × {n(fields['grid_coeff'])}",'청구 kWh와 소비단 전력계수')
    for key,label,amount,price in (('electricity_cost','전기차 하루 전력 변동비','grid_kwh','grid_price'),
                                  ('diesel_cost','저감장치안 하루 경유비','diesel_litres','diesel_price')):
        if work[key] is not None:
            put(key,label,work[key],'원/일',f'{n(fields[amount])} × {n(fields[price])}','입력한 같은 작업일의 에너지 사용량과 단가')
    for key in ('retrofit_cost','electric_cost'):
        if key in fields:
            put(key,SPECS[key][0],fields[key],'원',n(fields[key]),'사용자 입력 초기비 · 일 운영비와 별도')
    battery = work['battery']
    if battery['stop'] is not None:
        formula = f"{fields['charges']} × ({fields['charge_min']} + {fields['overhead']})" if fields['charges'] else '충전 횟수 0'
        put('stop','충전·대기 총시간',battery['stop'],'분',formula,'교대 중 충전, 이동과 대기 합계')
    if battery['available'] is not None:
        put('available','남은 운행·청소시간',battery['available'],'분',f"max(0, {n(fields['shift'])} − {n(battery['stop'])})",'교대시간에서 중단시간을 공제')
    if battery['gap'] is not None:
        put('gap','시간표상 작업 부족',battery['gap'],'분',f"max(0, {n(fields['need_min'])} − {n(battery['available'])})",'예정 작업시간 대비 하한')
    if battery['unmet'] is not None:
        parts = [f"max(0, {n(row['demand'])} − {n(row['start'])})" for row in battery['segments']]
        formula = ' + '.join(parts) if len(parts)<=3 else f"{len(parts)}개 구간별 부족의 합"
        put('unmet','충전 사이 미충족 에너지',battery['unmet'],'kWh',formula,'구간별 작업 수요와 시작 에너지 비교')
    if battery['minimum'] is not None:
        minimum = battery['minimum']
        formula = (f"{minimum-1}분에 {n(battery['previous_shortage'])}kWh 부족 → 부족이 처음 0인 회당 분"
                   if minimum else '출발 에너지로 모든 구간 충족')
        put('minimum','에너지 기준 최소 충전',minimum,'분/회',formula,'매회 같은 분으로 충전, 1분 단위')
    if battery['maximum'] is not None and battery['maximum']>=0:
        put('maximum','교대 기준 최대 충전',battery['maximum'],'분/회',
            f"floor(({n(fields['shift'])} − {n(fields['need_min'])}) ÷ {fields['charges']} − {fields['overhead']})",
            '같은 길이로 충전하면서 예정 작업을 끝낼 수 있는 한도')
    preferences = {
        'direct':('baseline','retrofit','electric','travel','idle','work'),
        'charging':('gap','unmet','minimum','maximum','stop','available') if battery['unmet'] is not None else ('gap','stop','available'),
        'activity':('travel_distance','work_hours'),
        'layers':('retrofit','grid','diesel_cost','electricity_cost','baseline','electric','travel','idle','work'),
    }[fields['view']]
    return rows,[rows[k] for k in preferences if k in rows][:4]


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope,_input,_metric

    work = assess(fields)
    view = fields['view']
    proofs, shown = _proof(fields,work)
    summary = ' · '.join(f"{r['label']} {n(r['value'])} {r['unit']}" for r in shown)+'.' if shown else METHOD
    if view=='activity':
        summary = ACTIVITY+' '+summary
    elif view=='charging':
        battery = work['battery']
        if battery['gap'] is not None and battery['gap']==0 and battery['unmet'] is None:
            summary += ' 교대 시간은 맞지만, 다음 충전까지 배터리가 버티는지 확인하려면 구간별 에너지가 필요합니다.'
        elif battery['unmet'] is not None and battery['unmet']>0:
            first = next(row['segment'] for row in battery['segments'] if row['unmet']>0)
            summary += f' 배터리는 {first}번 구간에서 처음 부족합니다.'
        if battery['minimum'] is not None and battery['maximum'] is not None and battery['minimum']>battery['maximum']:
            summary += ' 매번 같은 길이로 충전하면 이 일정에서 시간과 에너지를 동시에 맞추기 어렵습니다.'
    elif fields.get('outside_dust'):
        summary += ' 도로 재비산 효과를 분리했습니다.'
    if view in ('direct','layers') and fields.get('reference') and fields.get('species')=='NOx':
        summary += ' 적용한 실도로 참고값은 미국 Caltrans 시험의 NOx입니다.'
    if view=='direct' and work['retrofit'] is not None and fields.get('species'):
        remaining = work['retrofit']
        summary = (f"같은 작업량에서 완전 전기식의 배기관 {fields['species']}가 저감장치안보다 하루 {n(remaining)}g 적습니다. "
                   if remaining else '같은 작업량에서 두 안의 입력 조건상 배기관 배출은 모두 0입니다. ')+summary
    sources = [INVENTORY]
    if view=='charging':
        sources.append(COLD)
    if chungju(fields.get('place')):
        sources.extend((CHUNGJU,LOGS))
    inputs = [_input('대상 지역',fields['place'])] if fields.get('place') else []
    inputs += [_input(label,fields[key],unit) for key,(label,unit,_) in SPECS.items() if key in fields]
    if 'species' in fields:
        inputs.append(_input('대상 물질',fields['species']))
    if 'demands' in fields:
        inputs.append(_input('충전 사이 구간별 필요 에너지',' / '.join(n(x) for x in fields['demands']),'kWh'))
    if fields.get('outside_dust'):
        inputs.append(_input('계산 경계','도로 재비산 별도',basis='사용자 확인'))
    if fields.get('reference') and fields.get('species')=='NOx':
        sources.append(CALTRANS)
        keys = {'travel':'travel_hour_coeff' if work['travel_by_hour'] else 'travel_coeff','idle':'idle_coeff','work':'work_coeff'}
        for key,spec in keys.items():
            if spec not in fields and work['coefficients'][key] is not None:
                inputs.append(_input(SPECS[spec][0],work['coefficients'][key],SPECS[spec][1],basis='Caltrans 실도로 대용값',source=CALTRANS['url']))

    notes = [
        '배기관 직접 효과는 동일한 차량 한 대와 하루의 동일 작업량을 전제로 합니다. 충전으로 작업량이 달라지면 대체 차량과 잔여 작업의 배출이 별도입니다.',
        '청소장치 가동 중 계수는 차량 전체를 측정한 값으로, 가동 중 이동·정차를 포함합니다. 비청소 이동과 장치를 끈 공회전만 다른 항에 넣습니다.',
        '완전 전기식의 배기관 배출은 0으로 계산합니다. 전력 생산, 타이어·브레이크 마모, 도로 재비산 및 청소로 줄어든 먼지는 각각 다른 경계입니다.',
        '전력 변동비와 경유비는 하루 기준이며, 전기 기본요금과 장치·차량 구매비, 정비비 총액은 별도입니다.',
        '한파 사용가능 에너지는 보존할 예비량을 뺀 값입니다. 충전 전력은 배터리에 실제로 들어가는 평균 전력이고, 시간표와 에너지 분석은 같은 계획을 각각 검사합니다.',
    ]
    if chungju(fields.get('place')):
        notes.append('충주시의회에 설명한 2026 본예산 노면청소차 청소솔 총액은 2,000만 원입니다. 차량별 단가나 지급 실적은 별도입니다.')
    if CALTRANS in sources:
        notes.append('Caltrans PEMS 표 8-1의 경유 시험 차량 구간별 중앙값입니다. 충주 차량의 관측값과 저감장치 효율은 별도 자료가 필요합니다.')
    tables = {}
    if proofs:
        tables['수치 대입'] = [{'지표':r['label'],'대입식':r['expression'],'적용 근거':r['basis']} for r in proofs.values()]
    if view in ('direct','layers') and fields.get('species'):
        tables['구간별 배기관'] = [{'구간':MODES[key],'기존(g/일)':work['base'][key],'장치 적용(g/일)':work['remaining'][key],'완전 전기식(g/일)':0} for key in MODES]
    if view=='activity':
        tables['원장 대조'] = [{'항목':'차량 총 주행거리','기록':'거리계·GPS 전체 이동'},
                              {'항목':'청소장치 켠 거리','기록':'GPS와 장치 ON/OFF 시각 대조'},
                              {'항목':'실제 청소장치 가동 시간','기록':'장치 ON/OFF 시간 적산 · 정차 가동 포함'}]
    if work['battery']['segments'] and view=='charging':
        tables['충전 사이 에너지'] = [{'구간':r['segment'],'시작(kWh)':r['start'],'작업 수요(kWh)':r['demand'],'미충족(kWh)':r['unmet'],
                                   '뒤 충전 유입(kWh)':r['received'],'남은 에너지(kWh)':r['end']} for r in work['battery']['segments']]
    if chungju(fields.get('place')) and view=='layers':
        tables['충주 공개 예산 참고'] = [{'항목':'2026 본예산 노면청소차 청소솔','시 전체 편성 설명(원)':BRUSH_BUDGET,'적용 범위':'개별 차량 또는 하루 변동비에 합산하지 않음'}]
    return _envelope(KIND,TITLE,summary,[_metric(r['label'],r['value'],r['unit'],r['basis']) for r in shown],[],inputs,
        dict(work=work,proof=shown,method=METHOD,scope_pending=not shown,source_snapshot={'sources':sources}),notes,
        adapter_request=dict(question=question,fields=fields),tables=tables)


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('청소차 계산 기록과 적용값이 일치하지 않습니다.')
    return result


def columns(result):
    view = result['adapter_request']['fields']['view']
    prefixes = {
        'direct': [('계산 대상',('대상','계산 경계')),('분리한 활동',('차량 총','비청소 이동 시간','청소장치 켠','장치 정지 공회전','청소장치 가동')),('저감 조건',('비청소 이동 장치','공회전 장치'))],
        'activity': [('비교할 작업일',('대상',)),('거리와 시간',('차량 총','청소장치 켠','청소장치 가동'))],
        'charging': [('일정',('대상','교대 중','회당','하루 교대','예정 이동')),('한파 조건',('한파','충전 사이'))],
        'layers': [('계산 대상',('대상','계산 경계')),('활동과 장치',('차량 총','비청소 이동 시간','장치 정지 공회전','청소장치 가동','공회전 장치')),('청구량·단가',('같은 작업일','소비단','전력 변동','저감장치안 하루','경유 단가'))],
    }[view]
    applied = []
    for label, starts in prefixes:
        matching = [f"{r['label']} {n(r['value']) if type(r['value']) in (int,float) else r['value']} {r['unit']}".strip()
                    for r in result['inputs'] if r['label'].startswith(starts)]
        if matching:
            applied.append(EquationValue(label,' · '.join(matching)))
    shown = result['document']['proof']
    guide = {'direct':METHOD,'activity':ACTIVITY,'charging':'운행·청소시간과 충전·대기를 합쳐 하루 교대 시간을 대조한 뒤 각 구간의 에너지를 검산합니다.','layers':METHOD}[view]
    return (applied or [EquationValue('비교 조건',TITLE)],
            [EquationValue(r['label'],r['expression']) for r in shown] or [EquationValue('계산 규칙',guide)],
            [EquationValue(r['label'],f"{n(r['value'])} {r['unit']}") for r in shown] or [EquationValue('검토 상태','계산 조건 확인 중')])
