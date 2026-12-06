"""Preserve the input, substitution and output of a road sweeping comparison."""

from clicomap.planning.sweeping_service import KEYS, MATCHED, PARTS, PLANS, SPECS, STRIPS, WINDOWS, assess, missing
from .construction_dust import clock, interval
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'sweeping_service'
PM10_DIFFERENCE = '직접 PM10 감축 차이 · 학교 우선안 − 상업가로 우선안'
METHODS = {
    'routes':'같은 차량군 하루 총 주행거리에서 학교·상업가로 청소와 공차 이동을 구분합니다. 제한시간이 있으면 각 대안의 전체 운행시간과 대조합니다.',
    'annual':'실제로 가동하는 주수와 주당 운행일을 곱합니다. 운행일에 따라 드는 비용만 일수 차이만큼 변하고 두 대안에 공통인 고정비는 같습니다.',
    'verification':'수거량과 공기 중 PM10은 따로 기록합니다. 비교 조건이 같은 전후 관측은 타이어 좌우 평균 PM10에서 배경 PM10을 뺀 값으로 비교합니다.',
    'geometry':'청소거리는 장비가 작동한 통과를 모두 합합니다. 고유 청소면적은 여러 번 청소한 같은 띠를 한 번만 셉니다.',
}
TITLES = dict(routes='학교·상업가로 청소 배분',annual='청소 차량군 운행일·비용 비교',
              verification='노면 청소 관측 대조',geometry='왕복 주행·청소거리·면적')
JEONJU = dict(title='전주시 2019년 운영 계획 · 주요 간선도로 대상 노선별 주 2회 정도 순회',
              url='https://www.jeonju.go.kr/planweb/board/view.9is?boardUid=ff8080818b5bc5cf018ba8ca7216641f&contentUid=ff8080818990c349018b041a87fe3960&dataUid=9be517a769dd9251016a90c4dfda635a&page=1722&subPath=')
KECO = dict(title='한국환경공단 · 타이어 좌우 측정값의 평균에서 배경 PM10을 차감',
            url='https://www.keco.or.kr/web/lay1/S1T166C1022/contents.do')


