"""Report shared load, alternatives and independently sourced funding."""

from clicomap.planning.port_ice_load import ICE_RANGES, PEAK_COMPONENTS, PEAK_SOURCES, PLANS, SPECS, assess, missing, peak_source

from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'port_ice_load'
TITLE = '항만 제빙·하역 전력 비교'
METHOD = '같은 제빙·하역 서비스의 월별 부하에서 전력과 디젤 사용, 공급 여력 및 사업비를 나눠 계산합니다.'
FAO = dict(title='FAO 어항 계획·건설·관리 · 제빙 전력 원단위 표 11',
           url='https://www.fao.org/4/i1883e/i1883e.pdf')
MOF = dict(title='해양수산부 2020년 · 목포 북항 서남권 친환경수산종합지원단지',
           url='https://www.mof.go.kr/iframe/doc/ko/selectDoc.do?bbsSeq=10&docSeq=36702&menuSeq=971')
KEPCO = dict(title='한국전력 기본공급약관 · 계약종별 시간대 및 선택요금 2026년 개정',
             url='https://www.kepco.co.kr/home/media/newsroom/notice/boardView.do?boardMngNo=14&boardNo=2651')
EVIDENCE = ('월별 고지서에서는 계량 kWh, 시간대별 전력량·단가, 요금적용전력과 기본료를 확인하세요. '
            '장비별 운전 기록에서는 같은 시각의 kW, 가동시간, 얼음 생산량·하역량과 발전기 경유량을 확인합니다. '
            '같은 날짜·계량기 범위로 맞추면 새벽 동시 부하, 비수기 냉장 유지 부하, 고정비를 구분할 수 있습니다.')
PUBLIC = ('2020년 목포 북항 서남권 수산종합지원단지의 공개 총사업비는 379억원입니다. '
          '정부 50%, 지자체 20%, 목포수협 30%는 위판·가공·제빙·냉장 등을 포함한 전체 시설의 분담입니다.')
SHARE_LABELS = {'user_share':'항만 사용자 부담', 'city_share':'지자체 부담', 'grant_share':'국비 부담'}
ENERGY = '연간 공통 전력량'
PEAK_KWH = '성수기 월 적용 전력량'
IDLE_DIFF = '보강안과 교체안의 비수기 고정비 차이'
CAPITAL_DIFF = '보강안과 교체안의 총비용 차이'


