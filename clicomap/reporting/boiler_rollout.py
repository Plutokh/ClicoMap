"""Expose the appropriated, expected, and observed stages of a support program."""

from clicomap.planning.boiler_rollout import FIELDS, KIND, STAGES, assess
from clicomap.planning.boiler_rollout_effects import FIELDS as EFFECT_FIELDS, assess as effect_assessment
from clicomap.planning.boiler_program_notices import notice_for
from clicomap.planning.documents import fingerprint
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


CITY_NOTICE = notice_for('30000',2025)
DONGGU_EVIDENCE = {
    'closed': dict(title='대전 동구 2025회계연도 성과보고서 · 1021~1022쪽',
                   url='https://www.donggu.go.kr/dg/attach/9ee485f5fe84c67a155b125eeca60305/9a9db098b587ee18b321c826f3707a49#page=245',
                   sha256='c689016d64e4ace688f25d371c609b4f155fbc9c503484d17a3e431278b33534',
                   units=191, amount=114_600_000, budget=120_000_000),
    'earlier': dict(title='대전 동구 2026 주요업무계획 242쪽 · 앞서 공개한 2025년 지급 성과',
                 url='https://www.donggu.go.kr/dg/download/viewer/1770973023293/index.html',
                 sha256='da6e3c91f4fed8462378add65d714b1cf7affc87abdc6a9c3b13b188a01fbf18', units=141, amount=84_600_000),
    'notice': dict(title=CITY_NOTICE['title'],url=CITY_NOTICE['url'], rate=CITY_NOTICE['rate_krw']),
}
SCOPE = '대상, 접수, 적격 확인, 설치 완료, 보조금 지급을 같은 사업과 기준일로 맞춥니다. 보조금은 설치비의 일부이며 재원별 편성 한도와 가구 자부담을 따로 계산합니다.'
LIMITS = [
    '가구당 1대, 같은 단가를 전제로 한 상한입니다. 신청은 중복을 제거하고 설치 완료는 검수 기록으로, 지급은 집행 원장으로 확인합니다.',
    '신청률은 명시한 시나리오입니다. 자부담 변화가 신청률에 미친 인과효과 및 설치 완료율은 별도 관측이 필요합니다.',
    '설치비와 지원금을 비교하는 재정 모형입니다. 실제 연료 사용과 환경효과는 별도 자료에 근거해 계산합니다.',
]
LABELS = {'city':'시비', 'public':'전체 공공지원 예산', 'notice':'공고 물량'}
PAYER = {'city':'시비 추가지원','discount':'설치업체 할인'}
PROJECTED_APPLICATIONS = '기준 신청 가구 · 시나리오'
PROJECTED_COSTS = {'total':'예상 신청자 전원 지원 시 전체 공공지원액', 'city':'예상 신청자 전원 지원 시 시비'}
FUEL_VOLUME = '가스 사용량 절감'
FUEL_SAVINGS = '연료 변동비 절감'
EFFECT_LIMITS = ('한 번에 교체를 완료한 대수가 평가기간 내내 같은 유효열을 공급하는 비교입니다. 월별 가스량은 전국 비중을 전용한 추정입니다.',
                 '직접 배출의 순감축은 교체 전에서 후를 뺀 값입니다. 음수는 배출 증가이며, 농도와 건강효과는 별도 평가가 필요합니다.')


def _row(label,value,unit,expression,basis,*,approximate=False):
    return dict(label=label,value=value,unit=unit,expression=f"{expression} {'≈' if approximate else '='} {n(value)} {unit}",basis=basis)