def _rows(fields,work):
    rows = []

    def add(label,value,unit,formula,basis='사용자 제시 조건'):
        rows.append(dict(label=label,value=value,unit=unit,equation=f'{formula} = {n(value)} {unit}',basis=basis))

    def f(key):
        return n(fields[key])

    mode = fields['mode']
    if mode=='routes':
        if 'pm10' in work:
            formula = ' + '.join(f"({n(gain)}) × {f(part+'_rate')}" for part,gain in work['gains'].items())
            add(PM10_DIFFERENCE,work['pm10'],'kg/일',formula,'구간별 추가 청소 계수에 따른 대안 추정')
        if 'gains' in work:
            for part,label in (('school','학교'),('market','상업가로')):
                add(label+' 거리 차이 · 학교 우선안 − 상업가로 우선안',work['gains'][part],'km',f"{f('school_'+part)} − {f('market_'+part)}")
        for plan,total in work['totals'].items():
            add(PLANS[plan]+' 총 주행거리',total,'km',' + '.join(f(f'{plan}_{part}') for part in PARTS),
                {True:'공통 총 주행거리 일치',False:'공통 총 주행거리 불일치'}.get(work['reconciled'].get(plan),'거리 합계'))
        for plan,minutes in work['overlaps'].items():
            a,b = fields[f'{plan}_window'],fields['blocked_window']
            add(PLANS[plan]+' 금지시간 중복',minutes,'분',f'max(0, min({a[1]}, {b[1]}) − max({a[0]}, {b[0]}))',
                '자정부터의 분 · 시간 제약 위반' if minutes else '자정부터의 분 · 중복 없음')
    elif mode=='annual':
        if 'saved' in work:
            add('연간 변동비 절감',work['saved'],'원',f"({n(work['before'])} − {n(work['after'])}) × {f('day_cost')}")
        for side,label in (('before','기존'),('after','변경')):
            if side in work:
                add(label+' 연간 운행일',work[side],'일',f"{f(side+'_days')} × {f('weeks')}")
            if (key:=side+'_total') in work:
                add(label+' 연간 운영비',work[key],'원',f"{n(work[side])} × {f('day_cost')} + {f('fixed')}")
            elif (key:=side+'_variable') in work:
                add(label+' 연간 변동비',work[key],'원',f"{n(work[side])} × {f('day_cost')}")
    elif mode=='verification':
        means = work['tire_means']
        if 'contrast' in work:
            add('이동측정 재비산 PM10 차이 · 전 − 후',work['contrast'],'µg/m³',
                f"({n(means['before'])} − {f('before_bg')}) − ({n(means['after'])} − {f('after_bg')})",'사용자 제시값 · 비교 조건 확인')
        for side,label in (('before','전'),('after','후')):
            if side in means and side+'_tire' not in fields:
                add('청소 '+label+' 타이어 좌우 평균',means[side],'µg/m³',f"({f(side+'_left')} + {f(side+'_right')}) ÷ 2",
                    '한국환경공단 공개 측정식 · 사용자 제시값')
            if side+'_pm10' in work:
                add('청소 '+label+' 타이어 − 배경',work[side+'_pm10'],'µg/m³',f"{n(means[side])} − {f(side+'_bg')}",
                    '한국환경공단 공개 측정식 · 사용자 제시값')
        if 'yield_kg_km' in work:
            add('거리당 수거물',work['yield_kg_km'],'kg/km',f"{f('collection')} ÷ {f('cleanup_km')}",'수거 기록 · 공기 중 감축량과 별도')
    else:
        if 'drive_km' in work:
            add('왕복 주행거리',work['drive_km'],'km',f"{f('segment')} × 2 × {f('roundtrips')}")
        if 'clean_km' in work:
            add('실제 청소 누적 거리',work['clean_km'],'km',f"{f('segment')} × {f('passes')}")
        if 'unique_area' in work:
            add('중복 제거 청소면적',work['unique_area'],'m²',f"{f('segment')} × 1,000 × {n(work['applied_width'])}")
        if 'pass_area' in work:
            add('통과별 청소면적 합계',work['pass_area'],'m²',f"{f('segment')} × 1,000 × {f('passes')}"+
                (f" × {f('swath')}" if fields['passes'] else ''))
    return rows


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode,work = fields['mode'],assess(fields)
    inputs = [_input('대상 지역',fields['place']['name'],basis='사용자 제시 범위')] if 'place' in fields else []
    keys = ('vehicles',*KEYS[mode]) if mode in ('routes','annual') else KEYS[mode]
    for key in keys:
        if key in fields:
            label,unit = SPECS[key]
            basis = ('사용자 제시값 · 관측 기록 확인 전' if key in KEYS['verification'] else '사용자 제시 검토 조건')
            if key in ('school_rate','market_rate'):
                basis = '사용자 제시 대안 계수 · 구간별 추가 통과 기준'
            if key=='passes' and 'both_legs' in fields:
                basis = '왕복 횟수와 청소 방향에서 환산'
            inputs.append(_input(label,fields[key],unit,basis))
    inputs.extend(_input(label,interval(fields[key]),basis='사용자 제시 운행 시간') for key,label in WINDOWS.items() if key in fields and mode=='routes')
    if mode=='routes' and fields.get('rush') and 'blocked_window' not in fields:
        inputs.append(_input('운행 제약','출근시간 운행 금지',basis='사용자 제시 · 시각 확인 필요'))
    if mode=='geometry' and fields.get('strips'):
        inputs.append(_input('청소 띠',STRIPS[fields['strips']],basis='사용자 제시 경로'))
    if mode=='verification' and fields.get('matched'):
        inputs.append(_input('관측 비교',MATCHED,basis='사용자 확인'))
    if mode=='verification':
        for side,mean in work['tire_means'].items():
            if side+'_tire' not in fields:
                inputs.append(_input(SPECS[side+'_tire'][0],mean,'µg/m³','공개 측정식 · 사용자 제시 좌우값으로 계산',KECO['url']))

    rows = _rows(fields,work)
    metrics = [_metric(r['label'],r['value'],r['unit'],r['basis']) for r in rows]
    limits = []
    sources = []
    if mode=='routes':
        if False in work['reconciled'].values():
            limits.append('거리 합계가 공통 총 주행거리와 다른 대안이 있어 배분 효과 비교를 보류합니다.')
        if any(work['overlaps'].values()):
            limits.append('운행 금지 시간과 겹치는 대안이 있습니다. 운행시간을 조정해야 합니다.')
        limits.append('학교와 상업가로의 km 차이를 통과 횟수로 바꾸려면 해당 구간의 실제 1회 청소거리도 필요합니다. PM10 비교에는 각 구간의 추가 청소 효과가 필요합니다.')
    elif mode=='annual' and 'fixed' not in fields:
        limits.append('공통 고정비를 입력하면 두 대안의 총 운영비도 확인할 수 있습니다.')
    elif mode=='verification':
        sources.append(KECO)
        limits.append('수거물에는 공기 중 PM10과 다른 입경·수분이 섞일 수 있습니다. 이동측정 농도 차이는 지역 대기농도 변화나 총 감축량으로 환산하지 않습니다.')
    if '전주' in fields.get('place',{}).get('name',''):
        sources.append(JEONJU)
        limits.append('전주시 2019년 간선도로의 노선별 주 2회 정도 순회는 당시 공개 운영 계획입니다. 대상 학교·상업가로의 현재 작업량·공차 거리·차량군 변동비는 현장 기록을 사용합니다.')
    note = METHODS[mode]
    first = rows[:2]
    summary = (' · '.join(f"{r['label']} {n(r['value'])} {r['unit']}" for r in first)+'. ' if first else '')
    summary += ' '.join(limits[:1]) if limits and (not first or mode=='routes' and (any(work['overlaps'].values()) or False in work['reconciled'].values())) else note
    tables = {}
    if rows:
        tables['계산 과정'] = [{'결과':r['label'],'대입식':r['equation'],'근거':r['basis']} for r in rows]
    if sources:
        tables['공개 참고자료'] = [{'자료':source['title'],'주소':source['url']} for source in sources]
    return _envelope(KIND,TITLES[mode],summary,metrics,[],inputs,
                     dict(work=work,steps=rows,method=note,scope_pending=not metrics,source_snapshot={'sources':sources}),
                     [note,*limits],adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result != build(**result['adapter_request']):
        raise ValueError('노면 청소 계산 기록과 적용값이 일치하지 않습니다.')
    return result


def columns(result):
    fields = result['adapter_request']['fields']
    doc = result['document']
    row = EquationValue
    inputs = [row(item['label'],f"{n(item['value']) if isinstance(item['value'],(int,float)) else item['value']} {item['unit']}".rstrip())
              for item in result['inputs']]
    steps = [row(item['label'],item['equation']) for item in doc['steps']]
    outputs = [row(m['label'],f"{n(m['value'])} {m['unit']}") for m in result['metrics']]
    return (inputs or [row('검토 대상',result['title'])], steps or [row('검토 기준',doc['method'])],
            outputs or [row('다음 확인',missing(fields,doc['work'])[1] or result['summary'])])


def summary_columns(result,record):
    inputs,steps,outputs = record
    fields = result['adapter_request']['fields']
    if fields['mode']=='routes':
        groups = [
            (label,tuple((SPECS[f'{plan}_{key}'][0],part) for key,part in zip(PARTS,('학교','상업','공차'),strict=True)))
            for plan,label in PLANS.items()
        ]
        groups.extend([
            ('운행시간',tuple(zip(WINDOWS.values(),('금지','학교안','상업안'),strict=True))),
            ('추가 청소 PM10 계수',((SPECS['school_rate'][0],'학교'),(SPECS['market_rate'][0],'상업'))),
        ])
        inputs = _group_inputs(inputs,groups)
        groups = _route_outcomes()
        steps = _group_inputs(steps,groups)
        outputs = _group_inputs(outputs,groups)
        work = result['document']['work']
        if 'gains' in work:
            return _route_preview(inputs,steps,outputs,fields,work)
    elif fields['mode']=='verification':
        inputs = _group_inputs(inputs,[(f'청소 {label} PM10',tuple((SPECS[f'{side}_{key}'][0],title)
            for key,title in (('left','좌'),('right','우'),('tire','평균'),('bg','배경'))))
            for side,label in (('before','전'),('after','후'))])
    return inputs,steps,outputs


def _route_preview(inputs,steps,outputs,fields,work):
    applied = {row.label: row.expression for row in inputs}
    equations = {row.label: row.expression for row in steps}
    values = {row.label: row.expression for row in outputs}
    location_effects = f"학교 {n(work['gains']['school'])} km · 상업가로 {n(work['gains']['market'])} km"
    if PM10_DIFFERENCE in values:
        rows = [(PM10_DIFFERENCE,location_effects+'\n'+applied['추가 청소 PM10 계수'],
                 equations[PM10_DIFFERENCE],values[PM10_DIFFERENCE])]
    else:
        reason = '금지시간과 겹치는 대안의 운행시간을 조정하세요.' if any(work['overlaps'].values()) else missing(fields,work)[1]
        reason = reason or '학교·상업가로별 추가 청소 감축계수를 확인하세요.'
        rows = [(PM10_DIFFERENCE,location_effects,'거리 차이 × 구간별 감축계수',f'산정 보류 · {reason}')]
    plans = tuple(zip(PLANS,('학교안','상업안'),strict=True))
    totals = [(title, [n(fields[f'{plan}_{part}']) for part in PARTS], n(work['totals'][plan])) for plan,title in plans]
    distances = ' · '.join(f"{title} {'/'.join(parts)}" for title,parts,_ in totals)
    rows.append(('대안별 총 주행거리',f"공통 {n(fields['total_km'])} km · 학교/상업/공차 순\n{distances} km",
                 '\n'.join(f"{title} {' + '.join(parts)} = {total} km" for title,parts,total in totals),
                 ' · '.join(f'{title} {total} km' for title,_,total in totals)))
    pair = [(label, n(fields[f'school_{part}']),n(fields[f'market_{part}']),n(work['gains'][part]))
            for part,label in (('school','학교'),('market','상업'))]
    rows.append(('청소거리 차이 · 학교안 − 상업안', ' / '.join(f'{label} {a}·{b} km' for label,a,b,_ in pair),
                 '\n'.join(f'{label} {a} − {b} = {delta} km' for label,a,b,delta in pair),location_effects))
    if work['overlaps']:
        blocked = fields['blocked_window']
        overlap = [(title, fields[f'{plan}_window'], work['overlaps'][plan]) for plan,title in plans if plan in work['overlaps']]
        scheduled = ' · '.join(f'{title[:-1]} {interval(window)}' for title,window,_ in overlap)
        rows.append(('금지시간 중복',f'금지 {interval(blocked)}\n{scheduled}',
                     '\n'.join(f'{title} max(0, {clock(min(blocked[1],window[1]))} − '
                               f'{clock(max(blocked[0],window[0]))}) = {minutes}분' for title,window,minutes in overlap),
                     ' · '.join(f'{title} {minutes}분' for title,_,minutes in overlap)))
    return tuple([EquationValue(row[0], row[index]) for row in rows] for index in (1,2,3))


def _route_outcomes():
    return (
        ('배분 변화 · 학교 우선안 기준',tuple((f'{label} 거리 차이 · 학교 우선안 − 상업가로 우선안',label) for label in ('학교','상업가로'))),
        ('대안별 총 주행거리',tuple((label+' 총 주행거리',label) for label in PLANS.values())),
        ('금지시간 중복',tuple((label+' 금지시간 중복',label) for label in PLANS.values())),
    )


def _group_inputs(rows,groups):
    values = {row.label:row.expression for row in rows}
    grouped = {key for _,members in groups for key,_ in members}
    combined = [row for row in rows if row.label not in grouped]
    for title,members in groups:
        parts = [f'{label} {values[key]}' for key,label in members if key in values]
        if parts:
            combined.append(EquationValue(title,' / '.join(parts)))
    return combined
