"""Use the same trial inputs and arithmetic in results, trace and download."""

from clicomap.planning.sweeping_trial import (
    COMMON_SCOPE, EVENT, MATCHED, MONITOR, PLANS, SOURCES, UNITS, WATER, WATER_PRICE_BASIS, WATER_PRICE_KRW_M3,
    WATER_PRICE_LIMIT, WATER_RATE, WINTER, assess, missing, uses_seoul_water_tariff,
)
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'sweeping_trial'
TITLES = {'compare':'분진흡입 단독·물청소 병행 비교','winter':'결빙일 물청소 중지·흡입 대체','monitor':'노면 청소 직후·지연 관측 대조'}
METHODS = {
    'compare':'같은 노선과 작업 범위의 두 안을 쌍으로 맞춥니다. 비용과 직접 감축을 각 항목의 값이 두 안 모두 있는 쌍에서 비교합니다.',
    'winter':'결빙으로 물청소를 못 한 날짜 중 흡입 가능한 노면 조건과 차량·인력의 대체 배차가 같은 날에 겹쳐야 합니다.',
    'monitor':'직후 관측은 초기 변화, 지연 관측은 해당 시간까지 변화가 남았는지를 보여줍니다. 지연 관측 시각은 정책이 보호하려는 시간대에 맞춰 정합니다.',
}


