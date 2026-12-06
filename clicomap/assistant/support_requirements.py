"""Conversational target-cost inversion; fiscal ceiling is optional."""
from copy import deepcopy
import math
from .portfolio_parse import CONFIRM
from .target_basis import legacy_average_rates,legacy_effective_minima


def evaluate(fields,resources,question,today):
    from .conversation_models import NeedInput,_envelope,_input,_metric
    from .conversation_parse import SPECIES_KEYS,RATE_FIELDS
    from .portfolio import _check_policy_scope,_check_cost_inputs
    from clicomap.planning.support_requirements import assess,unit_response
    from clicomap.reporting.support_requirements import summary,plans,effects
    from clicomap.reporting.policy_portfolio import annual_goal_note
    f=deepcopy(fields);_check_policy_scope(f,question);_check_cost_inputs(f)
    if not resources.get('portfolio'):raise NeedInput('실행 단위의 공개 근거를 읽지 못했습니다.')
    if not f.get('region'):raise NeedInput('어느 시도·시군구의 필요한 지원규모를 검토할까요?',['서울 강남구','울산 남구'])
    if f.get('years') is None:raise NeedInput('평가할 연수(1~3년)를 알려주세요. 목표 감축량에 필요한 예산을 역산하므로 예산 상한은 입력하지 않아도 됩니다.',['1년 투자로 검토','3년 투자로 검토'])
    if not 1<=f['years']<=3:raise NeedInput('현재 단위 효과의 검토 근거는1~3년입니다. 원래 기간의 계수를 추가하거나 기간을 다시 알려주세요.')
    if f.get('budget_scope') in ('local_only','total_project_cost'):
        raise NeedInput('현재 연결 단가는 공공지원 합계와 표시된 유지관리 예약액입니다. 말씀하신 자체재원·총사업비의 최소금액을 같은 단가로 계산할 수 없습니다. 부담주체별 실제 비용을 보완하거나 공공지원 합계 범위로 검토해 주세요.',['합산 공공지원금 예산으로 검토'])
    if RATE_FIELDS&f.keys() or {'reduction_pct','industrial_reduction_pct'}&f.keys():raise NeedInput('필요 지원규모는 실행 단위 효과와 물질별 질량 목표로 역산합니다. 입력한 감축률과 목표량의 뜻을 먼저 확인해 주세요.')
    if f.get('boiler_applicants') is not None and f.get('uptake_basis')!='confirmed_execution':
        raise NeedInput('신청 가구 수와 실제 지원·시공 가능한 상한을 구분해야 합니다. 지원 적격 보일러의 최대 대수를 알려주세요.',field='boiler_capacity')
    minima={s:float(f[k+'_minimum_tonnes']) for s,k in SPECIES_KEYS.items() if f.get(k+'_minimum_tonnes') is not None}
    averages=legacy_average_rates(f)
    named=minima.keys()|averages.keys()
    goal=f.get('portfolio_goal') or f.get('primary_pollutant') or (next(iter(named)) if len(named)==1 else None)
    if goal not in SPECIES_KEYS:raise NeedInput('필요 지원규모를 비교할 우선 물질을 알려주세요. 물질별 톤수를 임의로 합산하지 않습니다.',['NOx 우선','직접 PM2.5 우선'])
    if f.get('minimum_tonnes') is not None:minima[goal]=float(f['minimum_tonnes'])
    minima=legacy_effective_minima(f,int(f['years']),minima)
    if not minima:raise NeedInput('목표 물질과 최소 감축량을 함께 알려주세요. 예: NOx 최소100kg.')
    if f.get('capacity_mode')=='site' and (f.get('bus_capacity') is None or f.get('boiler_capacity') is None):
        raise NeedInput('현장 지원·시공 상한을 알려주세요. 예: 버스 최대3대, 보일러 최대60대. 해당 대상이 없으면0대라고 적어주세요.')
    raw=None if f.get('budget_million') is None else f['budget_million']*1_000_000
    if raw is not None and not math.isclose(raw,round(raw),abs_tol=1e-4,rel_tol=0):raise NeedInput('예산 상한이 있다면 정수 원 단위로 알려주세요.')
    names={r['code']:r['name'] for r in resources['regions']}
    request=dict(question=question,region=f['region'],region_name=names[f['region']],start=f.get('start') or today,years=int(f['years']),
        budget_krw=None if raw is None else int(round(raw)),goal=goal,mode='min_cost',minimum_tonnes=minima,allow_mix=f.get('mix_mode')!='single',
        bus_capacity=None if f.get('bus_capacity') is None else int(f['bus_capacity']),boiler_capacity=None if f.get('boiler_capacity') is None else int(f['boiler_capacity']),
        daily_km=f.get('daily_km'),speed_kmh=f.get('speed_kmh'),vehicle_month=f.get('vehicle_month'),annual_gas_m3=f.get('annual_gas_m3'),
        reference_efficiency=f.get('reference_efficiency'),lead_days=int(f.get('lead_days',30)),confirmed=f.get('portfolio_basis')=='references_confirmed',budget_scope='public_support_reserve')
    if not request['confirmed']:
        # Inspect exactly the native model's unit responses before asking for
        # consent to defaults that cannot establish the requested constraint.
        preview=unit_response(resources['portfolio'],request)
        active=[a for a in preview['actions'] if a['capacity']!=0]
        needed={goal,*minima}
        missing=lambda a:{s for s in needed if any(values.get(s) is None for values in a['effects_kg'].values())}
        if active and any(minima.values()) and all(missing(a) for a in active):
            detail='; '.join(a['name']+': '+', '.join(sorted(missing(a))) for a in active)
            raise NeedInput('현재 연결한 후보에는 동시 목표·우선 물질의 효과 근거가 부족합니다. '+detail+'. 미평가 물질을0으로 보아 목표를 통과시키지 않습니다. 입력한 지역·기간·목표는 유지하며, 해당 기술의 전후 질량 계수를 보완해야 합니다.',
                reason='필요한 효과 계수가 없는 상태에서 대용값 사용 동의를 먼저 반복하지 않습니다.')
        raise NeedInput('연결된 대형 경유버스 PM·NOx 장치와 가정용 LNG 보일러 지원 두 경로 안에서 목표 달성에 필요한 대수·지원예약액을 역산합니다. 예산 상한은 필요하지 않습니다. 기본 차량은2005-06 제작군이며 현행 사업용 차령·장착·잔여 운행기간 및 관내 적격 재고는 확인되지 않았습니다. 차량 시도 평균 주행량·20/30/40km/h 경우, 보일러 연1000m³·효율80%→92.3%, 설치 준비30일과 공개 지원표를 사용합니다. 미입력한 상한은 가용 재고로 보지 않습니다. 이 설계 시나리오로 필요한 규모를 살펴볼까요?',
            [CONFIRM,'현장 물량을 입력할게요'],reason='필요 물량·지원규모의 역산과 실제 실행 가능한 정책 추천을 구분합니다.')
    doc=assess(resources['portfolio'],request);selected=next((p for p in doc['candidates'] if p['id']==doc['best_id']),None)
    inputs=[_input('지역',request['region_name']),_input('평가 시작일',request['start'],'','질문 입력 또는 계산일을 출발점으로 둔 가정'),
        _input('평가기간',request['years'],'년'),_input('공공지원 예산 상한',request['budget_krw'],'원','미입력 시 필요한 지원규모를 상한 없이 역산'),
        _input('역산 범위','연결한 기술·단가 안의 필요 대수','','관내 재고·실행적격 미검증 · 전체 정책 최적해 아님')]
    inputs.extend(_input(s+' 연평균 최소 순감축 목표',v*1000,'kg/년','사용자 동시 제약') for s,v in averages.items())
    inputs.extend(_input(s+' 최소 순감축 목표',v,'t','연평균 목표의 평가기간 환산' if s in averages else '사용자 동시 제약')
                  for s,v in minima.items())
    for a in doc['unit_response']['actions']:inputs.extend([_input(a['name']+' 지원예약액 단가',a['public_cost_krw'],'원/대','공개 지원표 · 실제 설치·운영 총비용 아님'),_input(a['name']+' 현장 상한',a['capacity'],'대',a['capacity_basis'])])
    resolved=doc['unit_response']['resolved']
    inputs.extend([_input('설치 준비기간',request['lead_days'],'일','사용자 입력 또는30일 검토 가정'),
        _input('버스 일평균 주행거리',resolved['daily_km'],'km/대/일',resolved['daily_basis']),
        _input('버스 속도 경우',resolved['speeds_kmh'],'km/h','사용자 입력 또는20/30/40 고정속도 경우 · 관측 분포 아님'),
        _input('버스 제작군',resolved['vehicle_month'],'','사용자 입력 또는2005-06 제작군 가정 · 현재 적격 재고 미확보'),
        _input('보일러 연간 기준 연료량',resolved['annual_reference_gas_m3'],'m³/대/년','사용자 입력 또는 연1000m³ 검토 가정'),
        _input('기존 보일러 효율',resolved['reference_efficiency'],'비율','사용자 입력 또는80% 검토 가정'),
        _input('대안 보일러 효율',resolved['policy_efficiency'],'비율','KEEI 연구 적용값 · 현장 실측 아님')])
    if f.get('cost_detail'):inputs.append(_input('총사업비 별도 표시 요청','실제 설치·민간부담·전체 운영비 자료 필요','','지원금 역산과 구분'))
    metrics=[_metric('필요 지원규모 산정',doc['status'],'','근거·물량·예산 범위의 판정')]
    if selected:metrics=[_metric('최소 필요 지원예약액',selected['public_cost_krw'],'원','계산 가능한 연결 후보·설계 시나리오 안의 최소값; 전체 사업비 아님')]
    if selected:
        metrics.extend(_metric(s+' 조건부 연평균 순감축',value*1000/f['years'],'kg/년','같은 제한 시나리오의 평가기간 누적값 ÷ 평가 연수')
                       for s in averages if (value:=selected['minimum_reductions'].get(s)) is not None)
    if doc['budget_gap_krw'] is not None:metrics.append(_metric('입력 예산 대비 부족액',doc['budget_gap_krw'],'원','필요 지원예약액과 선언한 상한 비교'))
    return _envelope('requirements','감축 목표의 필요 공공지원규모',summary(doc)+annual_goal_note(averages,int(f['years']),minima),metrics,effects(doc),inputs,doc,doc['conditions'],
        adapter_request=dict(fields=deepcopy(fields),question=question,today=today),tables={'단일·복합 필요 규모':plans(doc)})
