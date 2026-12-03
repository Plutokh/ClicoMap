"""Show the inputs, calculation and evidence for truck queue comparisons."""

from math import isclose

from clicomap.planning.port_truck_queue import IDLE_SHARES, PUBLIC_WAITS, SPECS, assess, load_based_visits, missing

from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'port_truck_queue'
TITLE = '항만 화물차 대기와 공회전'
METHOD = '같은 기간의 트럭 방문과 실제 엔진 가동시간으로 부두 대기 배출을 계산하고, 인근 도로와 다른 부두의 추가 배출을 더합니다.'
EPA = dict(title='미국 EPA 항만 배출목록 지침 2022 · 제7장 도로 차량',
           url='https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P1014J1S.TXT')
POWER = dict(title='미국 EPA 화물차 공회전 저감 및 외부 전원 산정 지침',
             url='https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P10033BX.TXT')
BPA = dict(title='부산항만공사 · BPT 신선대·감만 차량반출입예약 시범 2021년 11~12월',
           url='https://www.busanpa.com/board/view.bpa?boardId=BBS_0000031&dataSid=27214&menuCd=DOM_000000105002001000&paging=ok&startPage=163')
NEW_PORT = dict(title='부산지방해양수산청 · 부산항 신항 시설과 사업 위치',
                url='https://busan.mof.go.kr/ko/page.do?menuIdx=4489')
DGT = dict(title='창원 진해 신항 7부두 운영사 · 트럭 진입과 터미널 반입·반출 시각',
           url='https://info.dgtbusan.com/DGT/esvc/cntr/cntrInfo')
EVIDENCE = ('게이트 통과 기록은 방문 건수와 통과 시각을 확인하는 데 씁니다. 대기 시작 시각, 정차·서행 상태, '
            '엔진 가동 여부를 알려면 같은 차량·시간의 GPS와 시동 기록 또는 현장 표본 관측을 결합해야 합니다.')
PUBLIC = ('부산항만공사 BPT 신선대·감만 시범의 2021년 11~12월 터미널 내 평균 대기는 28.23→23.93분입니다. '
          '같은 부두의 공개 대기시간 비교입니다. 창원 대상 구간의 엔진 가동과 실제 공회전은 별도 확인이 필요합니다.')
KNOWN = {'base_wait': '공개 참고 · BPT 신선대·감만 시범의 기준 평균 대기',
         'book_wait': '공개 참고 · BPT 신선대·감만 시범의 예약안 평균 대기'}
