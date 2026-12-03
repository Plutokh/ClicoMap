"""Separate wheel-wash logistics, tailpipe emissions and road dust evidence."""

from clicomap.planning.construction_dust import CAPSS
from clicomap.planning.wheelwash import EPA_K, SPECS, assess, missing, silt_reference

from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND='wheelwash'
TITLE='공사장 공용·개별 세륜 비교'
METHOD='같은 통과 건수와 기간에서 세륜 비용을 비교하고, 시간당 처리 여력과 공회전 및 포장도로 재비산을 따로 확인합니다.'
ATTRIBUTION=('경계 밖 측정소 한 곳의 농도에는 두 현장과 배경·다른 도로의 영향이 함께 들어옵니다. '
             '각 현장의 기여를 나누려면 상풍·하풍 또는 복수 지점의 같은 시간대 측정, 풍향·풍속, 각 현장의 작업·차량 기록이 필요합니다.')
OVERLAP=('포장·세륜·덮개가 같은 배출에 순차 작용할 때는 앞 단계에서 남은 양에 다음 감축률을 적용합니다. '
         '각 감축률이 앞 단계의 잔여량 기준인지 확인하고, 토사 반출 질량과 공기 중 PM의 저감률을 구분합니다.')
SOURCES={
    'law':dict(title='대기환경보전법 시행규칙 별표 14 · 수송 단계의 시설과 조치',
               url='https://www.law.go.kr/LSW/flDownload.do?flSeq=171403033'),
    'joint':dict(title='비산먼지 저감대책 추진업무처리규정 · 제7조 제2항',
                 url='https://www.law.go.kr/admRulLsInfoP.do?admRulSeq=2100000267676'),
    'hanam':dict(title='하남시 · 상산곡동 공사장의 세륜과 내부 도로 토사 점검',
                 url='https://www.hanam.go.kr/sotong/selectCvplRceptWebView.do?cvplCode=DSTLDR&key=9201&pageIndex=5&pageUnit=10&rceptNo=9217&searchCnd=all'),
    'epa':dict(title='미국 EPA AP-42 §13.2.1 · 포장도로 재비산과 적용 범위',
               url='https://www.epa.gov/sites/default/files/2020-10/documents/13.2.1_paved_roads.pdf'),
    'idle':dict(title='미국 EPA 이동오염원 배출목록 지침 · 도로 차량 대기와 공회전',
                url='https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P1014J1S.TXT'),
    'monitor':dict(title='미국 EPA 토공 먼지 관리 지침 · 같은 시간대의 상풍·하풍 PM10 관측',
                   url='https://www.epa.gov/system/files/documents/2024-11/pcb-fugitive-dust-manual-final-11-25-24_508adc.pdf'),
}
LABELS={'sep':'개별안','shared':'공용안'}
COST_DIFF='공용안과 개별안의 비용 차이'
IDLE_DIFF='공용안과 개별안의 공회전 배출 차이'
ROAD_DIFF='공용안과 개별안의 도로 재비산 차이'
PM_REMAIN='순차 적용 후 남은 배출량'
PM_CUT='세 대책의 합계 감축량'
CONTROL_NAMES={'pave':'포장','wash':'세륜','cover':'덮개'}


