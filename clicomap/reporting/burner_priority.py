"""Display the exact budget allocation, applied operating rates and emissions."""

from calendar import isleap, monthrange

from clicomap.planning.burner_priority import KIND, PRIORITIES, assess, next_input
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


METHOD = '계절별 가동률은 날짜 수로 가중합니다. 선택한 순서에서 버너 1기씩의 시비를 확인하며, 기당 시비가 더 큰 설비에 쓸 수 없는 잔액은 다음 공장에 쓸 수 있습니다.'
LIMITS = ('가동률 동률에서는 1기당 시비가 낮은 공장, 그래도 같으면 입력 공장 번호순입니다. 최대 수량 안은 단가가 낮은 기기부터 담습니다.',
          '기당 시비와 교체 가능 수량은 입력한 사업 조건입니다. 총설치비·기업부담·실제 지원 적격과 구분합니다.',
          '직접 배출 효과는 같은 정격 기준의 교체 전후 시간당 차이와 연간 가동률을 적용한 추정입니다. 단일 계수로 모든 연소부하를 설명하지 않으며 농도·건강 영향은 별도 자료가 필요합니다.')


def name(site):
    return f'{site}번 공장'


def _load_proof(row,year):
    overrides = row['overrides']
    base = n(row['load'])+'%'
    if not overrides:
        return '평소 '+base,base+' · 연중 같은 조건',n(row['score'])+'%'
    days = 366 if isleap(year) else 365
    rates = [(month,monthrange(year,int(month))[1],value) for month,value in overrides.items()]
    applied = '평소 '+base+' · '+', '.join(f'{month}월 {n(value)}%' for month,_,value in rates)
    terms = [f'{days-sum(rate[1] for rate in rates)} × {n(row["load"])}%']
    terms.extend(f'{length} × {n(value)}%' for _,length,value in rates)
    value = n(row['score'])+'%'
    return applied,'('+' + '.join(terms)+f') ÷ {days} ≈ {value}',value