def build(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    mode = fields['mode']
    months = work['months']
    funding = work['funding']
    source = peak_source(fields)
    inactive = ({'peak_energy'} if source=='components' else set(PEAK_COMPONENTS)) if 'peak_basis' in fields else set()
    inputs = [_input(label,fields[key],unit,'보관 입력 · 다른 산정 기준' if key in inactive else
                     '사용자 입력 · 계량·견적 또는 시나리오') for key,(label,unit) in SPECS.items() if key in fields]
    if 'peak_basis' in fields:
        inputs.append(_input('성수기 전력량 산정 기준',PEAK_SOURCES[source],basis='사용자가 지정한 계산 기준'))
    if 'region' in fields:
        inputs.insert(0,_input('대상 지역',fields['region']))
    if months:
        inputs.insert(0,_input('성수기',', '.join(f'{month}월' for month in months),basis='사용자 입력의 시작~종료 월'))
    if fields.get('ice_type'):
        low,high = ICE_RANGES[fields['ice_type']]
        inputs.append(_input('제빙 설비 참고 범위',f'{low}~{high}','kWh/톤','FAO 온대 제빙기·제빙용 냉동기만',FAO['url']))
    sources = [KEPCO]
    if '목포시' in fields.get('region','') or mode=='public':
        sources.append(MOF)
    if 'ice_type' in fields or mode=='evidence':
        sources.append(FAO)
    notes = [
        '매년 같은 성수기·비수기 월을 적용합니다. 월 사용량은 각 기간의 대표값입니다. 비수기 하역이 없어도 냉장 등 잔여 부하는 계량값을 입력합니다.',
        '동시 최대 시점의 계통·디젤 공급과 가용전력을 비교하고 31일 최대 가동 시 공급 가능한 전력량을 대조합니다. 혼합 공급에서 계통 kWh 비중과 최대부하 분담을 따로 입력합니다. 전체 시간대의 설계 용량 검토는 별도입니다.',
        '월 기본료와 비수기 유지비, 기타 연간 운영비가 서로 겹치지 않게 입력합니다. 전력량 단가는 같은 고지서 범위의 유효 단가이며, 계약종별과 적용월에 따라 달라집니다.',
        '총비용은 투자비와 입력한 평가연도의 반복 운영비를 합한 금액입니다. 할인율, 감가상각, 전력 요금 인상, 장비 교체, 잔존가치는 포함되지 않습니다.',
        'FAO 범위는 제빙기와 이에 딸린 냉동기에 한정합니다. 냉장·저빙·하역·다른 설비의 전력량은 따로 합칩니다. 최대부하 kW에는 이 범위를 곱하지 않습니다.',
        '투자비 분담은 입력한 공사 금액에 적용합니다. 미배정분은 누락된 부담 주체가 있거나 비율이 모자란 금액입니다.',
    ]
    metrics = []

    def add(label,value,unit,basis='입력 조건의 모델 계산'):
        if value is not None:
            metrics.append(_metric(label,value,unit,basis))

    if mode in ('compare','idle_cost'):
        add('성수기',work['peak_months'] if months else None,'개월')
        add('비수기',work['quiet_months'],'개월')
        add(ENERGY,work['annual'],'kWh')
        if 'peak_basis' in fields:
            add(PEAK_KWH,work['peak'],'kWh/월','사용자 제공 계량값' if source=='meter' else '제빙량 × 원단위 + 제빙 외 전력량')
        if work['proxy_energy'] and work['peak'] is None:
            add('성수기 월 추정 전력량 하한',work['proxy_energy'][0],'kWh/월','FAO 공개 범위와 사용자 물량·제빙 외 전력량')
            add('성수기 월 추정 전력량 상한',work['proxy_energy'][1],'kWh/월','FAO 공개 범위와 사용자 물량·제빙 외 전력량')
        for key,label in PLANS.items():
            plan = work['plans'][key]
            for name,metric,unit in (('grid_margin','계통 여유','kW'),('diesel_margin','디젤 여유','kW'),
                                     ('fuel','연간 경유','L'),('annual_cost','연간 운영비','원'),
                                     ('idle','비수기 유지비','원'),('quiet_fixed','비수기 고정비','원'),
                                     ('total','평가기간 총비용','원')):
                add(f'{label} {metric}',plan[name],unit)
            if mode=='idle_cost':
                add(f'{label} 비수기 유지비의 운영비 증가율',plan['idle_pct'],'%','비수기 유지비가 없다고 가정한 연간 운영비 대비')
        a,b = work['plans'].values()
        if None not in (a['quiet_fixed'],b['quiet_fixed']):
            add(IDLE_DIFF,b['quiet_fixed']-a['quiet_fixed'],'원')
        if a['capacity_ok'] and b['capacity_ok'] and None not in (a['total'],b['total']):
            add(CAPITAL_DIFF,b['total']-a['total'],'원')
    elif mode=='funding':
        add('분담 대상 투자비',funding['capital'],'원')
        for key,label in SHARE_LABELS.items():
            add(label,funding['split'].get(key),'원')
        if funding['unassigned']:
            add('미배정 투자비',funding['unassigned'],'원')

    if mode=='evidence':
        summary = EVIDENCE
    elif mode=='public':
        summary = PUBLIC
    else:
        preferred = first_labels(mode)
        ordered = {row['label']:row for row in metrics}
        shown = [ordered[key] for key in preferred if key in ordered]
        summary = ' · '.join(f"{row['label']} {n(row['value'])} {row['unit']}" for row in shown[:4])+'.' if shown else METHOD
        if mode=='compare' and months:
            summary += f" 성수기 {work['peak_months']}개월과 비수기 {work['quiet_months']}개월을 적용했습니다."
        if mode=='compare':
            if 'peak_basis' in fields and work['peak'] is not None:
                basis = '계량값' if source=='meter' else '제빙량·원단위 환산'
                summary += f" 성수기 월 {n(work['peak'])} kWh를 적용했습니다({basis})."
            for key,label in PLANS.items():
                plan = work['plans'][key]
                if plan['capacity_ok'] is False:
                    summary += f' {label}은 입력한 부하의 공급 여력이 부족합니다.'
        if mode=='idle_cost' and any(plan['idle'] is not None for plan in work['plans'].values()):
            summary += ' 비수기 월 유지비에 비수기 개월 수를 곱한 만큼 연간 운영비가 늘어납니다. 비수기 고정비에는 기본료도 포함합니다.'
    tables = {}
    if months:
        tables['대표월 부하'] = [{'월':month,'운영 구분':'성수기' if month in months else '비수기',
                            '공통 전력량 (kWh)':work['peak'] if month in months else work['quiet']}
                           for month in [(months[0]+i-1)%12+1 for i in range(12)]]
    if mode in ('idle_cost','compare'):
        tables['두 안의 공급과 비용'] = [
            {'대안':label,'동시부하 공급검토':{True:'충족',False:'여력 부족',None:'자료 확인'}[work['plans'][key]['capacity_ok']],
             '연간 계통 (kWh)':work['plans'][key]['grid_kwh'],'연간 경유 (L)':work['plans'][key]['fuel'],
             '비수기 유지비 (원)':work['plans'][key]['idle'],'비수기 고정비 (원)':work['plans'][key]['quiet_fixed'],
             '비수기 유지비의 운영비 증가율 (%)':work['plans'][key]['idle_pct'],
             '연간 운영비 (원)':work['plans'][key]['annual_cost'],'평가기간 총비용 (원)':work['plans'][key]['total']}
            for key,label in PLANS.items()]
    return _envelope(KIND,TITLE,summary,metrics,[],inputs,
                     dict(work=work,method=METHOD,scope_pending=not metrics,source_snapshot={'sources':sources}),
                     notes,adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result != build(**result['adapter_request']):
        raise ValueError('제빙·하역의 입력과 계산 기록이 일치하지 않습니다.')
    return result


def first_labels(mode):
    if mode=='funding':
        return (*SHARE_LABELS.values(),'미배정 투자비','분담 대상 투자비')
    if mode=='idle_cost':
        return ('장비 교체안 비수기 고정비','전력 보강안 비수기 고정비',IDLE_DIFF,
                '장비 교체안 비수기 유지비','전력 보강안 비수기 유지비')
    return (CAPITAL_DIFF,'장비 교체안 평가기간 총비용','전력 보강안 평가기간 총비용',ENERGY,PEAK_KWH,
            '장비 교체안 계통 여유','전력 보강안 계통 여유','성수기 월 추정 전력량 하한','성수기 월 추정 전력량 상한',
            '장비 교체안 연간 운영비','전력 보강안 연간 운영비')


def columns(result):
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    mode = fields['mode']
    row = EquationValue
    if mode=='evidence':
        return ([row('월별 고지서','계량 kWh·요금적용전력·기본료'),row('장비 자료','시간대별 kW·가동시간·생산량·경유')],
                [row('대조','같은 계량 범위와 시간으로 연결 → 동시부하와 에너지·고정비를 분리')],
                [row('자료 확인','월 사용량과 새벽 최대부하를 각각 확인')])
    if mode=='public':
        return ([row('전체 단지 사업비','379억원 · 2020년 목포 북항')],
                [row('지자체 지분','379 × 20% = 75.8억원')],
                [row('공개 전체 사업 분담','정부 189.5억원 · 지자체 75.8억원 · 수협 113.7억원')])
    inputs = [row(item['label'],f"{n(item['value']) if isinstance(item['value'],(float,int)) else item['value']} {item['unit']}".strip())
              for item in result['inputs']]
    equations = []
    if mode=='funding':
        f = work['funding']
        if f['capital'] is not None:
            inputs.insert(0,row('분담 대상 투자비',n(f['capital'])+' 원'))
            for key,value in f['split'].items():
                equations.append(row(SHARE_LABELS[key],f"{n(f['capital'])} × {n(fields[key])}% = {n(value)} 원"))
            if f['unassigned']:
                total_share = sum(fields[key] for key in f['split'])
                equations.append(row('미배정 투자비',f"{n(f['capital'])} × (100% − {n(total_share)}%) = {n(f['unassigned'])} 원"))
    else:
        peak,quiet,annual = (work[name] for name in ('peak','quiet','annual'))
        busy,slow = work['peak_months'],work['quiet_months']
        if annual is not None:
            equations.append(row(ENERGY,f"{busy} × {n(peak)} + {slow} × {n(quiet)} = {n(annual)} kWh"))
        if peak is not None and peak_source(fields)=='components':
            tonnes,other,rate = fields['ice_tonnes'],fields['other_energy'],fields.get('ice_rate',0)
            formula = f'{n(tonnes)} × {n(rate)} + {n(other)}' if tonnes else f'제빙 생산량 0톤 · 제빙 외 {n(other)}'
            equations.append(row(PEAK_KWH,f'{formula} = {n(peak)} kWh/월'))
        elif peak is not None and 'peak_basis' in fields:
            equations.append(row(PEAK_KWH,f'성수기 계량값 {n(peak)} kWh/월 적용'))
        if work['proxy_energy'] and peak is None:
            low,high = ICE_RANGES[fields['ice_type']]
            formula = f"{n(fields['ice_tonnes'])} × {low}~{high} + {n(fields['other_energy'])}"
            a,b = work['proxy_energy']
            equations.append(row('제빙을 포함한 성수기 월 추정 전력량',f"{formula} = {n(a)}~{n(b)} kWh/월"))
        if work['months']:
            equations.append(row('비수기',f'12 − {busy} = {slow}개월'))
        for key,label in PLANS.items():
            plan = work['plans'][key]
            if plan['grid_margin'] is not None and f'{key}_capacity' in fields:
                equations.append(row(label+' 계통 여유',f"{n(fields[f'{key}_capacity'])} − {n(plan['grid_kw'])} = {n(plan['grid_margin'])} kW"))
            if plan['idle'] is not None and f'{key}_idle_om' in fields:
                equations.append(row(label+' 비수기 유지비',f"{slow} × {n(fields[f'{key}_idle_om'])} = {n(plan['idle'])} 원"))
            if mode=='idle_cost' and plan['idle_pct'] is not None:
                denominator = plan['annual_cost']-plan['idle']
                equations.append(row(label+' 비수기 유지비의 운영비 증가율',
                                     f"{n(plan['idle'])} ÷ {n(denominator)} × 100 ≈ {n(plan['idle_pct'])}%"))
            if plan['quiet_fixed'] is not None and slow:
                base,maintenance = (n(fields[f'{key}_{name}']) for name in ('monthly_base','idle_om'))
                equations.append(row(label+' 비수기 고정비',f"{slow} × ({base} + {maintenance}) = {n(plan['quiet_fixed'])} 원"))
            if plan['electricity'] is not None:
                share = n(fields[f'{key}_share'])
                amounts = n(peak*busy),n(quiet*slow)
                prices = tuple(n(fields.get(name,0)) for name in ('peak_price','quiet_price'))
                equations.append(row(label+' 전력량 요금',
                                     f"({amounts[0]} × {prices[0]} + {amounts[1]} × {prices[1]}) × {share}% = {n(plan['electricity'])} 원"))
            if plan['fuel_cost'] is not None and plan['fuel'] is not None and 'fuel_price' in fields:
                equations.append(row(label+' 경유비',f"{n(plan['fuel'])} × {n(fields['fuel_price'])} = {n(plan['fuel_cost'])} 원"))
            if plan['annual_cost'] is not None:
                expenses = [plan[name] for name in ('electricity','fuel_cost','base','idle')]+[fields[f'{key}_annual_om']]
                equations.append(row(label+' 연간 운영비',f"{' + '.join(map(n,expenses))} = {n(plan['annual_cost'])} 원"))
            if plan['total'] is not None:
                equations.append(row(label+' 평가기간 총비용',
                                     f"{n(fields[f'{key}_capital'])} + {n(fields['years'])} × {n(plan['annual_cost'])} = {n(plan['total'])} 원"))
        a,b = work['plans'].values()
        if None not in (a['quiet_fixed'],b['quiet_fixed']):
            equations.append(row(IDLE_DIFF,f"{n(b['quiet_fixed'])} − {n(a['quiet_fixed'])} = {n(b['quiet_fixed']-a['quiet_fixed'])} 원"))
        if a['capacity_ok'] and b['capacity_ok'] and None not in (a['total'],b['total']):
            equations.append(row(CAPITAL_DIFF,f"{n(b['total'])} − {n(a['total'])} = {n(b['total']-a['total'])} 원"))
    outputs = [row(item['label'],n(item['value'])+' '+item['unit']) for item in result['metrics']]
    if mode=='compare' and 'peak_basis' not in fields and peak_source(fields)=='components' and work['peak'] is not None:
        outputs.append(row(PEAK_KWH,n(work['peak'])+' kWh/월'))
    return (inputs or [row('공통 서비스','같은 제빙·하역 생산과 계량 범위')],
            equations or [row('계산 전 확인','같은 생산량과 동시부하·월 청구 항목')],
            outputs or [row('다음 확인',missing(fields,work)[1] or result['summary'])])


def summary_columns(result,record):
    fields = result['adapter_request']['fields']
    mode = fields['mode']
    work = result['document']['work']
    inputs,steps,outputs = record
    if mode in ('public','evidence'):
        return record
    if mode=='compare' and ('peak_basis' in fields or peak_source(fields)=='components' and work['peak'] is not None):
        available = {row.label:row for row in inputs}
        formulas = {row.label:row for row in steps}
        results = {row.label:row for row in outputs}
        row = EquationValue
        values = {}
        if '성수기' in available and work['annual'] is not None:
            values[ENERGY] = (available['성수기'].expression+f" · 성수기 월 {n(work['peak'])} · 비수기 월 {n(work['quiet'])} kWh")
        if work['peak'] is not None:
            if peak_source(fields)=='meter':
                values[PEAK_KWH] = f"계량값 {n(fields['peak_energy'])} kWh/월"
            elif fields['ice_tonnes']:
                values[PEAK_KWH] = (f"제빙 {n(fields['ice_tonnes'])} 톤/월 · 원단위 {n(fields['ice_rate'])} kWh/톤 · "
                                    f"제빙 외 {n(fields['other_energy'])} kWh/월")
            else:
                values[PEAK_KWH] = f"제빙 생산 0톤 · 제빙 외 {n(fields['other_energy'])} kWh/월"
        for key,label in PLANS.items():
            plan = work['plans'][key]
            if plan['total'] is not None:
                values[label+' 평가기간 총비용'] = (f"초기비 {n(fields[f'{key}_capital'])}원 · "
                                               f"운영비 {n(plan['annual_cost'])}원/년 · {n(fields['years'])}년")
        if CAPITAL_DIFF in formulas:
            a,b = work['plans'].values()
            values[CAPITAL_DIFF] = f"장비 교체안 {n(a['total'])}원 · 전력 보강안 {n(b['total'])}원"
        order = (ENERGY,PEAK_KWH,CAPITAL_DIFF,*first_labels(mode))
        labels = [label for label in dict.fromkeys(order) if label in values and label in formulas and label in results][:5]
        if labels:
            return ([row(label,values[label]) for label in labels],[formulas[label] for label in labels],[results[label] for label in labels])
    if mode=='funding':
        first_inputs = ('분담 대상 투자비',*(SPECS[key][0] for key in SHARE_LABELS))
    elif mode=='idle_cost':
        first_inputs = ('성수기',*(SPECS[f'{plan}_{suffix}'][0] for plan in PLANS for suffix in ('monthly_base','idle_om')))
    else:
        first_inputs = ('성수기','성수기 월 공통 전력량','비수기 월 공통 전력량','공통 동시 최대 부하','제빙 설비 참고 범위')
    order = first_labels(mode)

    def prioritize(rows, labels):
        available = {item.label:item for item in rows}
        return [available[key] for key in dict.fromkeys((*labels,*available)) if key in available][:5]

    return (prioritize(inputs,first_inputs),
            prioritize(steps,(*order,'제빙을 포함한 성수기 월 추정 전력량')),
            prioritize(outputs,order))