def priorities(mode):
    if mode=='growth':
        return ('개별안 물량 변경 운영비 차이','공용안 물량 변경 운영비 차이')
    if mode=='idle':
        return (IDLE_DIFF,'개별안 공회전 배출','공용안 공회전 배출','개별안 공회전 시간','공용안 공회전 시간')
    if mode=='road':
        return (ROAD_DIFF,'개별안 도로 재비산','공용안 도로 재비산','대상 포장구간 총 주행')
    if mode=='combined':
        return (PM_CUT,PM_REMAIN)
    return (COST_DIFF,'개별안 총비용','공용안 총비용','공용 시간당 처리 여력','A 시간당 처리 여력','B 시간당 처리 여력')


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope,_input,_metric

    work=assess(fields)
    mode=fields['mode']
    inputs=[_input(label,fields[key],unit,'사용자 입력 · 현장 기록 또는 시나리오') for key,(label,unit) in SPECS.items() if key in fields]
    for key,label in (('region','대상 지역'),('idle_species','공회전 물질'),('road_species','재비산 물질')):
        if key in fields:
            inputs.insert(0,_input(label,fields[key]))
    if fields.get('dry_paved') and fields.get('road_species') in EPA_K:
        inputs.append(_input('EPA 입경 계수',EPA_K[fields['road_species']],'g/VKT','EPA AP-42 포장도로 표 13.2.1-1',SOURCES['epa']['url']))
    public_silt=silt_reference(fields) if mode=='road' else None
    if public_silt is not None:
        inputs.append(_input(SPECS['silt_sep'][0],public_silt,'g/m²',
                            '공개 참고값 · CAPSS Ⅶ 표 12-3 '+fields['silt_reference'],CAPSS['url']))
    if fields.get('same_stream'):
        inputs.append(_input('중복 적용의 분모','직전 단계 남은 배출',basis='사용자가 명시한 순차 비교 조건'))
    metrics=[]

    def add(label,value,unit,basis='입력 조건의 모델 계산'):
        if value is not None:
            metrics.append(_metric(label,value,unit,basis))

    def difference(label,a,b,unit):
        if a is not None and b is not None:
            add(label,b-a,unit,'공용안 − 개별안')

    a,b=work['plans'].values()
    if mode=='growth':
        for label,row in zip(LABELS.values(),(a,b),strict=True):
            add(label+' 물량 변경 운영비 차이',row['increase'],'원','변경 후 − 기준 · 같은 단가와 고정비')
    elif mode=='idle':
        for label,row in zip(LABELS.values(),(a,b),strict=True):
            add(label+' 공회전 시간',row['idle_hours'],'시간')
            add(label+' 공회전 배출',row['idle'],'kg',fields.get('idle_species',''))
        difference(IDLE_DIFF,a['idle'],b['idle'],'kg')
    elif mode=='road':
        x,y=(item['kg'] for item in work['road'].values())
        add('개별안 도로 재비산',x,'kg',fields.get('road_species','')+(' · 도로 등급 공개 참고값' if public_silt is not None else ''))
        add('공용안 도로 재비산',y,'kg',fields.get('road_species',''))
        add('대상 포장구간 총 주행',work['vkt'],'대·km')
        difference(ROAD_DIFF,x,y,'kg')
    elif mode=='combined':
        add(PM_REMAIN,work['remaining'],'kg')
        add(PM_CUT,work['removed'],'kg')
    elif mode=='compare':
        add('개별안 총비용',a['total'],'원')
        add('공용안 총비용',b['total'],'원')
        difference(COST_DIFF,a['total'],b['total'],'원')
        for key,value in zip(('A','B','공용'),(*work['separate_margin'],work['shared_margin']),strict=True):
            add(key+' 시간당 처리 여력',value,'대/시간')
    sources=[SOURCES[key] for key in ('law','joint')]
    if '하남시' in fields.get('region',''):
        sources.append(SOURCES['hanam'])
    if mode in ('road','combined','attribution'):
        sources.append(SOURCES['epa'])
    if mode=='idle':
        sources.append(SOURCES['idle'])
    if mode=='attribution':
        sources.append(SOURCES['monitor'])
    if public_silt is not None:
        sources.append({**CAPSS,'scope':'본문 256쪽, 표 12-3. 일반 도로 등급의 silt 참고값.'})
    notes=[
        '총비용은 같은 평가기간의 고정비와 대당 세륜 운영비를 합칩니다. 우회운송·대기 비용이나 추가 물 처리비가 있으면 단가 또는 고정비의 경계를 맞춰 포함해야 합니다.',
        '시간당 처리 여력은 첨두 도착률과 유효 처리능력의 차이입니다. 하루 차량 수만으로 시간대별 대기행렬을 추정할 수 없습니다.',
        '공용 설치 검토는 해당 사업의 신고 조건, 관할 협의와 실제 우회·세척 계획을 확인합니다. 제7조의 공동 시설 협의는 특별관리지역의 해당 절차입니다.',
        '공회전은 엔진을 켜고 정차한 실측 또는 가정만 포함합니다. 재비산은 같은 건조 포장구간의 전체 교통량·평균 중량·노면 실트부하를 사용하며, 분리된 우회 도로와 제동·타이어 및 배기관 배출은 별도입니다.',
    ]
    if mode=='attribution':
        summary=ATTRIBUTION
    elif mode=='combined' and not metrics:
        summary=OVERLAP
    else:
        by_label={row['label']:row for row in metrics}
        ordered=[by_label[label] for label in priorities(mode) if label in by_label]
        summary=' · '.join(f"{row['label']} {n(row['value'])} {row['unit']}" for row in ordered[:4])+'.' if ordered else METHOD
        if mode=='compare' and work['shared_ok'] is False:
            summary+=' 공용안은 입력한 동시 첨두 처리능력이 부족합니다.'
        if mode=='compare' and work['separate_ok'] is False:
            summary+=' 개별안은 한 곳 이상에서 첨두 처리능력이 부족합니다.'
        if mode=='growth' and metrics:
            summary+=' 고정비와 대당 운영비가 유지되는 조건의 차이입니다.'
        if mode=='idle' and any(row['idle'] is not None for row in (a,b)):
            summary+=f" 배출물질은 {fields['idle_species']}입니다."
        if public_silt is not None:
            summary+=' 개별안 실트부하는 CAPSS 도로 등급 참고값을 적용했습니다. 공용안은 같은 구간의 별도 실트부하가 필요합니다.' if 'silt_shr' not in fields else ' 개별안 실트부하는 CAPSS 도로 등급 참고값입니다.'
    tables={}
    if mode=='compare' or mode in ('idle','road') and any(row['total'] is not None for row in (a,b)):
        tables['기간 비용과 용량']=[
            {'대안':label,'총비용 (원)':row['total'],'첨두 처리능력 판정':{True:'충족',False:'부족',None:'미확인'}[status]}
            for label,row,status in (('개별안',a,work['separate_ok']),('공용안',b,work['shared_ok']))]
    if work['stages'] and mode=='combined':
        tables['순차 배출 수지']=[{'대책':CONTROL_NAMES[row['key']],'이전 배출 (kg)':row['before'],
                             '추가 감축 (kg)':row['removed'],'남은 배출 (kg)':row['remaining']} for row in work['stages']]
    return _envelope(KIND,TITLE,summary,metrics,[],inputs,
                     dict(work=work,method=METHOD,scope_pending=not metrics,source_snapshot={'sources':sources}),
                     notes,adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result!=build(**result['adapter_request']):
        raise ValueError('세륜 비교의 입력과 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    fields=result['adapter_request']['fields']
    work=result['document']['work']
    mode=fields['mode']
    row=EquationValue
    if mode=='attribution':
        return ([row('관측','경계 밖 단일 측정소의 농도'),row('확인할 보조 자료','배경·풍향·현장별 작업시간')],
                [row('한 시각의 농도 수지','관측 = 배경 + A 현장 영향 + B 현장 영향 + 다른 배출원')],
                [row('기여율 보류','상풍·하풍 또는 복수 지점 자료가 필요')])
    inputs=[row(item['label'],f"{n(item['value']) if isinstance(item['value'],(float,int)) else item['value']} {item['unit']}".strip()
                +(' · 공개 참고' if '공개 참고값' in item['basis'] else ''))
            for item in result['inputs']]
    steps=[]

    def get(key):
        return n(fields[key])

    def difference(label,a,b,unit):
        if a is not None and b is not None:
            symbol='≈' if label==ROAD_DIFF else '='
            steps.append(row(label,f"{n(b)} − {n(a)} {symbol} {n(b-a)} {unit}"))

    if mode in ('compare','growth','idle'):
        for key,label in LABELS.items():
            plan=work['plans'][key]
            if mode=='compare' and plan['total'] is not None:
                steps.append(row(label+' 총비용',f"{get(key+'_fixed')} + {get('trips')} × {get('days')} × {get(key+'_unit')} = {n(plan['total'])} 원"))
            if mode=='growth' and plan['increase'] is not None:
                steps.append(row(label+' 물량 변경 운영비 차이',
                                 f"({get('next_trips')} − {get('trips')}) × {get('days')} × {get(key+'_unit')} = {n(plan['increase'])} 원"))
            if mode=='idle' and plan['idle'] is not None:
                steps.append(row(label+' 공회전 배출',
                                 f"{get('trips')} × {get('days')} × {get(key+'_idle')} ÷ 60 × {get('idle_factor')} ÷ 1,000 = {n(plan['idle'])} kg"))
        a,b=work['plans'].values()
        if mode=='compare':
            difference(COST_DIFF,a['total'],b['total'],'원')
            for label,key,rate,margin in (('A','sep_a_capacity','peak_a',work['separate_margin'][0]),
                                     ('B','sep_b_capacity','peak_b',work['separate_margin'][1]),
                                     ('공용','shared_capacity','peak_shared',work['shared_margin'])):
                if margin is not None:
                    steps.append(row(label+' 시간당 처리 여력',f"{get(key)} − {get(rate)} = {n(margin)} 대/시간"))
        if mode=='idle':
            difference(IDLE_DIFF,a['idle'],b['idle'],'kg')
    elif mode=='road':
        if work['vkt'] is not None:
            steps.append(row('대상 포장구간 총 주행',f"{get('traffic')} × {get('length')} × {get('days')} = {n(work['vkt'])} 대·km"))
        for key,label in (('sep','개별안'),('shr','공용안')):
            mass=work['road'][key]
            if mass['kg'] is not None:
                k=n(EPA_K[fields['road_species']])
                silt=fields.get('silt_'+key,silt_reference(fields) if key=='sep' else None)
                calculation=f"{k} × {n(silt)}^0.91 × {get('fleet_weight')}^1.02 × {n(work['vkt'])} ÷ 1,000"
                steps.append(row(label+' 도로 재비산',f"{calculation} ≈ {n(mass['kg'])} kg"))
        difference(ROAD_DIFF,*[data['kg'] for data in work['road'].values()],'kg')
    elif mode=='combined' and work['stages']:
        for stage in work['stages']:
            key=stage['key']
            steps.append(row(CONTROL_NAMES[key]+' 후 남은 배출',
                             f"{n(stage['before'])} × (1 − {get(key)}%) = {n(stage['remaining'])} kg"))
        steps.append(row(PM_CUT,f"{get('base_mass')} − {n(work['remaining'])} = {n(work['removed'])} kg"))
    outputs=[row(item['label'],n(item['value'])+' '+item['unit']) for item in result['metrics']]
    return (inputs or [row('비교 범위','두 토공사 현장과 동일 세륜·도로 경계')],
            steps or [row('계산 전 확인',OVERLAP if mode=='combined' else METHOD)],
            outputs or [row('다음 확인',missing(fields,work)[1] or result['summary'])])


def summary_columns(result,record):
    fields=result['adapter_request']['fields']
    mode=fields['mode']
    inputs,steps,outputs=record
    inputs=list(inputs)
    if mode=='compare' and {'sep_fixed','shared_fixed','sep_unit','shared_unit'}<=fields.keys():
        for key,label in LABELS.items():
            inputs.append(EquationValue(label+' 고정비·단가',
                                         f"{n(fields[key+'_fixed'])} 원 · {n(fields[key+'_unit'])} 원/대"))
    if mode=='compare' and {'peak_shared','shared_capacity'}<=fields.keys():
        inputs.append(EquationValue('공용 도착률·처리능력',
                                    f"도착 {n(fields['peak_shared'])} 대/시간 · 처리 {n(fields['shared_capacity'])} 대/시간"))
    if mode=='idle' and {'sep_idle','shared_idle'}<=fields.keys():
        inputs.append(EquationValue('개별·공용 대당 실제 공회전',f"{n(fields['sep_idle'])} · {n(fields['shared_idle'])} 분/대"))
    first_inputs={
        'growth':('하루 덤프트럭 통과','변경 후 하루 덤프트럭 통과','평가 가동일','개별안 대당 세륜 운영비','공용안 대당 세륜 운영비'),
        'compare':('하루 덤프트럭 통과','평가 가동일','개별안 고정비·단가','공용안 고정비·단가',
                   '공용 도착률·처리능력','공용 구간 동시 첨두 도착률'),
        'idle':('공회전 물질','하루 덤프트럭 통과','평가 가동일','개별·공용 대당 실제 공회전','공회전 배출계수'),
        'road':('재비산 물질','EPA 입경 계수','포장구간 전체 차군 평균 중량','개별안 노면 실트부하','공용안 노면 실트부하'),
        'combined':('중복 적용 전 기준 배출량','중복 적용의 분모','포장 순차 감축률','세륜 순차 감축률','덮개 순차 감축률'),
    }.get(mode,())

    def prioritized(items,labels):
        available={item.label:item for item in items}
        return [available[key] for key in dict.fromkeys((*labels,*available)) if key in available][:5]

    return prioritized(inputs,first_inputs),prioritized(steps,priorities(mode)),prioritized(outputs,priorities(mode))