METRICS = {
    'origin_saved':'원래 대기구간 직접 감축', 'adjacent':'인근 도로 추가 공회전 배출',
    'destination':'전환 부두 공회전 배출', 'detour':'추가 도로 주행 배출',
    'shifted':'다른 부두·도로 추가 배출 합계', 'net':'예약안 순감축', 'power':'전원공급안 직접 감축',
    'inside_saved':'부두 안 직접 감축', 'combined_net':'부두 안을 포함한 예약안 순감축',
}
WAIT_CHANGE = '같은 기간 전체 대기시간 변화'
WAIT_LIMIT = '총 대기가 줄어드는 방문 증가율 경계'
LOAD_VISITS = '적재량 기준 예약안 방문 증감률'
GROWTH_INPUTS = frozenset(('load_growth',*IDLE_SHARES))


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    mode = fields['mode']
    species = fields.get('species')
    inputs = [_input(label,fields[key],unit,'사용자 입력 · 현장 자료 또는 시나리오')
              for key,(label,unit) in SPECS.items() if key in fields]
    for key,title in (('region','대상 지역'),('zone','원래 대기 위치'),('species','직접 배출물질')):
        if key in fields:
            inputs.insert(0,_input(title,fields[key]))
    if fields.get('cargo_per_visit_same') and 'cargo_growth' in fields and work['ratio'] is not None and 'book_trips' not in fields and 'trip_growth' not in fields:
        inputs.append(_input('방문 건수 산정 조건','방문당 화물량 일정',basis='사용자가 명시한 환산 가정'))
    if 'load_growth' in fields:
        from_load = load_based_visits(fields)
        if from_load:
            inputs.append(_input('방문 건수 산정 조건','전체 물동량 ÷ 방문당 평균 적재량',basis='사용자가 명시한 환산 조건'))
    if fields.get('no_shift'):
        inputs.append(_input('대상 범위의 추가 배출','다른 부두·인근 도로 이동과 우회 없음',basis='사용자가 확인한 조건'))
    if work['public_wait']:
        for index,key in enumerate(KNOWN):
            if key not in fields:
                inputs.append(_input(SPECS[key][0],work['waits'][index],'분',KNOWN[key],BPA['url']))
    notes = [
        '기준과 대안의 방문·대기는 같은 기간의 비교입니다. 정차·엔진 가동 비중을 입력하면 두 조건에 같은 비중을 적용합니다. 실측 공회전 입력을 우선합니다.',
        '전환 건수는 예약안의 전체 방문에 포함됩니다. 인근 도로 추가 공회전은 원래 구간에 남은 차량만, 전환 부두 공회전과 우회거리는 전환 차량만 반영합니다.',
        '원래 구간과 전환 부두의 공회전에 같은 차량군 계수를 적용합니다. 우회 주행은 같은 물질의 별도 g/km 계수를 쓰며, 평상시 두 안에 공통인 주행은 비교에서 빠집니다.',
        '대기시간 비교는 방문 건수 또는 확인한 방문당 화물량 가정을 적용합니다. 대기 감소율에서 직접 배출이나 농도를 환산하려면 엔진 가동과 배출 자료가 필요합니다.',
        '두 대안은 차량의 직접 배출 경계로 비교합니다. 전력 생산 배출, 설치·운영비, 전체 물류망의 일반 주행 및 별도 재시동 배출은 이 비교에 포함되지 않습니다.',
    ]
    if work['public_wait']:
        notes.append('공표 대기시간을 계산에 포함한 경우 신선대·감만 대용 시나리오입니다. 대상 터미널 관측과 구분합니다.')
    if 'load_growth' in fields:
        notes.append('적재량을 적용한 예약안 방문 건수는 같은 기간의 물동량을 방문당 평균 적재량으로 나눈 추정치입니다.'
                     if from_load else '직접 입력한 예약안 방문 건수나 방문 증감률이 있으면 그 값을 적재량 환산보다 우선합니다.')
    if set(IDLE_SHARES) & fields.keys():
        notes[0] = '기준과 대안의 방문·대기는 같은 기간입니다. 대기 중 공회전 비중은 각 안의 입력을 적용하고, 같은 안의 실제 공회전 시간을 우선합니다.'
    metrics = []
    if mode not in ('public','evidence'):
        if load_based_visits(fields):
            metrics.append(_metric(LOAD_VISITS,(work['ratio']-1)*100,'%','물동량과 평균 적재량의 입력 변화율로 환산한 시나리오'))
        if work['wait_change'] is not None:
            metrics.append(_metric(WAIT_CHANGE,-work['wait_change']*100,'%','방문 건수 × 차량당 대기시간 · 이동 배출 미포함'))
        if work['max_growth'] is not None:
            metrics.append(_metric(WAIT_LIMIT,work['max_growth'],'%','원래 대기시간 기준 · 전환 제외 비교의 조건부 경계'))
        if species:
            for key,label in METRICS.items():
                if work[key] is not None and (key!='power' or mode=='compare'):
                    metrics.append(_metric(label,work[key],'kg',f'{species} · 같은 평가기간의 직접 배출 차이 또는 추가량'))

    if mode=='evidence':
        summary = EVIDENCE
    elif mode=='public':
        summary = PUBLIC
    else:
        preferred = (('net','power','origin_saved','shifted') if mode=='compare' else
                     ('inside_saved','combined_net','origin_saved','adjacent','destination','detour','shifted','net'))
        by_label = {row['label']:row for row in metrics}
        row_names = ([WAIT_CHANGE,LOAD_VISITS,WAIT_LIMIT] if mode=='growth' else []) + [METRICS[key] for key in preferred]
        if mode=='growth' and fields.keys() & GROWTH_INPUTS:
            row_names = list(dict.fromkeys((METRICS['net'],WAIT_CHANGE,LOAD_VISITS,METRICS['shifted'],*row_names)))
        messages = [f"{label} {n(by_label[label]['value'])} {by_label[label]['unit']}" for label in row_names if label in by_label]
        summary = ' · '.join(messages[:4])+'.' if messages else METHOD
        if mode=='growth' and work['wait_change'] is not None and work['net'] is None:
            summary += ' 순배출 변화에는 실제 공회전과 옮겨간 차량의 배출이 필요합니다.'
        if mode=='split' and fields.get('include_inside') and fields.get('zone')=='부두 밖 원래 대기구간' and work['inside_saved'] is None:
            summary += ' 현재 원래 대기구간은 부두 밖입니다. 부두 안 감소는 별도 자료로 계산합니다.'
        if mode=='compare' and species and work['net'] is not None and work['power'] is not None:
            winner = ('같습니다' if isclose(work['net'],work['power'],abs_tol=1e-9)
                      else '예약안이 더 큽니다' if work['net']>work['power'] else '전원공급안이 더 큽니다')
            summary += f' 입력한 직접 {species} 감축량은 {winner}.'
    sources = [EPA,BPA]
    if mode=='compare':
        sources.append(POWER)
    if '창원시' in fields.get('region',''):
        sources.extend((NEW_PORT,DGT))
        notes.append('창원 진해 신항 7부두 운영사 조회 화면에는 트럭 진입 및 터미널 반입·반출 시각 항목이 있습니다. 공회전 시작·정지나 부두 밖 대기 관측이 필요합니다.')
    tables = {}
    if species and mode not in ('evidence','public'):
        rows = [(label,work[key]) for key,label in METRICS.items() if work[key] is not None and (key!='power' or mode=='compare')]
        if rows:
            tables['같은 기간의 위치별 직접 배출'] = [{'비교 항목':label,'배출물질':species,'양 (kg)':value} for label,value in rows]
    tables['공개 관측 범위'] = [{'사례':'BPT 신선대·감만 터미널','기간':'2021-11~12',
                           '지표':'터미널 내 평균 대기시간','기준 (분)':PUBLIC_WAITS[0],'예약안 (분)':PUBLIC_WAITS[1]}]
    return _envelope(KIND,TITLE,summary,metrics,[],inputs,
                     dict(work=work,method=METHOD,scope_pending=not metrics,source_snapshot={'sources':sources}),
                     notes,adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result != build(**result['adapter_request']):
        raise ValueError('항만 화물차의 입력과 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    mode = fields['mode']
    row = EquationValue
    if mode == 'evidence':
        return ([row('게이트 통과', '차량 ID와 통과 시각'), row('더 필요한 관측', '같은 차량의 대기 시작·시동·정차')],
                [row('검증 절차', '차량·시간대 결합 → 정차하고 엔진을 켠 구간만 합산')],
                [row('확인 범위', '게이트 기록으로 통과 활동을 확인. 공회전 분수는 시동 자료 필요')])
    if mode == 'public':
        return ([row('공표 집계', 'BPT 신선대·감만 · 2021년 11~12월')],
                [row('공표 평균 대기시간 차이', '28.23 − 23.93 = 4.30 분')],
                [row('공표 대기시간', '28.23 → 23.93 분 · 터미널 안')])
    inputs = [row(item['label'],f"{n(item['value']) if isinstance(item['value'],(float,int)) else item['value']} {item['unit']}".strip()
                  + (' · BPA 공개 참고' if item['basis'].startswith('공개 참고') else '')) for item in result['inputs']]
    if work['base_count'] is not None and work['book_count'] is not None:
        inputs.insert(0,row('기준·예약안 전체 방문', f"{n(work['base_count'])} · {n(work['book_count'])} 건"
                           + (' · 예약안은 적재량으로 환산' if load_based_visits(fields) else '')))
    if None not in work['idle']:
        inputs.insert(0,row('기준·예약안 실제 공회전', f"{n(work['idle'][0])} · {n(work['idle'][1])} 분/건"
                          + (f" · 대기 중 {n(fields['idle_share'])}% 적용" if 'idle_share' in fields and
                             not set(IDLE_SHARES)&fields.keys() and not {'base_idle','book_idle'}<=fields.keys() else '')))
    if fields.get('species') and 'idle_factor' in fields:
        inputs.insert(0,row(fields['species']+' 공회전 계수',n(fields['idle_factor'])+' g/시간'))
    if None not in work['waits']:
        inputs.insert(0,row('기준·예약안 대기시간',f"{n(work['waits'][0])} → {n(work['waits'][1])} 분"
                            + (' · BPA 공개 참고' if work['public_wait'] else '')))
        if work['ratio'] is not None:
            inputs.insert(1,row('기준 대비 예약안 방문',n(work['ratio']*100)+'%'))
    if mode=='split' and {'inside_base','inside_book'} <= fields.keys():
        inputs.insert(0,row('기준·예약안 부두 안 실제 공회전',f"{n(fields['inside_base'])} → {n(fields['inside_book'])} 분/건"))
    if mode=='compare' and 'power_off' in fields:
        inputs.insert(0,row('전원공급으로 줄인 실제 공회전',n(fields['power_off'])+' 분/건'))
    steps = []
    wait0,wait1 = work['waits']
    from_load = load_based_visits(fields)
    if from_load:
        growth = f"{n(100+fields['cargo_growth'])}% ÷ {n(100+fields['load_growth'])}%"
        steps.append(row(LOAD_VISITS,f"({growth} − 1) × 100 ≈ {n((work['ratio']-1)*100)}%"))
        if work['book_count'] is not None:
            steps.append(row('예약안 방문 건수 환산',f"{n(work['base_count'])} × [{growth}] ≈ {n(work['book_count'])} 건"))
    if work['wait_change'] is not None:
        ratio = f'({growth})' if from_load else n(work['ratio'])
        relation = '≈' if from_load else '='
        steps.append(row(WAIT_CHANGE, f"({ratio} × {n(wait1)} ÷ {n(wait0)} − 1) × 100 {relation} {n(-work['wait_change']*100)}%"))
    if work['max_growth'] is not None:
        steps.append(row(WAIT_LIMIT, f"({n(wait0)} ÷ {n(wait1)} − 1) × 100 ≈ {n(work['max_growth'])}%"))
    for label,share_key,wait,idle in zip(('기준','예약안'),IDLE_SHARES,work['waits'],work['idle'],strict=True):
        if share_key in fields and share_key.removesuffix('_share') not in fields and wait is not None:
            steps.append(row(label+' 실제 공회전 환산',f"{n(wait)} × {n(fields[share_key])}% = {n(idle)} 분/건"))
    factor = n(fields['idle_factor']) if 'idle_factor' in fields else None
    if fields.get('species') and factor is not None:
        for key,label,count,minutes in (
            ('initial','기준 원래 구간 배출',work['base_count'],work['idle'][0]),
            ('booked','예약안 원래 구간 배출',work['retained'],work['idle'][1]),
            ('destination',METRICS['destination'],work['divert_count'],fields.get('divert_idle')),
            ('adjacent',METRICS['adjacent'],work['retained'],work['extra_idle']),
            ('power',METRICS['power'],work['base_count'],fields.get('power_off')),
        ):
            if work[key] is not None and count is not None and minutes is not None and (key!='power' or mode=='compare'):
                steps.append(row(label, f"{n(count)} × {n(minutes)} ÷ 60 × {factor} ÷ 1,000 = {n(work[key])} kg"))
        if work['detour'] is not None and all(key in fields for key in ('divert_count','detour_km','road_factor')):
            steps.append(row(METRICS['detour'],f"{n(fields['divert_count'])} × {n(fields['detour_km'])} × {n(fields['road_factor'])} ÷ 1,000 = {n(work['detour'])} kg"))
    if 'species' in fields and work['origin_saved'] is not None:
        steps.append(row(METRICS['origin_saved'],f"{n(work['initial'])} − {n(work['booked'])} = {n(work['origin_saved'])} kg"))
    if 'species' in fields and work['shifted'] is not None:
        steps.append(row(METRICS['shifted'],f"{n(work['destination'])} + {n(work['adjacent'])} + {n(work['detour'])} = {n(work['shifted'])} kg"))
    if 'species' in fields and work['net'] is not None:
        steps.append(row(METRICS['net'],f"{n(work['origin_saved'])} − {n(work['shifted'])} = {n(work['net'])} kg"))
    if 'species' in fields and factor is not None and work['inside_saved'] is not None:
        before = f"{n(work['base_count'])} × {n(fields['inside_base'])}"
        after = f"{n(work['retained'])} × {n(fields['inside_book'])}"
        steps.append(row(METRICS['inside_saved'],f"({before} − {after}) ÷ 60 × {factor} ÷ 1,000 = {n(work['inside_saved'])} kg"))
        if work['combined_net'] is not None:
            steps.append(row(METRICS['combined_net'],f"{n(work['net'])} + {n(work['inside_saved'])} = {n(work['combined_net'])} kg"))
    outputs = [row(item['label'],n(item['value'])+' '+item['unit']) for item in result['metrics']]
    return (inputs or [row('비교 범위','같은 기간의 트럭 방문과 원래 대기구간')],
            steps or [row('수치 계산 보류','정차·시동 등 차량의 대기 상태와 적용 단위를 먼저 확인')],
            outputs or [row('다음 확인',missing(fields,work)[1] or result['summary'])])


def summary_columns(result, record):
    """Prioritize the calculations that answer the user's current question."""
    fields = result['adapter_request']['fields']
    mode = fields['mode']
    work = result['document']['work']
    inputs,steps,outputs = record
    if mode=='growth':
        order = (METRICS['net'],WAIT_CHANGE,LOAD_VISITS,WAIT_LIMIT,METRICS['origin_saved'],METRICS['shifted']) if fields.keys() & GROWTH_INPUTS else (
            WAIT_CHANGE,WAIT_LIMIT,METRICS['net'],METRICS['origin_saved'],METRICS['shifted'])
    elif mode=='compare':
        order = tuple(METRICS[key] for key in ('net','power','origin_saved','shifted','detour'))
    else:
        order = tuple(METRICS[key] for key in ('inside_saved','combined_net','origin_saved','adjacent','destination','detour','shifted','net'))

    if mode in ('evidence','public'):
        return record
    equations = {row.label:row for row in steps}
    shown = {row.label:row for row in outputs}
    active = {row.label:row.expression for row in inputs}
    applied = {
        WAIT_CHANGE:('기준·예약안 대기시간','기준 대비 예약안 방문'),
        WAIT_LIMIT:('기준·예약안 대기시간',),
        METRICS['origin_saved']:('기준·예약안 전체 방문','다른 부두 전환 건수','기준·예약안 실제 공회전'),
        METRICS['power']:('기준·예약안 전체 방문','전원공급으로 줄인 실제 공회전'),
        METRICS['shifted']:('다른 부두 전환 건수','잔류 차량당 인근 도로 추가 공회전','전환 차량당 추가 도로거리'),
        METRICS['inside_saved']:('기준·예약안 부두 안 실제 공회전','기준·예약안 전체 방문'),
        METRICS['adjacent']:('잔류 차량당 인근 도로 추가 공회전','다른 부두 전환 건수'),
        METRICS['destination']:('다른 부두 전환 건수','전환 차량당 도착 부두 공회전'),
        METRICS['detour']:('다른 부두 전환 건수','전환 차량당 추가 도로거리','도로 주행 배출계수'),
    }
    labels = [label for label in dict.fromkeys((*order,*shown)) if label in shown and label in equations][:5]
    if not labels:
        return inputs[:5],steps[:5],outputs[:5]
    readings = []
    applied_idling = active.get('기준·예약안 실제 공회전')
    for label in labels:
        if label==METRICS['net']:
            details = f"원래 구간 {n(work['origin_saved'])} kg 감축 · 전환·인근 추가 {n(work['shifted'])} kg"
        elif label==METRICS['combined_net']:
            details = f"부두 밖 순감축 {n(work['net'])} kg · 부두 안 감축 {n(work['inside_saved'])} kg"
        elif label==LOAD_VISITS:
            details = f"물동량 {n(fields['cargo_growth'])}% 변화 · 방문당 적재량 {n(fields['load_growth'])}% 변화"
        else:
            keys = applied.get(label,())
            if label in (METRICS['power'],METRICS['origin_saved'],METRICS['inside_saved']):
                keys = (*keys,f"{fields.get('species')} 공회전 계수")
            details = ' · '.join(active[key] for key in keys if key in active)
            if label==METRICS['origin_saved'] and applied_idling and fields.keys() & set(IDLE_SHARES):
                conversions = [equations[f'{case} 실제 공회전 환산'].expression if f'{case} 실제 공회전 환산' in equations
                               else n(idle)+' 분/건' for case,idle in zip(('기준','예약안'),work['idle'],strict=True)]
                details = details.replace(applied_idling,'기준 '+conversions[0]+' · 예약안 '+conversions[1])
        readings.append(EquationValue(label,details or '같은 기간·비교 대상에서 계산'))
    return readings,[equations[label] for label in labels],[shown[label] for label in labels]