def _capacity_rows(fields, work):
    rows = []
    for key in ('city','public'):
        if key in work['caps']:
            rate = work['city_unit' if key=='city' else 'total_unit']
            budget = fields[key+'_budget_krw']
            rows.append(_row(f'{LABELS[key]} 기준 편성 상한',work['caps'][key],'가구',
                             f'⌊{n(budget)} ÷ {n(rate)}⌋','확정 재원별 조건의 계산'))
    for prefix, share, total in (('기준','base_share','projected'),('변경 후','after_share','projected_after')):
        if (count := work[total]) is not None:
            rows.append(_row(prefix+' 신청 가구 · 시나리오',count,'가구',
                      f"⌊{n(fields['target'])} × {n(fields[share])}%⌋",'사용자가 지정한 참여 가정'))
    if work['upper'] is not None and (work['target'] is not None or work['demand'] is not None or 'notice' in work['caps']):
        values = [*work['caps'].values(),*(v for v in (work['target'],work['demand']) if v is not None)]
        label = ('적격 확인까지 적용한 지원 상한' if 'eligible' in work['counts'] else '대상·신청 조건을 적용한 지원 상한'
                 if work['demand'] is not None else '대상 가구를 적용한 지원 상한')
        rows.append(_row(label,work['upper'],'가구',
                         f"min({', '.join(n(value) for value in values)})",'편성·수요 조건의 상한'))
    if work['alternative'] is not None:
        values = [*work['after_caps'].values(),*(v for v in (work['target'],work['projected_after']) if v is not None)]
        if work['projected_after'] is None:
            label = '자부담 변경 후 예산·대상 상한'
            basis = '변경 후 신청률 확인 전의 재정상 상한'
        else:
            label = '자부담 변경 후 지원 상한'
            basis = '명시한 변경 후 신청률과 편성 조건의 상한'
        if fields.get('payer')=='city' and 'city' not in work['after_caps']:
            basis += ' · 시비 별도 한도 미적용'
        rows.append(_row(label,work['alternative'],'가구',f"min({', '.join(n(value) for value in values)})",basis))
        if work['upper'] is not None and work['projected_after'] is not None and work['demand'] is not None:
            rows.append(_row('변경 후 지원 상한 차이',work['alternative']-work['upper'],'가구',
                             f"{n(work['alternative'])} − {n(work['upper'])}",basis))
    return rows


def _cost_rows(fields, work):
    rows = []
    if work['base_copay'] is not None and {'install_price','total_unit_krw'}<=fields.keys():
        rows.append(_row('가구당 자부담',work['base_copay'],'원',
                         f"{n(fields['install_price'])} − {n(work['total_unit'])}",'설치비에서 전체 공공지원액 차감'))
    if work['delta'] is not None:
        rows.append(_row('가구당 자부담 감소',work['delta'],'원',
                         f"{n(work['base_copay'])} − {n(work['after_copay'])}",'사용자가 설정한 자부담 비교'))
    if work['delta'] is not None and fields.get('payer')=='city' and work['city_unit'] is not None:
        rows.append(_row('변경 후 가구당 시비',work['city_unit']+work['delta'],'원',
                         f"{n(work['city_unit'])} + {n(work['delta'])}",'자부담 감소분의 시비 추가지원'))
    return rows


def _projected_support(work):
    """Show the cost of a stated assumption before any budget limit is applied."""
    if work['projected'] is None:
        return []
    count = work['projected']
    return [_row(label,count*unit,'원',f'{n(count)} × {n(unit)}',
                 '예상 신청 가구가 모두 적격·지원된다는 가정 · 지원 상한·집행 실적과 구분')
            for key,label in PROJECTED_COSTS.items() if (unit := work[key+'_unit']) is not None]


def _effects_rows(effect):
    before,after = n(effect['baseline_gas']),n(effect['policy_gas'])
    rows = [_row(s+' 직접 순감축',record['reduction_kg'],'kg',
                 f"({before} × {n(record['reference_ef_kg_1000m3'])} − {after} × {n(record['scenario_ef_kg_1000m3'])}) ÷ 1,000",
                 '국내 시험 배출계수 · 같은 LNG 유효열 시나리오',approximate=True)
            for s,record in sorted(effect['mass'].items(),key=lambda item:item[0]!='NOx')]
    volume = _row(FUEL_VOLUME,effect['gas_reduction'],'m³',
                  f"{before} × (1 − {n(effect['efficiency']*100)} ÷ {n(effect['after_efficiency']*100)})",
                  '동일 유효열을 가정한 교체 전과 후의 가스량 차이',approximate=True)
    costs = [] if effect['fuel_savings'] is None else [
        _row(FUEL_SAVINGS,round(effect['fuel_savings']),'원',f"{n(effect['gas_reduction'])} × {n(effect['price'])}",
             '사용자가 입력한 같은 부피 단위의 변동단가 · 기본료와 보조금 구분',approximate=True)]
    return [*rows[:1],*costs,volume,*rows[1:]]


