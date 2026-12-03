"""Conversational exact-quantity assessment; a budget is an optional constraint."""
from copy import deepcopy
import math
from .portfolio_parse import CONFIRM,MENU


def evaluate(fields,resources,question,today):
    from .conversation_models import NeedInput,_envelope,_input,_metric
    from .conversation_parse import SPECIES_KEYS,RATE_FIELDS
    from clicomap.planning.fixed_policy import assess
    from clicomap.reporting.policy_portfolio import summary,plan_rows,effect_rows,uptake_rows,UPTAKE_TITLE
    f=deepcopy(fields);material=resources.get('portfolio')
    from .portfolio import _check_cost_inputs,_check_policy_scope
    _check_policy_scope(f,question);_check_cost_inputs(f)
    if material is None:raise NeedInput('실행 정책의 공개 계수·단가 자료를 준비한 뒤 다시 계산해 주세요.')
    if f.get('boiler_applicants') is not None and f.get('uptake_basis') not in ('planned_scenario','confirmed_execution'):
        actual=int(f['boiler_applicants']);planned=f.get('boiler_quantity')
        raise NeedInput('보일러의 계획 물량'+(' '+str(int(planned))+'대' if planned is not None else '')+'와 신청 가구 '+str(actual)+'가구를 구분하겠습니다. 신청한 가구가 모두 지원 적격·실제 설치 대상인지 확인이 필요합니다. 실제 지원 대수를 알려주시거나, 계획 물량을 가정한 시나리오를 선택해 주세요.',
            ['지원 적격 보일러 정확히'+str(actual)+'대의 효과로 검토']+(['보일러 정확히'+str(int(planned))+'대 설치 계획을 가정해 계산'] if planned is not None else []),
            reason='계획·신청·지원 적격·실제 설치량을 같은 수치로 자동 간주하지 않습니다.',field='boiler_quantity')
    if not f.get('region'):raise NeedInput('어느 시도·시군구에서 실행할 계획인가요?',['서울 강남구','울산 남구'])
    if f.get('years') is None:
        raise NeedInput('지정한 대수의 효과를 평가할 연수(1~3년)를 알려주세요. 예산 없이도 효과와 필요한 지원예약액을 계산할 수 있습니다.',['1년 투자로 검토','3년 투자로 검토'])
    if not 1<=f['years']<=3:raise NeedInput('현재 공개 계수로 연결한 효과 산정은1~3년입니다. 기간을 다시 알려주세요.',['1년 투자로 검토','3년 투자로 검토'])
    quantities={k:f.get(k) for k in ('bus_quantity','boiler_quantity')}
    if all(v is None for v in quantities.values()):
        raise NeedInput('최적화할 상한과 실제로 계산할 대수를 구분하겠습니다. 예: 버스3대·보일러60대를 설치하는 안을 고정해 계산해줘.',reason='지정 실행량을 예산에 맞게 임의로 줄이지 않습니다.')
    # Unmentioned actions are excluded, never filled from an old capacity.
    quantities={k:0 if v is None else int(v) for k,v in quantities.items()}
    planned=f.get('boiler_planned_quantity') if f.get('uptake_basis')=='confirmed_execution' else None
    if f.get('budget_scope')=='total_project_cost':
        raise NeedInput('지정 물량의 배출 효과는 계산할 수 있지만 현재 비용표로 전체 사업비 예산 충족을 판정할 수 없습니다. 전체 설치·민간부담·운영비가 미확보입니다. 합산 공공지원금 범위로 표시할까요?',['합산 공공지원금 예산으로 검토'],reason='지정 실행량과 비용의 부담주체 범위를 구분합니다.')
    if f.get('budget_scope')=='local_only':
        raise NeedInput('효과는 지정 물량대로 계산하지만 현재 비용표는 국비·지방비 합계입니다. 자체재원만의 부담을 판정하려면 분담표가 필요합니다. 합산 공공지원금 범위로 볼까요?',['합산 공공지원금 예산으로 검토'])
    if RATE_FIELDS&f.keys() or {'reduction_pct','industrial_reduction_pct'}&f.keys():
        raise NeedInput('지정 물량 효과는 활동량과 물질별 계수로 계산합니다. 감축률과 기기 효율·목표를 구분해 다시 알려주세요.')
    if f.get('portfolio_basis')!='references_confirmed':
        assumptions=[]
        if quantities['bus_quantity']:
            if f.get('daily_km') is None:assumptions.append('차량은2025 시도 경유 승합차 주행거리 대용값')
            if f.get('speed_kmh') is None:assumptions.append('속도20·30·40km/h 경우')
            assumptions.append('공개 장치 시험기준과 제작군·열화 적용, 실제 도로 성능 검증 전')
        if quantities['boiler_quantity'] or planned:
            if f.get('annual_gas_m3') is None:assumptions.append('보일러 기준 연료 연1000m³/대 가정')
            assumptions.append('동일 열서비스·연구 효율92.3% 적용, 실제 가구 전후 측정 아님')
        scope=(f"당초 보일러 계획 {int(planned):,}대와 확인 실행 {quantities['boiler_quantity']:,}대를 같은 조건에서 비교합니다."
               if planned is not None else '지정한 대수를 고정해 효과를 계산합니다.')
        raise NeedInput(scope+' '+'. '.join(assumptions)+'. 설치 준비기간 기본30일과 공공지원표의 비용 범위를 확인해 주세요. 현장 미확보 값을 이 조건으로 계산할까요?',[CONFIRM],reason='감축률·예산 입력을 요구하지 않으며 실제 자료·대용값·가정을 구분합니다.')
    raw=None if f.get('budget_million') is None else f['budget_million']*1_000_000
    if raw is not None and not math.isclose(raw,round(raw),abs_tol=1e-4,rel_tol=0):raise NeedInput('예산 한도는 정수 원 단위로 알려주세요.')
    goal=f.get('portfolio_goal') or f.get('primary_pollutant') or 'all'
    minima={s:float(f[key+'_minimum_tonnes']) for s,key in SPECIES_KEYS.items() if f.get(key+'_minimum_tonnes') is not None}
    if f.get('minimum_tonnes') is not None:
        if goal in ('all','tradeoffs'):raise NeedInput('최소 감축 목표가 어느 물질인지 알려주세요. 예: NOx 최소0.1톤.')
        minima[goal]=float(f['minimum_tonnes'])
    names={r['code']:r['name'] for r in resources['regions']}
    r=dict(question=question,region=f['region'],region_name=names[f['region']],start=f.get('start') or today,
        years=int(f['years']),budget_krw=None if raw is None else int(round(raw)),goal=goal,mode='fixed_effect',minimum_tonnes=minima,
        allow_mix=f.get('mix_mode')!='single',bus_capacity=None if f.get('bus_capacity') is None else int(f['bus_capacity']),
        boiler_capacity=None if f.get('boiler_capacity') is None else int(f['boiler_capacity']),
        daily_km=f.get('daily_km'),speed_kmh=f.get('speed_kmh'),vehicle_month=f.get('vehicle_month'),
        annual_gas_m3=f.get('annual_gas_m3'),reference_efficiency=f.get('reference_efficiency'),lead_days=int(f.get('lead_days',30)),
        confirmed=True,budget_scope='public_support_reserve',**quantities)
    if planned is not None:
        r['boiler_planned_quantity']=int(planned)
    doc=assess(material,r);u=doc['unit_response'];resolved=u['resolved'];plan=doc['candidates'][0]
    inputs=[_input('산정 방식','지정 물량 고정','','사용자 실행계획 · 수량 최적화 없음'),
        _input('지역',r['region_name']),_input('평가기간',r['years'],'년'),
        _input('시작일',r['start'],'','문장 해석 또는 계산일을 출발점으로 둔 달력 기준'),
        _input('버스 지정 실행량',r['bus_quantity'],'대','계산할 대수 · 가용물량 확인 아님'),
        _input('보일러 지정 실행량',r['boiler_quantity'],'대','계산할 대수 · 가용물량 확인 아님'),
        _input('공공지원금 예산 한도',r['budget_krw'],'원','미입력 시 한도 판정 없음; 산정한 비용과 별도'),
        _input('설치 준비기간',r['lead_days'],'일','질문 입력 또는30일 가정')]
    if f.get('boiler_applicants') is not None:
        inputs.extend([_input('신청 가구 수',f['boiler_applicants'],'가구','사용자 입력 · 실제 설치량과 구분'),_input('물량 구분',f.get('uptake_basis'),'','계획 가정 또는 사용자가 확인한 실행량 · 현장 검증 전')])
    if planned is not None:
        inputs.append(_input('당초 보일러 설치 계획',int(planned),'대','사용자가 제시한 계획 물량 · 비교 가정'))
        stage={'eligible':'사용자가 확인한 적격 물량 · 설치 실적과 구분',
               'installed':'사용자가 알려준 설치 완료 대수 · 현장 자료 검증 전'}.get(f.get('boiler_execution_stage'),
                       '사용자가 확인한 실행 대수 · 현장 자료 검증 전')
        inputs.append(_input('확인한 보일러 실행량의 근거',stage))
    if f.get('cost_detail')=='total_project_breakdown':
        inputs.append(_input('총사업비 별도 표시 요청','설치·민간부담·전체 운영비 추가 자료 필요','','미확보 · 공공지원 한도와 구분','지원금 한도를 총사업비 한도로 바꾸지 않음'))
    if r['bus_quantity']:inputs.extend([_input('버스 일평균 주행거리',resolved['daily_km'],'km/대/일',resolved['daily_basis'],'사용자 입력' if f.get('daily_km') is not None else '2025 시도·사업용·승합차·경유 통계 전용'),
        _input('차량 속도 경우',','.join(str(v) for v in resolved['speeds_kmh']),'km/h','질문 입력 또는20·30·40 고정속도 가정'),
        _input('버스 제작군',resolved['vehicle_month'],'','질문 입력 또는2005-06 제작군 가정')])
    if r['boiler_quantity'] or planned:inputs.extend([_input('보일러 기준 연료량',resolved['annual_reference_gas_m3'],'m³/대/년','질문 입력 또는 연1000m³ 가정'),
        _input('기존 효율',resolved['reference_efficiency'],'비율','질문 입력 또는80% 가정'),
        _input('대안 효율',resolved['policy_efficiency'],'비율','KEEI 연구 전용 · 해당 가구 실측 아님','KEEI2022 heating_context')])
    stages=[dict(stage='emissions',status='partial',reason='지정 물량×연결된 물질별 계수; 미평가 물질·부분 효과 보존')]
    stages.extend(dict(stage=s,status='missing',reason=reason) for s,reason in [('concentration','지역·계절·공동 화학반응 검증모형 연결 필요'),('exposure','같은 농도 경계의 수용 인구·노출자료 필요'),('health','역학계수·기저 발생률과 기간별 노출 연결 필요'),('welfare','실제 사회적 비용·건강 가치평가 연결 필요')])
    metrics=[_metric('지정 실행안 지원예약액',plan['public_cost_krw'],'원','국비·지방비 합계 · 실제 전체 사업비 아님')]
    if r['goal'] in SPECIES_KEYS:metrics.append(_metric(r['goal']+' 최소 경우 순감축',plan['minimum_reductions'][r['goal']],'t','설정한 경우 범위 · 실측 또는 통계적 하한 아님'))
    tables={'지정 실행안':plan_rows(doc)}
    title='지정 물량의 감축 효과 산정'
    if comparison:=doc.get('uptake_comparison'):
        title=UPTAKE_TITLE
        tables[UPTAKE_TITLE]=uptake_rows(doc)
        metrics.append(_metric('공공지원 예약액 변화',comparison['public_cost_change_krw'],'원','확인 실행안 − 당초 계획안'))
        species=doc['primary_pollutant']
        if (change:=comparison['minimum_reductions_change'][species]) is not None:
            metrics.append(_metric(species+' 직접 순감축 변화',change*1000,'kg','같은 기간의 두 안 최소 순감축 차이'))
    return _envelope('portfolio',title,summary(doc),metrics,effect_rows(doc),inputs,doc,doc['conditions'],
        adapter_request=dict(fields=deepcopy(fields),question=question,today=today),tables=tables,stages=stages)
