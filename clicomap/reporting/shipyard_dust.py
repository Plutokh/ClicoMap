"""Render source emissions, costs and comparable receptor observations."""

from clicomap.planning.shipyard_dust import ACTIVITY_UNITS,RATE_UNITS,SPECS,assess,missing,wind_activity

from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'shipyard_dust'
TITLE = '수리조선소 연마 먼지'
METHOD = '연마 작업량에서 실외 배출을 계산하고, 작업자·주민의 농도는 각각 대응하는 관측으로 비교합니다.'
LAW = dict(title='대기환경보전법 시행규칙 별표 14 제9호 · 야외 연마',
           url='https://www.law.go.kr/LSW/flDownload.do?bylClsCd=110201&flSeq=161728003&gubun=')
LOCAL = dict(title='부산광역시 · 영도 스마트수리조선지원센터 개소',
             url='https://www.busan.go.kr/nbtnewsBU/1624183')
EPA = dict(title='미국 EPA AP-42 §13.2.6 표 13.2.6-1 · 연강 모래 분사',
           url='https://www.epa.gov/sites/default/files/2020-10/documents/13.2.6_abrasive_blasting.pdf')
KOSHA = dict(title='안전보건공단 · 작업환경측정 결과표 작성요령과 개인시료채취',
             url='https://www.kosha.or.kr/kosha/data/musculoskeletalPreventionData_D.do?articleNo=296456&attachNo=166994&mode=download')
SENSORS = dict(title='미국 EPA 대기 센서 안내서 · 측정 위치와 병행 비교',
               url='https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P1017AWL.TXT')
OBSERVATION = {
    'worker':('작업자 개인측정','같은 유사노출군·채취방법·입경·평균시간'),
    'resident':('주민 지점측정','같은 위치·높이·입경·평균기간, 상풍·풍향과 배경 대조'),
}
NOTES = {
    'relocate':'같은 양의 연마 작업을 비교합니다. 기존 야외 집진·방진 조건을 기준으로 두며, 옥내의 미포집분과 집진기 통과분의 실외 경로를 각각 계산합니다.',
    'wind':'기존 기준에서 이미 작업을 멈춘 시간은 추가 감축에서 제외합니다. 작업을 다른 시간대로 옮겼다면 그 시간대의 배출을 더합니다.',
    'monitoring':'측정 위치가 달라지면 농도 차이에 거리·높이·풍향·배경 차이가 섞입니다. 같은 장소의 재측정이 필요합니다. 계측기 차이는 같은 시각·장소의 병행 측정으로 점검합니다.',
    'exposure':'작업자는 개인 호흡영역, 주민은 같은 주거 지점의 농도 자료를 각각 비교합니다. 전후 농도 차이에는 작업과 기상·배경의 변화가 함께 들어갈 수 있습니다.',
}
WORK_STOP = ('별표 14의 야외 연마 기준은 평균풍속 8m/s 이상, 강선건조업·합성수지선건조업에는 10m/s 이상 중지를 규정합니다. '
             '현장 적용 공정·업종 및 같은 효과의 조치 적용 여부를 먼저 확인합니다.')


def _unit(label,fields):
    if label in ('활동','계수'):
        return (ACTIVITY_UNITS if label=='활동' else RATE_UNITS).get(fields.get('basis'),'')
    return label