def _effect_details(fields,effect,inputs,tables,sources):
    from clicomap.assistant.conversation_models import _input

    reference = fields['effect_reference']
    boiler,monthly_source = reference['boiler'],reference['profile']['source']
    sources.extend([*reference['sources'],monthly_source])
    inputs.extend([_input('효과 산정 설치 대수',effect['units'],'대',effect['count_basis']),
                   _input('효과 평가 기간',f"{effect['start']} – {effect['end']}",'','이미 교체를 마친 상태의 활동 가정'),
                   _input('교체 전 대당 연간 가스량',effect['annual_gas'],'m³/대/년',
                          '사용자 입력' if 'effect_annual_gas' in fields else '명시한 대용 가정'),
                   _input('교체 전 효율',effect['efficiency']*100,'%','사용자 입력' if 'effect_efficiency' in fields else '명시한 대용 가정'),
                   _input('교체 후 효율',effect['after_efficiency']*100,'%',boiler['efficiency_source']),
                   _input('월별 비중 누계',effect['gas_weight'],'연간 비중','전국 가정용 도시가스 월별 비중 대용',monthly_source['url'])])
    if effect['price'] is not None:
        inputs.append(_input('가스 변동단가',effect['price'],'원/m³','사용자 입력 · 보조금과 구분'))
    tables['직접 배출 · 같은 유효열'] = [
        {'물질':key,'교체 전 계수(kg/1,000m³)':row['reference_ef_kg_1000m3'],
         '교체 후 계수(kg/1,000m³)':row['scenario_ef_kg_1000m3'], '교체 전(kg)':row['reference_kg'],
         '교체 후(kg)':row['scenario_kg'],'직접 순감축(kg)':row['reduction_kg']}
        for key,row in effect['mass'].items()]
    tables['월별 가스 사용량 추정'] = [
        {'기간':f"{row['year']:04d}-{row['month']:02d}",'반영 일수':row['active_days'],
         '교체 전(m³)':before,'교체 후(m³)':before*effect['efficiency']/effect['after_efficiency']}
        for row in effect['monthly'] for before in [row['seasonal_reference_gas_m3']*effect['units']]]


def _application_cases(work,tables):
    if not work['cases']:
        return []
    tables['신청률별 가구·재원 비교'] = [
        {'신청률(%)': row['rate'],'신청 가구': row['requests'],'예산상 지원 상한(가구)':row['upper'],
         '상한의 전체 공공지원액(원)':row['public_spend'],'상한의 시비(원)':row['city_spend'],
         '전체 공공지원액 대입식':f"{n(row['upper'])} × {n(work['total_unit'])}" if row['public_spend'] is not None else '전체 단가·재정 상한 확인',
         '시비 대입식':f"{n(row['upper'])} × {n(work['city_unit'])}" if row['city_spend'] is not None else '시비 단가·재정 상한 확인'}
        for row in work['cases']]
    rows = []
    for case in work['cases']:
        if case['requests'] is None:
            continue
        rate = n(case['rate'])
        requested = f"⌊{n(work['target'])} × {rate}%⌋"
        if case['upper'] is None:
            rows.append(_row(f'신청률 {rate}%의 신청 가구',case['requests'],'가구',requested,'입력 신청률의 가정'))
        else:
            caps = ', '.join(n(value) for value in work['caps'].values())
            rows.append(_row(f'신청률 {rate}%의 지원 상한',case['upper'],'가구',f'min({requested}, {caps})',
                             '지원 대상과 가정 신청률, 적용 가능한 재원 기준'))
    return rows