def _rows(fields,work):
    result = []

    def add(label,basis,equation,value,unit):
        result.append(dict(label=label,basis=basis,equation=equation,value=value,unit=unit))

    plan = work['allocation']
    if plan is not None:
        counts = plan['rows']
        acquired = ' · '.join(f"{name(row['site'])} {row['count']}기" for row in counts if row['count']) or '0기'
        ordering = PRIORITIES[fields['priority']]+' · 시비 '+n(fields['budget'])+'원'
        if fields['priority']=='load' and counts:
            ranking = ' → '.join(f"{row['site']}번 {n(work['sites'][row['site']-1]['score'])}%" for row in counts[:3])
            ordering += '\n'+ranking+(' 외' if len(counts)>3 else '')
        add('교체 가능 수량',ordering,
            f"{' + '.join(str(row['count']) for row in counts) or '0'} = {plan['count']} 기",plan['count'],'기')
        spending = ' + '.join(f"{row['count']} × {n(work['sites'][row['site']-1]['cost'])}" for row in counts if row['count'])
        add('시비 소요액',acquired,f"{spending or '0'} = {n(plan['cost'])} 원",plan['cost'],'원')
        if not work['effects']:
            add('시비 잔액','한도 '+n(fields['budget'])+'원 · 시비 소요 '+n(plan['cost'])+'원',
                f"{n(fields['budget'])} − {n(plan['cost'])} = {n(plan['remaining'])} 원",plan['remaining'],'원')
        for pollutant,effect in work['effects'].items():
            terms = [f"{row['quantity']} × {n(row['hours'])} × ({n(row['rate'])})" for row in effect['rows']]
            add(pollutant+' 직접 순감축',acquired+' · 연간 환산 가동시간 × 교체 전후 정격 배출률 차이',
                f"{' + '.join(terms) or '0'} ≈ {n(effect['kg'])} kg",effect['kg'],'kg')
        for row in counts:
            site = work['sites'][row['site']-1]
            applied = f"가능 {site['capacity']}기 · 1기당 시비 {n(site['cost'])}원 · 직전 잔액 {n(row['before'])}원"
            add(name(row['site'])+' 교체 배정',applied,
                f"min({site['capacity']}, ⌊{n(row['before'])} ÷ {n(site['cost'])}⌋) = {row['count']} 기",row['count'],'기')
    for row in work['sites']:
        if row['score'] is not None:
            basis,equation,_ = _load_proof(row,fields.get('year'))
            add(name(row['site'])+' 연간 환산 가동률',basis,equation,row['score'],'%')
    return result


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    plan = work['allocation']
    inputs = []
    if 'place' in fields:
        inputs.append(_input('대상 지역',fields['place']['name']))
    for key,label,unit in (('site_count','비교할 공장 수','곳'),('budget','시비 한도','원'),('year','기준연도','년'),
                           ('common_cost','공통 기당 시비','원/기')):
        if key in fields:
            inputs.append(_input(label,fields[key],unit))
    if 'priority' in fields:
        inputs.append(_input('교체 순서',PRIORITIES[fields['priority']]))
    tables = {'공장별 교체 조건':[]}
    for site in work['sites']:
        label = name(site['site'])
        windows = []
        for month,value in site['overrides'].items():
            text = '가동 감소 · 최종 가동률 확인' if value=='lower_pending' else n(value)+'%'
            inputs.append(_input(f'{label} {month}월 가동률',text,'','사용자 조건 · 해당 월에만 적용'))
            windows.append(f'{month}월 {text}')
        for key,title,unit in (('load','평소 가동률','%'),('capacity','교체 가능 수량','기'),('cost','1기당 시비','원/기')):
            if site[key] is not None:
                inputs.append(_input(label+' '+title,site[key],unit))
        if fields.get('mode')=='delay':
            for species in fields.get('pollutants',()):
                if (key:=f"site_{site['site']}_rate_{species}") in fields:
                    inputs.append(_input(f'{label} {species} 정격 배출률 차이',fields[key],'kg/h','사용자 입력 · 교체 전 − 후'))
        tables['공장별 교체 조건'].append({'공장':label,'교체 가능(기)':site['capacity'],'기당 시비(원)':site['cost'],
                                   '평소 가동률(%)':site['load'],'월별 변경':', '.join(windows),'연간 환산 가동률(%)':site['score']})
    if fields.get('mode')=='delay':
        from .burner_schedule import build as report_schedule

        return report_schedule(fields,question,work,inputs,tables)
    rows = _rows(fields,work)
    summary = '공장별 사업 조건을 같은 시비 범위에서 맞춰 버너 교체 수량을 검토합니다.'
    pending = [f"{name(row['site'])} {month}월" for row in work['sites'] for month,value in row['overrides'].items() if value=='lower_pending']
    if pending:
        summary = ', '.join(pending)+'에만 가동이 줄어드는 조건을 기록했습니다.'
    if plan is not None:
        picked = ' · '.join(f"{name(row['site'])} {row['count']}기" for row in plan['rows'] if row['count']) or '교체 배정 없음'
        lead = '가동률이 높은 공장부터 배정하면' if fields['priority']=='load' else '교체 수량을 최대화하면'
        summary = f"{lead} {plan['count']}기입니다. {picked}. 시비 소요 {n(plan['cost'])}원, 잔액 {n(plan['remaining'])}원입니다."
        tables['시비 배정'] = [{'공장':name(row['site']),'배정(기)':row['count'],'직전 잔액(원)':row['before'],
                               '시비 소요(원)':row['cost'],'배정 후 잔액(원)':row['after']} for row in plan['rows']]
    if work['effects']:
        tables['공장별 직접 배출 변화'] = [{'물질':pollutant,'공장':name(row['site']),'교체(기)':row['quantity'],
                                           '연간 환산 가동시간(h)':row['hours'],'정격 배출률 차이(kg/h)':row['rate'],
                                           '직접 순감축(kg)':row['reduction']} for pollutant,result in work['effects'].items() for row in result['rows']]
    metrics = [_metric(row['label'],row['value'],row['unit']) for row in rows[:3]] if plan is not None else []
    return _envelope(KIND,'공장별 버너 교체 · 시비 배정',summary,metrics,rows,inputs,
                     dict(method=METHOD,work=work,scope_pending=plan is None,source_snapshot={'sources':[]}),list(LIMITS),
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('버너 교체에 사용한 공장 조건과 저장 계산이 일치하지 않습니다.')
    return result


def columns(result):
    if not result['metrics']:
        inputs = [EquationValue(row['label'],f"{row['value']} {row['unit']}".strip()) for row in result['inputs'][:8]]
        prompt = next_input(result['adapter_request']['fields'],result['document']['work'])[1]
        return inputs or [EquationValue('대상','공장별 버너')],[EquationValue('수치 계산 보류',result['document']['method'])],[EquationValue('추가 입력',prompt or result['summary'])]
    return tuple([EquationValue(row['label'],transform(row)) for row in result['rows']] for transform in (
        lambda row:row['basis'],lambda row:row['equation'],lambda row:f"{n(row['value'])} {row['unit']}"))


def summary_columns(result,record):
    if not result['metrics']:
        return record
    if result['adapter_request']['fields'].get('mode')=='delay':
        return tuple(column[:3] for column in record)
    plan = result['document']['work']['allocation']
    first = len(result['metrics'])
    # A changed site-month needs one proof in the first view, even when its rank did not change.
    changed_label = next((name(row['site'])+' 연간 환산 가동률' for row in result['document']['work']['sites']
                          if row['overrides'] and row['score'] is not None),None)
    allocation_labels = [name(row['site'])+' 교체 배정' for row in plan['rows'] if row['count']][:2]
    labels = [row['label'] for row in result['metrics']]+[label for label in (changed_label,*allocation_labels) if label]
    if not changed_label:
        labels = labels[:first+1]
    return tuple([row for label in labels for row in column if row.label==label] for column in record)