def has_wind_shares(fields):
    return fields['mode']=='wind' and bool({'suspended_pct','catchup_pct'} & fields.keys())


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope,_input,_metric

    mode = fields['mode']
    work = assess(fields)
    move,wind,observed = (work[key] for key in ('move','wind','observed'))
    inputs = [_input(name,fields[key],_unit(unit,fields),'사용자 입력 · 현장 또는 시나리오')
              for key,(name,unit,_) in SPECS.items() if key in fields]
    sources = [LAW]
    if '영도' in fields.get('region',''):
        sources.append(LOCAL)
    if 'species' in fields:
        inputs.append(_input('배출 입경',fields['species']))
    for person,(label,_) in OBSERVATION.items():
        if size:=fields.get(person+'_size'):
            inputs.append(_input(label+' 입경',size))
    if move['reference'] is not None and 'gross_factor' not in fields:
        sources.append(EPA)
        inputs.append(_input('방지 전 연마 먼지 발생계수',move['reference'],'kg/톤',
                             'EPA 연강 모래 분사 대용 · 배출계수 등급 E',EPA['url']))
    if 'region' in fields:
        inputs.insert(0,_input('대상 지역',fields['region']))
    metrics,tables = [],{}

    def add(label,value,unit,basis='입력 조건의 모델 계산'):
        if value is not None:
            metrics.append(_metric(label,value,unit,basis))

    material = fields.get('species','먼지')
    summary = [NOTES[mode]]
    notes = [NOTES[mode]]
    for policy,outcome in (('옥내화',move),('작업중지',wind)):
        if mode in ('relocate','wind') and outcome['unit_cost'] is not None:
            tables.setdefault('첫해 양의 직접 감축 원단위',[]).append(
                {'대안':policy,'첫해 추가비용(원)':outcome['cost'],'연간 직접 감축(kg)':outcome['cut'],'원/kg':outcome['unit_cost']})
    if mode=='relocate':
        if move['cost'] is None or move['cut'] is None:
            add('기준 실외 '+material,move['before'],'kg/년')
        add('옥내화 후 실외 '+material,move['after'],'kg/년')
        add('옥내화 실외 '+material+' 감축',move['cut'],'kg/년')
        if move['cut'] is not None:
            add('옥내화 첫해 추가비용',move['cost'],'원')
            tables['실외 배출 비교'] = [
                {'대안':name,'실외 배출(kg/년)':value} for name,value in
                (('기존 야외 관리',move['before']),('옥내화',move['after']))]
        if (threshold:=move['filter_threshold']) is not None:
            if 0<=threshold<100:
                summary.append(f'포집·유출·배기가 입력한 조건일 때, 필터 제거율이 {n(threshold)}%를 넘으면 실외 배출이 줄어듭니다.')
            elif threshold>=100:
                summary.append('지정한 포집·유출·배기 조건에서는 필터 제거율만 바꿔 양의 감축을 만들기 어렵습니다.')
            else:
                summary.append('입력한 포집·유출·배기 조건만으로도 실외 배출이 줄어드는 계산입니다. 작업자 노출은 별도입니다.')
        if move['cost'] is not None or 'mask_excluded' in fields:
            summary.append('시설 이전·집진 보강·첫해 추가 운영비를 실외 감축 비용으로 봅니다. 보호구 지급비는 작업자 보호 비용으로 따로 관리합니다.')
        if move['cost'] is not None:
            tables['비용 항목'] = [{'항목':SPECS[key][0],'금액(원)':fields.get(key),'실외 감축 비용':'포함' if key!='mask' else '별도'}
                                for key in ('move_capex','filter_capex','move_opex','mask') if key in fields]
    elif mode=='wind':
        summary.append(WORK_STOP)
        add('중지안 실외 '+material+' 감축',wind['cut'],'kg/년')
        add('중지안 이후 실외 '+material,wind['after'],'kg/년')
        if wind['cut'] is not None:
            add('연내 미재배치 작업량',wind['unserved'],ACTIVITY_UNITS[fields['basis']])
        if has_wind_shares(fields) and wind['cut'] is not None and 'activity' in fields:
            completed = fields['activity']-wind['unserved']
            add('중지안 연내 완료 작업량',completed,ACTIVITY_UNITS[fields['basis']])
            if move['after'] is not None and wind['after'] is not None:
                activity_unit = ACTIVITY_UNITS[fields['basis']]
                rate_unit = RATE_UNITS[fields['basis']]
                tables['완료 작업량 기준 비교'] = [
                    {'대안':label,f'연내 완료 작업량({activity_unit})':quantity,'연간 실외 배출(kg)':outcome['after'],
                     f'완료 작업량당 실외 배출({rate_unit})':outcome['after']/quantity if quantity>0 else None}
                    for label,outcome,quantity in (('옥내화',move,fields['activity']),('작업중지',wind,completed))]
                notes.append('완료 작업량당 배출은 각 대안의 연간 배출을 해당 대안의 실제 완료 예정량으로 나눈 값입니다.')
        if move['cut'] is not None:
            tables['같은 기간 대안 비교'] = [
                {'대안':label,'실외 배출(kg/년)':calc['after'],'실외 감축(kg/년)':calc['cut'],
                 '첫해 추가비용(원)':calc['cost'],'연내 미재배치 작업량':output}
                for label,calc,output in (('옥내화',move,0),('작업중지',wind,wind['unserved']))]
            if wind['unserved']:
                notes.append('중지안의 작업량이 더 적습니다. 연간 직접 감축과 생산량 차이를 함께 읽어야 합니다.')
    else:
        sources.extend((KOSHA,SENSORS))
        tables['노출 자료의 비교 기준'] = [
            {'대상':label,'비교가 가능한 자료':basis,'전후 관측 농도 차이(µg/m³)':observed[key]}
            for key,(label,basis) in OBSERVATION.items()]
        if mode=='exposure':
            for key,(label,_) in OBSERVATION.items():
                size = ' '+fields[key+'_size'] if key+'_size' in fields else ''
                add(label+size+' 농도 차이',observed[key],'µg/m³','같은 조건의 사용자 제공 관측 · 기준 − 대안')
    if metrics:
        summary.append(' · '.join(f"{row['label']} {n(row['value'])} {row['unit']}" for row in metrics)+'.')
    if '영도' in fields.get('region',''):
        notes.append('영도 지원센터는 친환경 자동화 블라스팅을 포함한 수리조선 장비 도입 사례입니다. 특정 수리조선소의 감축률이나 집진비는 현장 자료를 확인합니다.')
    return _envelope(KIND,TITLE,' '.join(summary),metrics,[],inputs,
                     dict(work=work,method=METHOD,scope_pending=not metrics,source_snapshot={'sources':sources}),
                     notes,adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result!=build(**result['adapter_request']):
        raise ValueError('수리조선소 배출의 입력과 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    move,wind,observed = (work[key] for key in ('move','wind','observed'))
    mode = fields['mode']
    inputs,steps,outputs = [],[],[]

    def add(rows,label,expression):
        rows.append(EquationValue(label,expression))

    if mode=='relocate':
        if 'activity' in fields:
            unit = ACTIVITY_UNITS[fields['basis']]
            add(inputs,'연간 연마 작업량',f"{n(fields['activity'])} {unit}")
        if move['gross'] is not None:
            reference = ' · EPA 모래 분사 대용' if 'sand' in fields and 'gross_factor' not in fields else ''
            add(inputs,'방지 전 발생계수',n(move['gross'])+' '+RATE_UNITS[fields['basis']]+reference)
        if move['before'] is not None:
            baseline = n(move['base_factor'])
            if 'baseline_share' in fields:
                baseline = f"{n(move['gross'])} × {n(fields['baseline_share'])}%"
            add(steps,'기준 실외 배출',f"{n(fields['activity'])} × ({baseline}) = {n(move['before'])} kg/년")
        if move['after'] is not None or move['filter_threshold'] is not None:
            c,u,x = (n(fields[key])+'%' for key in ('capture','escape','exhaust'))
            f = n(fields['filter'])+'%' if 'filter' in fields else '확인 필요'
            add(inputs,'포집·제거·유출·배기',f"{c} · {f} · {u} · {x}")
        if move['after'] is not None:
            add(steps,'옥내화 실외 배출',f"{n(fields['activity'])} × {n(move['gross'])} × [(1 − {c}) × {u} + {c} × (1 − {f}) × {x}] ≈ {n(move['after'])} kg/년")
        if move['cut'] is not None:
            add(steps,'실외 감축',f"{n(move['before'])} − {n(move['after'])} ≈ {n(move['cut'])} kg/년")
        if (threshold:=move['filter_threshold']) is not None and 0<=threshold<100:
            add(steps,'실외 감축을 위한 필터 제거율',f"1 − [{n(move['base_factor'])} ÷ {n(move['gross'])} − (1 − {c}) × {u}] ÷ ({c} × {x}) = {n(threshold)}% · 초과 필요")
        if move['unit_cost'] is not None:
            costs = ' + '.join(n(fields[key]) for key in ('move_capex','filter_capex','move_opex'))
            add(steps,'첫해 비용 ÷ 양의 직접 감축',f"({costs}) ÷ {n(move['cut'])} ≈ {n(move['unit_cost'])} 원/kg")
    elif mode=='wind' and wind['cut'] is not None:
        paused,resumed = map(n,wind_activity(fields))
        activity_unit = ACTIVITY_UNITS[fields['basis']]
        add(inputs,'중지 대상·같은 해 재배치',f"{paused} · {resumed} {activity_unit}")
        if 'suspended_pct' in fields:
            annual,share = n(fields['activity']),n(fields['suspended_pct'])
            add(inputs,'중지 작업량의 기준',f"연간 {annual} {activity_unit} 중 {share}%")
            add(steps,'추가 중지 작업량',f"{annual} × {share}% = {paused} {activity_unit}")
        if 'catchup_pct' in fields:
            share = n(fields['catchup_pct'])
            add(inputs,'재배치 작업량의 기준',f"중지한 {paused} {activity_unit} 중 {share}%")
            add(steps,'같은 해 재배치 작업량',f"{paused} × {share}% = {resumed} {activity_unit}")
        add(inputs,'두 구간의 실외 배출계수',f"{n(wind['high'])} · {n(wind['low'])} {RATE_UNITS[fields['basis']]}")
        add(steps,'작업중지 직접 감축',f"{paused} × {n(wind['high'])} − {resumed} × {n(wind['low'])} = {n(wind['cut'])} kg/년")
        if wind['after'] is not None:
            add(steps,'작업중지 이후 실외',f"{n(move['before'])} − ({n(wind['cut'])}) = {n(wind['after'])} kg/년")
        add(steps,'연내 미재배치 작업량',f"{paused} − {resumed} = {n(wind['unserved'])} {activity_unit}")
        if any(row['label']=='중지안 연내 완료 작업량' for row in result['metrics']):
            add(steps,'중지안 연내 완료 작업량',f"{n(fields['activity'])} − {n(wind['unserved'])} = "
                                               f"{n(fields['activity']-wind['unserved'])} {activity_unit}")
    elif mode in ('monitoring','exposure'):
        for key,(label,basis) in OBSERVATION.items():
            if observed[key] is not None and mode=='exposure':
                before,after = (n(fields[key+'_'+side]) for side in ('before','after'))
                add(inputs,label+' 기준·대안',f"{before} · {after} µg/m³")
                add(steps,label+' 농도 차이',f"{before} − {after} = {n(observed[key])} µg/m³")
            else:
                add(inputs,label,basis)
        if mode=='monitoring':
            add(steps,'측정 지점 대조','같은 지점·입경·평균기간 확인 → 전후 농도 차이 계산')
    outputs = [EquationValue(row['label'],n(row['value'])+' '+row['unit']) for row in result['metrics']]
    if not outputs:
        add(outputs,'다음 확인',missing(fields,work)[1] or result['summary'])
    return (inputs or [EquationValue('대상',fields.get('region',TITLE))],
            steps or [EquationValue('계산 범위',NOTES[mode])],outputs)


def summary_columns(result,full):
    fields = result['adapter_request']['fields']
    wind = result['document']['work']['wind']
    if not has_wind_shares(fields) or wind['cut'] is None:
        return full

    paused,resumed = map(n,wind_activity(fields))
    activity_unit = ACTIVITY_UNITS[fields['basis']]
    rate_unit = RATE_UNITS[fields['basis']]
    outputs = {row.label:row for row in full[2]}
    lookup = {row.label:row.expression for row in full[1]}
    cut = '중지안 실외 '+fields['species']+' 감축'
    balances = [row.expression for row in full[1] if row.label in ('추가 중지 작업량','같은 해 재배치 작업량')]
    rows = [
        (cut,f'중지 {paused} · 재배치 {resumed} {activity_unit} / 실외 배출계수 {n(wind["high"])} · {n(wind["low"])} {rate_unit}',
         lookup['작업중지 직접 감축'],outputs[cut].expression),
        ('중지·재배치 물량','추가 중지 물량과 연내 재배치 물량',
         ' · '.join(balances),f'{paused} · {resumed} {activity_unit}'),
    ]
    for label,equation,source in (
            ('중지안 연내 완료 작업량','중지안 연내 완료 작업량','연간 작업량 − 미재배치 작업량'),
            ('중지안 이후 실외 '+fields['species'],'작업중지 이후 실외','기준 실외 배출 − 중지안 감축'),
            ('연내 미재배치 작업량','연내 미재배치 작업량','추가 중지 작업량 − 연내 재배치 작업량')):
        if label in outputs:
            rows.append((label,source,lookup[equation],outputs[label].expression))
    return tuple([EquationValue(row[0],row[index]) for row in rows] for index in (1,2,3))