def _public_context(fields, tables):
    if fields.get('region')!='30110':
        return [DONGGU_EVIDENCE['notice']] if fields.get('public_rate_cap') else []
    sources = list(DONGGU_EVIDENCE.values())
    closed, earlier = (DONGGU_EVIDENCE[key] for key in ('closed','earlier'))
    tables['대전 동구 공개 근거'] = [
        {'구분':'본사업 예산','내용':f"2025년 본사업 예산 {closed['budget']:,}원",'사용 범위':'2025회계연도 성과보고서의 사업비 · 시비 단독 한도와 구분'},
        {'구분':'공고','내용':'2025년 대전시 지원 한도 600,000원/대','사용 범위':'광역 사업 공고 · 동구 별도 시비 한도나 지급 실적으로 사용하지 않음'},
        {'구분':'회계연도 결산','내용':f"2025년 {closed['units']:,}대 지원 · {closed['amount']:,}원 집행",
         '사용 범위':'동구 성과보고서의 집계 · 신청·적격 및 가구별 설치 검수 기록은 별도'},
        {'구분':'앞서 공개된 업무계획','내용':f"2025년 {earlier['units']:,}대 · {earlier['amount']:,}원",
         '사용 범위':'업무계획에 실린 성과 · 회계연도 결산과 집계 기준일 차이는 공개 원문에서 확인되지 않음'},
    ]
    return sources