def _rows(fields,work):
    rows = []

    def add(label,value,unit,equation,basis):
        rows.append(dict(label=label,value=value,unit=unit,equation=f'{equation} = {n(value)} {unit}',basis=basis))

    mode = fields['mode']
    if mode=='compare':
        events = fields.get('events',{})
        kinds = [('net','순감축','kg','net_pairs','net_gap'),('costs','운영비','원','cost_pairs','cost_gap'),
                 ('gross','직접 재비산 감축','kg','mass_pairs','gross_gap')]
        for key,label,unit,indices,gap in kinds:
            if key not in work:
                continue
            values = work[key]
            pair_ids = work[indices]
            basis = f'사용자 제시 값 · 같은 비교쌍 {len(pair_ids)}개'
            expression = f"{n(values['b'])} − {n(values['a'])}"
            if key=='net':
                parts = work['net_components']
                expression = ' − '.join(f"({n(parts[p]['mass'])} − {n(parts[p]['extra'])})" for p in ('b','a'))
            add(label+' 차이 · 병행 − 흡입',work[gap],unit,expression,basis)
            for plan,name in PLANS.items():
                kind = 'cost' if key=='costs' else 'mass'
                if key=='net':
                    parts = work['net_components'][plan]
                    equation = f"{n(parts['mass'])} − {n(parts['extra'])}"
                else:
                    vals = [events[event][f'{plan}_{kind}'] for event in pair_ids]
                    equation = (' + '.join(n(value) for value in vals) if len(vals)<=5
                                else f'같은 비교쌍 {len(vals)}개의 {label} 합계')
                add(name+' '+label,values[plan],unit,equation,basis)
        if fields.get('exclude_rain') and fields.get('rain_hours') is not None and events:
            limit = n(fields['rain_hours'])
            add('강우로 제외한 쌍',len(work['excluded']),'쌍',f'한쪽이라도 강우 후 {limit}시간 미만인 쌍의 수','사용자 지정 제외시간')
            if work['unconfirmed']:
                add('강우 경과 확인 전인 쌍',len(work['unconfirmed']),'쌍','경과시간 기록이 부족한 쌍의 수','선택 쌍 합계에서 보류')
        if 'water_volume' in work:
            for index,label in enumerate(('하한','상한')):
                volume = work['water_volume'][index]
                add('용수량 '+label,volume,'톤',f"{n(fields['wash_km'])} × {n(WATER_RATE[index])}",'공개 참고량 · 물청소 작업거리 적용')
                if 'water_cost' in work:
                    if uses_seoul_water_tariff(fields):
                        add('용수 사용료 '+label,work['water_cost'][index],'원',
                            f'{n(volume)}톤 × 1m³/톤 × {n(WATER_PRICE_KRW_M3)}원/m³',WATER_PRICE_BASIS)
                    else:
                        add('용수 구매비 '+label,work['water_cost'][index],'원',f"{n(volume)} × {n(fields['wash_price'])}",'용수만 · 사용자 단가 시나리오')
    elif mode=='winter':
        blocked = work.get('blocked')
        basis = '사용자 지정 결빙 중지일 안에서만 집계'
        if 'substitute' in work:
            add('흡입 대체 운행일',work['substitute'],'일','같은 날짜에서 흡입·배차 가능 교집합의 수',basis)
            add('대체 불가일',work['uncovered'],'일',f"{n(blocked)} − {n(work['substitute'])}",basis)
        elif 'low' in work:
            dry,available = fields.get('dry'),fields.get('available')
            add('대체 운행일 하한',work['low'],'일',f'max(0, {n(dry)} + {n(available)} − {n(blocked)})' if None not in (dry,available) else '조건 중 한쪽만 확인됨에 따른 보장 하한',basis)
            add('대체 운행일 상한',work['high'],'일','min('+', '.join(n(x) for x in (blocked,dry,available) if x is not None)+')',basis)
        if 'water' in work:
            add('결빙 중지를 뺀 물청소 계획일',work['water'],'일',f"{n(fields['planned'])} − {n(blocked)}",'다른 중지 사유는 별도 확인')
    elif work:
        unit = UNITS[fields['measure']]
        if 'adjusted_drop' in work:
            add('직후 대비 지연 감축 감소분',work['adjusted_drop'],unit,
                f"{n(work['now']['adjusted'])} − {n(work['later']['adjusted'])}",'같은 경과시간의 대조 보정 변화')
        for when,label in (('now','직후'),('later',f"{n(fields['late_hours'])}시간 뒤" if 'late_hours' in fields else '지연')):
            if when not in work:
                continue
            part = work[when]
            treated = f"{n(fields['treated_pre'])} − {n(fields['treated_'+when])}"
            if 'adjusted' in part:
                control = f"{n(fields['control_pre'])} − {n(fields['control_'+when])}"
                add(label+' 대조 보정 감소',part['adjusted'],unit,f'({treated}) − ({control})','사용자 제시 관측 · 대조구간 전후 차감')
            else:
                add(label+' 관측 전후 차이',part['treated_delta'],unit,treated,'사용자 제시 관측 · 대조구간 미반영')
    return rows


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode,work = fields['mode'],assess(fields)
    rows = _rows(fields,work)
    inputs=[]
    tables={}
    if 'place' in fields:
        inputs.append(_input('대상 지역',fields['place']['name']))
    limitations=[]
    source_keys=[]
    if mode=='compare':
        events = fields.get('events',{})
        if fields.get('scope'):
            inputs.append(_input('비교 범위',COMMON_SCOPE,basis='사용자 확인'))
        if fields.get('exclude_rain'):
            inputs.append(_input('강우 직후 제외',fields.get('rain_hours','경과시간 확인 전'),
                                 '시간 미만' if 'rain_hours' in fields else '',basis='사용자 선택'))
        if fields.get('net'):
            inputs.append(_input('감축 경계','직접 재비산 감축 − 청소 작업·이동 자체 PM10 배출',basis='사용자 선택'))
        if fields.get('water_reference'):
            inputs.append(_input('물청소 용수 참고량',f'{n(WATER_RATE[0])}~{n(WATER_RATE[1])}','톤/km',
                                 '공개 참고값 · 2016년 매뉴얼 적용 시나리오',SOURCES['water']['url']))
            for key,(label,unit) in WATER.items():
                if key in fields:
                    inputs.append(_input(label,fields[key],unit))
            if uses_seoul_water_tariff(fields):
                inputs.append(_input('용수 적용 단가',WATER_PRICE_KRW_M3,'원/m³',
                                     '공개 참고값 · '+WATER_PRICE_BASIS,SOURCES['water_tariff']['url']))
                limitations.append(WATER_PRICE_LIMIT)
                source_keys.append('water_tariff')
        decisions = []
        for event,values in events.items():
            status = ('강우 제외' if event in work['excluded'] else '경과 확인 전' if event in work['unconfirmed'] else '비교 대상')
            decisions.append({'비교쌍':event,'기상 판정':status,**{f'{label} ({unit})':values.get(key) for key,(label,unit) in EVENT.items()}})
            for key,value in values.items():
                label,unit = EVENT[key]
                inputs.append(_input(f'쌍 {event} {label}',value,unit,f'사용자 입력 · {status}'))
        if decisions:
            tables['비교쌍의 자료·기상 판정'] = decisions
        limitations.append('비용·감축·순감축은 각 지표의 값이 양쪽 모두 있는 쌍을 사용합니다. kg 감축량에는 같은 기간·노선의 직접 배출량을 사용하고 농도를 질량으로 환산하지 않습니다.')
        if fields.get('net'):
            limitations.append('자체 PM10에는 같은 작업과 공차 이동에서 늘어난 두 안의 순증분을 넣습니다. 비교에 포함하지 않은 배출원과 대기농도·건강 변화는 별도입니다.')
        if fields.get('water_reference'):
            limitations.append('2016년 작업매뉴얼의 용수량으로 구매분만 예비 산정합니다. 유류·인력·장비비와 별개이며 병행안의 운영비에 자동 가산하지 않습니다.')
            source_keys.append('water')
        source_keys.extend(('seoul','keco'))
    elif mode=='winter':
        for key,(label,unit) in WINTER.items():
            if key in fields:
                inputs.append(_input(label,fields[key],unit))
        limitations.append('서울시 2016년 매뉴얼은 영상 5°C 이상 지속, 건조 여건, 10~14시 중 작업, 이후 결빙 여부를 함께 확인했습니다. 최신 현장 안전 기준과 실제 예보·배차 일지가 필요합니다.')
        source_keys.extend(('winter','seoul'))
    else:
        if 'measure' in fields:
            name = '이동측정 배경 차감 PM10' if fields['measure']=='air' else '침적 PM10 면적당 질량'
            inputs.append(_input('관측 지표',name,basis='사용자 선택'))
        if 'late_hours' in fields:
            inputs.append(_input('청소 후 지연 관측',fields['late_hours'],'시간'))
        for key,(label,_) in MONITOR.items():
            if key in fields:
                inputs.append(_input(label,fields[key],UNITS.get(fields.get('measure'),''),'사용자 제시값 · 관측 원장 확인 전'))
        if fields.get('matched'):
            inputs.append(_input('자료 범위',MATCHED,basis='사용자 확인'))
        limitations.append('국내 집중관리도로 공개 조사에서는 청소 종료 30~60분 후를 측정했습니다. 그 관측으로 6시간 지속 정도를 채우거나 한 지점의 농도 변화에 인과를 부여하지 않습니다.')
        source_keys.extend(('study','keco'))
    if fields.get('place',{}).get('code')=='11260':
        source_keys.append('jungnang')
    sources = [SOURCES[key] for key in source_keys]
    tables['공개 근거'] = [{'자료':ref['title'],'주소':ref['url']} for ref in sources]
    if rows:
        tables['계산 과정'] = [{'결과':row['label'],'숫자 대입':row['equation'],'근거':row['basis']} for row in rows]
    metrics = [_metric(row['label'],row['value'],row['unit'],row['basis']) for row in rows]
    note = METHODS[mode]
    lead = ' · '.join(f"{row['label']} {n(row['value'])} {row['unit']}" for row in rows[:2])
    summary = f'{lead}. {note}' if lead else note
    if mode=='compare' and fields.get('exclude_rain') and 'rain_hours' in fields and work['excluded']:
        summary = f"강우 직후 {len(work['excluded'])}쌍 제외. {summary}"
    if 'water_volume' in work:
        lo,hi = work['water_volume']
        water = f'공개 참고량을 적용한 물청소 용수 {n(lo)}–{n(hi)}톤'
        if 'water_cost' in work:
            lo,hi = work['water_cost']
            label = '공개 요율 적용 용수 사용료' if uses_seoul_water_tariff(fields) else '용수 구매비'
            water += f' · {label} {n(lo)}–{n(hi)}원'
        summary = f'{water}. '+(summary if fields.get('events') else '전체 운영비에는 노무비·차량비 등도 들어갑니다.')
    return _envelope(KIND,TITLES[mode],summary,metrics,[],inputs,
                    dict(work=work,steps=rows,method=note,scope_pending=not rows,source_snapshot={'sources':sources}),
                    [note,*limitations],adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result != build(**result['adapter_request']):
        raise ValueError('노면 청소 비교쌍과 계산 기록의 적용값이 일치하지 않습니다.')
    return result


def columns(result):
    fields = result['adapter_request']['fields']
    doc = result['document']
    value = EquationValue
    inputs = [value(item['label'],(n(item['value']) if type(item['value']) in (int,float) else str(item['value']))+' '+item['unit']) for item in result['inputs']]
    steps = [value(r['label'],r['equation']) for r in doc['steps']]
    outputs = [value(m['label'],f"{n(m['value'])} {m['unit']}") for m in result['metrics']]
    return (inputs or [value('검토 대상',result['title'])], steps or [value('검토 기준',doc['method'])],
            outputs or [value('다음 확인',missing(fields,doc['work'])[1] or result['summary'])])


def summary_columns(result,record):
    inputs,steps,outputs = record
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    if fields['mode']=='compare':
        def pairs(ids):
            sample = ', '.join(ids[:5])
            return f'{len(ids)}쌍 · {sample}'+(' 외' if len(ids)>5 else '')

        selected = [i for i in inputs if not i.label.startswith('쌍 ')]
        for kind,label,group in (('costs','운영비','cost_pairs'),('gross','직접 재비산 감축','mass_pairs'),('net_components','순감축','net_pairs')):
            if kind not in work:
                continue
            values = work[kind]
            if kind=='net_components':
                numbers = ' / '.join(f"{name} 재비산 {n(values[p]['mass'])} − 자체 {n(values[p]['extra'])} kg" for p,name in PLANS.items())
            else:
                unit = '원' if kind=='costs' else 'kg'
                numbers = ' / '.join(f'{name} {n(values[p])} {unit}' for p,name in PLANS.items())
            selected.append(EquationValue(f'{label} 적용값 · {pairs(work[group])}',numbers))
        important = (' 차이 · 병행','제외한','확인 전인','용수량','용수 구매비','용수 사용료')
        filters = lambda items: [item for item in items if any(marker in item.label for marker in important)]
        return selected or inputs, filters(steps) or steps, filters(outputs) or outputs
    if fields['mode']=='monitor':
        mapped = {item.label:item.expression.strip() for item in inputs}
        lookup = set(label for label,_ in MONITOR.values())
        compact = [item for item in inputs if item.label not in lookup and item.label!='자료 범위']
        for site,title in (('treated','청소구간'),('control','대조구간')):
            values = [f'{name} {mapped[label]}' for when,name in (('pre','전'),('now','직후'),('later','지연'))
                      if (label:=MONITOR[f'{site}_{when}'][0]) in mapped]
            if values:
                compact.append(EquationValue(title,' · '.join(values)))
        return compact,steps,outputs
    return inputs,steps,outputs