def build(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    tables = {}
    sources = _public_context(fields, tables)
    paid = DONGGU_EVIDENCE['closed'] if fields.get('region')=='30110' and fields.get('show_reference_paid') else None
    effect = None if paid else effect_assessment(fields,work)
    if paid:
        rows = [_row('2025년 공표 지원 실적',paid['units'],'대',f"성과보고서 지원 집계 {n(paid['units'])}",'대전 동구 2025회계연도 성과보고서'),
                _row('2025년 예산 집행률',100*paid['amount']/paid['budget'],'%',
                     f"{n(paid['amount'])} ÷ {n(paid['budget'])} × 100",'성과보고서의 본사업 예산 대비 결산'),
                _row('공개 실적의 대당 평균 지급액',paid['amount']/paid['units'],'원/대',
                     f"{n(paid['amount'])} ÷ {n(paid['units'])}",'대전 동구 공표 결산과 지원 대수')]
    else:
        actual = [_row(FIELDS[key][0],work['counts'][key],'가구',f"집계 원장 {n(work['counts'][key])}",
                       f"사용자 제공 · {fields['as_of']} 기준") for key in ('installed','applied','eligible','paid') if key in work['counts']]
        capacity = _capacity_rows(fields,work)
        costs = _cost_rows(fields,work)
        cases = _application_cases(work,tables)
        if fields.get('focus')=='cost':
            rows = [*costs, *capacity, *actual]
        elif fields.get('focus')=='stages' and actual:
            rows = [*actual, *capacity, *costs]
        elif cases:
            rows = [*cases, *capacity, *costs, *actual]
        elif 'after_share' in fields and work['alternative'] is not None:
            rows = [*capacity[-2:], *capacity[:-2], *costs, *actual] if capacity[-1]['label']=='변경 후 지원 상한 차이' else [*capacity, *costs, *actual]
        else:
            rows = [*capacity, *actual, *costs]
        if fields.get('effect_interest') and fields.get('focus') not in ('stages','cost') and work['projected'] is not None:
            applications = next(row for row in capacity if row['label']==PROJECTED_APPLICATIONS)
            rows = [applications,*_projected_support(work),*(row for row in rows if row is not applications)]
    inputs = []
    for key,(label,unit) in FIELDS.items():
        if key not in fields or key in STAGES and not work['counts'] or paid and key!='region_name':
            continue
        value = PAYER[fields[key]] if key=='payer' else fields[key]
        source = None
        basis = '사용자 확인 조건'
        if key=='total_unit_krw' and fields.get('public_rate_cap'):
            source,basis = CITY_NOTICE,'2025년 공고의 적용 상한'
            if work['total_unit']!=fields[key]:
                inputs.append(_input('공고상 대당 최대 지원액',fields[key],'원','2025년 대전시 공고의 상한',source['url']))
                basis = '공고 상한과 입력 설치비 중 작은 값'
        if key=='public_budget_krw' and fields.get('public_budget_reference'):
            source,basis = DONGGU_EVIDENCE['closed'],'대전 동구 2025회계연도 성과보고서의 사업 예산'
        if key=='prior_project_budget_krw':
            basis = '이전 대화의 전체 사업비 · 공공지원 한도에는 사용하지 않음'
        if key in ('city_unit_krw','total_unit_krw'):
            value = work['city_unit' if key=='city_unit_krw' else 'total_unit']
        inputs.append(_input(label,value,unit,basis,source['url'] if source else '질문·후속 응답'))
    if paid:
        inputs.extend(_input(label,paid[key],unit,'대전 동구 2025회계연도 성과보고서',paid['url']) for key,label,unit in
                      (('units','공표 지원 대수','대'),('budget','공표 보급사업 예산','원'),('amount','공표 보조금 집행액','원')))
    if work['cases'] and not paid:
        rates = ' · '.join(f"{n(case['rate'])}%" for case in work['cases'])
        inputs.append(_input('비교할 신청률',rates,'','사용자가 지정한 시나리오'))
    if effect is not None:
        effect_rows = _effects_rows(effect)
        rows = [*effect_rows,*rows] if fields.get('focus')=='effects' else [*rows,*effect_rows]
        _effect_details(fields,effect,inputs,tables,sources)
    if rows:
        tables['대입식과 기준'] = [{'항목':row['label'],'대입식':row['expression'],'기준':row['basis']} for row in rows]
    if not paid:
        tables['사업의 단계별 실적'] = [
            {'단계':label,'입력':work['counts'].get(key,'기준일·집계 확인'), '확인 자료':evidence}
            for key,label,evidence in (('applied','신청','신청번호별 접수대장'),('eligible','적격 확인','소득·노후설비 및 중복지원 심사 기록'),
                                       ('installed','설치 완료','완료일·설치 확인서 또는 검수 기록'),('paid','지급','지급일·지급액이 있는 보조금 집행 원장'))]
    summary = ' · '.join(f"{row['label']} {n(row['value'])}{row['unit']}" for row in rows[:3]) or SCOPE
    if not paid and work['cases'] and fields.get('focus') not in ('cost','stages'):
        funding = [('전체 공공지원액','public_spend'),('시비','city_spend')]
        if scope := next(((label,key) for label,key in funding if work['cases'][0][key] is not None),None):
            label, key = scope
            examples = ' · '.join(f"{n(row['rate'])}%일 때 {n(row[key])}원" for row in work['cases'][:3])
            summary += f'\n\n{label}은 {examples}입니다.'
    if paid:
        summary = f"2025년 대전 동구 결산은 {paid['units']:,}대 지원, {paid['amount']:,}원 집행입니다. 예산 집행률 {n(rows[1]['value'])}%였습니다."
    elif effect is not None:
        summary += (f"\n\n{effect['start']}–{effect['end']}에 설치를 마친 {n(effect['units'])}대로 계산했습니다. "
                    '예상 신청 가구와 실제 설치 집계는 지원 단계에서 확인할 수 있습니다.')
    elif fields.get('effect_interest') and fields.get('focus')!='cost' and not fields.get('effect_requested'):
        summary += (f"\n\n{fields['effect_interest']}까지 평가하려면 실제 또는 가정 설치 대수와 평가기간이 필요합니다. "
                    '예상 신청 가구는 설치 완료 집계와 별도로 표시합니다.')
    title = ('대전 동구 · 2025년 친환경 보일러 지원 결산' if paid else
             '가정용 보일러 · 교체 효과와 지원 단계' if effect is not None else '가정용 보일러 · 예산과 지원 단계')
    document = dict(work=work,method=SCOPE,source_snapshot=dict(sources=sources))
    if effect is not None:
        document['effect'] = effect
    return _envelope(KIND,title,summary,
                     [_metric(row['label'],row['value'],row['unit'],row['basis']) for row in rows[:3]],rows,inputs,
                     document, [*LIMITS[:2],*EFFECT_LIMITS] if effect is not None else LIMITS,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    original = fingerprint({key:value for key,value in result.items() if key!='seal'})
    if result['seal']!=original or build(**result['adapter_request'])['seal']!=original:
        raise ValueError('가구 보일러 지원에 적용한 입력과 계산이 일치하지 않습니다.')
    return result


def columns(result):
    groups = {}
    for row in result['inputs']:
        label,unit,value = (row[key] for key in ('label','unit','value'))
        group = ('공개 지급 보고' if label.startswith('공표') else '재원과 단가' if unit=='원' else
                 '지원·집계 조건' if unit in ('가구','%') or '기준일' in label else '사업 범위')
        shown = n(value) if type(value) in (int,float) else value
        groups.setdefault(group,[]).append(f'{label} {shown}{unit}')
    inputs = [EquationValue(group,' · '.join(values)) for group,values in groups.items()]
    if not result['metrics']:
        return inputs or [EquationValue('평가 범위',result['title'])], [EquationValue('수치 계산 보류',SCOPE)], [
            EquationValue('확인할 조건','단계별 집계의 기준일 또는 적용할 설치비·지급액')]
    if 'effect' in result['document']:
        return inputs, [EquationValue(row['label'],row['expression']) for row in result['rows']], [
            EquationValue(row['label'],f"{n(row['value'])} {row['unit']}") for row in result['rows']]
    return inputs, [EquationValue(row['label'],row['expression']) for row in result['rows'][:3]], [
        EquationValue(row['label'],f"{n(row['value'])} {row['unit']}") for row in result['metrics']]


def summary_columns(result, columns):
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    metric_labels = [row['label'] for row in result['metrics']]
    if not metric_labels:
        return columns
    applied = {}
    if fields.get('effect_interest') and work['projected'] is not None:
        applied[PROJECTED_APPLICATIONS] = f"대상 {n(work['target'])}가구 · 신청률 {n(fields['base_share'])}%"
        applied.update({label:f"예상 신청 {n(work['projected'])}가구 · 가구당 {n(unit)}원"
                        for key,label in PROJECTED_COSTS.items() if (unit := work[key+'_unit']) is not None})
    if effect := result['document'].get('effect'):
        baseline = (f"{n(effect['units'])}대 × {n(effect['annual_gas'])} m³/대/년 × {effect['gas_weight']:.10g}"
                    f" ≈ {n(effect['baseline_gas'])} m³")
        efficiency = f"효율 {n(effect['efficiency']*100)}% → {n(effect['after_efficiency']*100)}%"
        applied[FUEL_VOLUME] = baseline+'\n'+efficiency
        if effect['price'] is not None:
            applied[FUEL_SAVINGS] = f"가스 절감 {n(effect['gas_reduction'])} m³ · {n(effect['price'])}원/m³"
        applied.update({s+' 직접 순감축':f"가스 {n(effect['baseline_gas'])} → {n(effect['policy_gas'])} m³\n"
                        f"배출계수 {n(row['reference_ef_kg_1000m3'])} → {n(row['scenario_ef_kg_1000m3'])} kg/1,000m³"
                        for s,row in effect['mass'].items()})
    if set(metric_labels)<=applied.keys():
        return [EquationValue(label,applied[label]) for label in metric_labels],columns[1][:3],columns[2][:3]
    return columns[0],columns[1][:3],columns[2][:3]
