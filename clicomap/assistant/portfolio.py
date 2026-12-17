"""Conversation adapter over public execution-unit evidence and integer plans."""
from copy import deepcopy
from datetime import date
import math
import re

from .portfolio_parse import CONFIRM,MENU
from .target_basis import legacy_average_rates,legacy_effective_minima

COST_INPUTS={'investment','operating','savings','industrial_investment','industrial_operating','industrial_savings','discount_pct','price_year','tariff','unit_support_krw'}


def _check_requested_scope(fields):
    from .conversation_models import NeedInput
    if fields.get('portfolio_menu')=='supported':return
    if fields.get('execution_vehicle')=='truck':
        raise NeedInput('화물차 계수·지원 자격과 버스 장치 계수는 다릅니다. 말씀하신 화물차를 버스로 바꾸어 계산하지 않습니다. 화물차 실행 경로를 보완하거나 비교할 기술 범위를 명시해 주세요.',[MENU],reason='차종을 밝힌 새 질문은 기존 두 후보에 자동 대체하지 않습니다.')
    if fields.get('execution_scope')=='outside_supported_menu':
        raise NeedInput('질문한 기술·시설 또는 결합 정책을 경유버스 장치와 가정용 LNG 보일러로 자동으로 바꾸어 계산하지 않습니다. 원래 기술의 효과·비용과 범위를 보완하거나 연결된 두 후보로 범위를 명시해 주세요.',[MENU],reason='일반적인 대용값 동의는 정책 종류를 바꾸는 동의가 아닙니다.')


def _check_policy_scope(fields,question):
    _check_requested_scope(fields)
    if fields.get('portfolio_menu')=='supported':return
    pattern=r'운행\s*제한|통행\s*규제|가동\s*조정|전기차|전기버스|전기\s*전환|공사장|항만|조리매연|히트펌프|전기\s*보일러|(?:LPG|등유|화목|펠릿|연탄|중유|기름)\s*(?:난방|보일러)?|도시가스\s*미공급|집진시설|저녹스\s*버너|발전소'
    active=[]
    for match in re.finditer(pattern,question,re.I):
        after=question[match.end():match.end()+18]
        if re.match(r'\s*(?:은|는|을|를|이|가)?\s*(?:제외|말고|아니라|아니고|빼고|하지\s*말)',after):continue
        active.append(match[0])
    if active:
        from .conversation_models import NeedInput
        raise NeedInput('현재 이 계산의 실행 계수·단가는 대형 경유버스 PM·NOx 동시저감장치와 일반 LNG→콘덴싱 보일러입니다. 말씀하신 '+', '.join(dict.fromkeys(active))+'의 장치·연료·실행 방식을 자동으로 바꾸어 계산하지 않습니다. 연결한 후보 범위로 검토할까요?',[MENU],reason='정책 이름·연료·기술이 다른 경우 같은 대수라도 효과 계수를 전용하지 않습니다.')


def _check_cost_inputs(fields):
    if 'unit_support_krw' in fields:
        from .conversation_models import NeedInput
        from .capacity_intake import PUBLIC_EFFECT_COST
        raise NeedInput('앞서 정한 대당 지원금은 사용자 신규 사업 설계입니다. 현재 효과 모형의 지원금 표는 별도 공개 참고 단가를 사용하므로 같은 지출로 자동 취급하지 않습니다. 효과와 공개 지원표의 참고 비용을 별도 조건으로 검토할까요?',[PUBLIC_EFFECT_COST],reason='이전 설계 단가를 숨기거나 효과 모형의 공개 지원단가로 몰래 바꾸지 않습니다.')
    if COST_INPUTS&fields.keys():
        from .conversation_models import NeedInput
        raise NeedInput('말씀하신 설치비·운영비·절감액·할인 또는 가격 기준은 현재 두 실행 후보의 공공지원 단가 계산에 연결되지 않았습니다. 전체 사업비와 지원금 단가를 구분해야 합니다. 공개 지원표 기준으로 비교하려면 아래에서 선택해 주세요.',
            ['합산 공공지원금 예산으로 검토'],reason='입력한 비용 조건을 무시한 채 적용된 것처럼 계산하지 않습니다.')


def _portfolio_v1(fields,resources,question,today):
    from .conversation_models import NeedInput,_envelope,_input,_metric
    from .conversation_parse import SPECIES_KEYS,RATE_FIELDS
    from clicomap.planning.policy_portfolio import assess
    from clicomap.reporting.policy_portfolio import annual_goal_note,summary,plan_rows,effect_rows
    f=deepcopy(fields)
    material=resources.get('portfolio')
    if material is None:raise NeedInput('실행 정책의 공개 근거를 읽지 못했습니다. 자료를 준비한 뒤 다시 검토해 주세요.')
    if f.get('boiler_applicants') is not None and f.get('uptake_basis') not in ('planned_scenario','confirmed_execution'):
        count=int(f['boiler_applicants'])
        raise NeedInput('신청 가구 '+str(count)+'가구를 지원 적격·실제 시공 가능한 보일러 상한으로 보아도 되는지 확인해 주세요. 신청 수와 계획 상한을 같은 값으로 자동 간주하지 않습니다.',
            ['지원 적격 보일러 최대'+str(count)+'대까지만 비교'],field='boiler_capacity',reason='지원 적격성과 실제 참여 상한을 사용자에게 확인하며 현장 검증으로 간주하지 않습니다.')
    if not f.get('region'):raise NeedInput('어느 시도·시군구의 정책을 검토할까요?',['서울 강남구','부산 해운대구','울산 남구'])
    years=f.get('years')
    if years is None:
        if f.get('days') is not None:
            raise NeedInput('연결된 두 정책은 장치·보일러를 설치하는 투자입니다. 이틀 같은 긴급 규제의 대체안으로 바로 시행된다고 가정하지 않습니다. 1~3년 투자로 검토할까요?',
                ['1년 투자로 검토','3년 투자로 검토'])
        raise NeedInput('평가할 연수(1~3년)를 알려주세요. 설치 후 같은 기간의 효과를 비교합니다.',['1년 투자로 검토','3년 투자로 검토'])
    if not 1<=years<=3:raise NeedInput('현재 장치 성능 근거는3년 또는16만km까지입니다. 3년 이내로 비교할까요?',['3년 투자로 검토'])
    if f.get('budget_million') is None:raise NeedInput('공공지원금 합계 예산은 얼마인가요? 예시 금액은 가정이며 사업 규모에 맞게 입력해 주세요.',['예산 1억원','예산 5억원'])
    if f.get('budget_scope')=='total_project_cost':
        raise NeedInput('말씀하신 전체 사업비에는 설치·자부담·전체 운영비가 필요하지만 현재 연결 단가는 공공지원금과 일부 유지관리 예약액입니다. 이 예산으로 총사업비 충족을 판정할 수 없습니다. 공공지원금 범위로 예비 비교할까요?',
            ['합산 공공지원금 예산으로 검토'],reason='전체 사업비 한도를 보조금 한도로 바꾸어 계산하지 않습니다.')
    if f.get('budget_scope')=='local_only':
        raise NeedInput('현재 단가는 국비·시도비·구비를 나누지 않은 지원금 합계입니다. 자체재원 분담표가 없어 시비·구비 한도를 판정할 수 없습니다. 합산 공공지원금으로 예비 검토할까요?',
            ['합산 공공지원금 예산으로 검토'],reason='국비와 지방비를 임의로 배분하지 않습니다.')
    unsupported=bool(re.search(r'운행\s*제한|가동\s*조정|전기차|전기버스|공사장|항만|조리매연',question))
    if unsupported and f.get('portfolio_menu')!='supported':
        raise NeedInput('실행 대수와 예산을 자동 연결한 후보는 현재 대형 경유버스 PM·NOx 장치와 가정용 LNG 보일러 지원입니다. 말씀하신 다른 정책은 이 조합의 계산 후보로 대체하지 않습니다. 연결된 후보로 범위를 정해 검토할까요?',
            [MENU],reason='조사한47개 경로와 자동 계산할 실행 후보를 구분합니다.')
    goal=f.get('portfolio_goal') or f.get('primary_pollutant')
    averages=legacy_average_rates(f)
    if goal is None:
        if f.get('objective')=='min_cost':
            declared=[s for s,key in SPECIES_KEYS.items() if f.get(key+'_minimum_tonnes') is not None or s in averages]
            if len(declared)==1:goal=declared[0]
    if goal is None:
        raise NeedInput('무엇을 우선해서 줄일까요? NOx와 직접 PM2.5의 순위는 다를 수 있습니다.',
            ['NOx 우선','직접 PM2.5 우선'] if f.get('objective')=='min_cost' else ['NOx 감축량 최대','직접 PM2.5 감축량 최대','둘 다 대표 대안 비교'],reason='다른 물질의 톤수를 더한 임의 종합점수를 만들지 않습니다.')
    if goal not in ('NOx','PM2.5','CO','PM10','tradeoffs'):
        raise NeedInput('연결한 실행 후보의 '+str(goal)+' 효과 근거가 없어 우선안을 계산할 수 없습니다. NOx·직접 PM2.5 또는 대표 대안으로 검토할까요?',
            ['NOx 감축량 최대','직접 PM2.5 감축량 최대','둘 다 대표 대안 비교'])
    if RATE_FIELDS&f.keys() or {'reduction_pct','industrial_reduction_pct'}&f.keys():
        raise NeedInput('이 비교는 공개 계수·장치 기준과 실행 대수로 효과를 계산합니다. 감축률을 덮어쓰려면 기존 순감축 목표 비교를 사용하거나, 실제 주행량·연료량·물량 근거를 알려주세요.')
    if f.get('portfolio_basis')!='references_confirmed':
        if f.get('capacity_mode')=='site' and (f.get('bus_capacity') is None or f.get('boiler_capacity') is None):
            raise NeedInput('지원·시공 가능한 대수를 알려주세요. 예: 버스3대, 보일러60대. 대상이 없으면0대라고 적어주세요. 감축률은 입력하지 않아도 됩니다.',reason='가구 수·차량 수를 지원 적합 대수로 간주하지 않습니다.')
        missing=[]
        if f.get('bus_capacity') is None or f.get('boiler_capacity') is None:missing.append('관내 가용 대수가 없으면 예산상 물량 상한을 가용물량으로 둡니다')
        if f.get('daily_km') is None:missing.append('버스 주행량은2025 시도 경유 승합차 평균을 전용합니다')
        if f.get('speed_kmh') is None:missing.append('차량 속도20·30·40km/h를 가정해 비교합니다')
        if f.get('annual_gas_m3') is None:missing.append('보일러 연료량은연1000m³/대 검토 가정입니다')
        choices=[CONFIRM,'현장 물량을 입력할게요']
        if not f.get('execution_focus') and not f.get('portfolio_menu'):
            choices.insert(0,'다른 정책도 포함해서 다시 최적화해줘')
        raise NeedInput('어떤 범위로 비교할까요? 전체 정책을 검토하면 같은 비용 범위에서 감축 계수를 확인한 사업을 함께 비교합니다. 경유버스와 LNG 보일러만 검토할 때의 조건은 다음과 같습니다. '+'. '.join(missing)+
            '. 기존 보일러 효율80%·대안92.3%, 설치 준비30일과 선정 장치의 제1종 시험기준 적용도 기본 검토 조건입니다. 변경할 값은 대화로 알려주세요. 이 조건으로 예비 비교할까요?',
            choices,reason='실제 자료·연구 대용·현장 미확보 가정을 먼저 표시합니다. 공공지원금 합계이며 실제 집행·전체 사업비는 아닙니다.')
    raw=f['budget_million']*1_000_000
    if not math.isclose(raw,round(raw),abs_tol=1e-4,rel_tol=0):raise NeedInput('예산을 정수 원 단위로 알려주세요.')
    minima={s:float(f[key+'_minimum_tonnes']) for s,key in SPECIES_KEYS.items() if f.get(key+'_minimum_tonnes') is not None}
    if f.get('minimum_tonnes') is not None:
        if goal=='tradeoffs':raise NeedInput('최소 감축 목표는 어느 물질인가요? 예: NOx 최소0.1톤 또는 PM2.5 최소0.01톤.')
        minima[goal]=float(f['minimum_tonnes'])
    minima=legacy_effective_minima(f,int(years),minima)
    mode=f.get('objective','max_reduction')
    if mode=='min_unit_cost':raise NeedInput('현재 자동 조합은 예산 내 최대 감축 또는 정해진 목표의 최소 공공지원금을 계산합니다. 어느 기준으로 볼까요?',
        ['NOx 감축량 최대','직접 PM2.5 감축량 최대','최소비용 목표를 입력할게요'])
    if mode=='min_cost' and not minima:raise NeedInput('최소 공공지원금으로 달성할 물질별 목표를 알려주세요. 예: NOx 최소0.1톤, PM2.5 최소0톤.')
    names={r['code']:r['name'] for r in resources['regions']}
    request=dict(question=question,region=f['region'],region_name=names[f['region']],start=f.get('start') or today,
        years=int(years),budget_krw=int(round(raw)),goal=goal,mode=mode,minimum_tonnes=minima,
        allow_mix=f.get('mix_mode')!='single',bus_capacity=None if f.get('bus_capacity') is None else int(f['bus_capacity']),
        boiler_capacity=None if f.get('boiler_capacity') is None else int(f['boiler_capacity']),
        daily_km=f.get('daily_km'),speed_kmh=f.get('speed_kmh'),vehicle_month=f.get('vehicle_month'),
        annual_gas_m3=f.get('annual_gas_m3'),reference_efficiency=f.get('reference_efficiency'),
        lead_days=int(f.get('lead_days',30)),confirmed=True,budget_scope='public_support_reserve')
    doc=assess(material,request);resolved=doc['unit_response']['resolved']
    inputs=[_input('지역',request['region_name']),_input('예산',request['budget_krw'],'원','사용자 제약 · 공공지원금 합계'),
        _input('평가기간',request['years'],'년'),_input('시작일',request['start'],'','질문 입력' if f.get('start') else '계산일을 출발점으로 둔 달력 기본값'),
        _input('목표',goal,'','사용자 우선순위'),_input('동시 실행',request['allow_mix'],'','사용자 조건 또는 조합 허용 기본'),
        _input('설치 준비기간',request['lead_days'],'일','사용자 입력(검증 전)' if 'lead_days' in f else '명시한 검토 가정'),
        _input('버스 일평균 주행거리',resolved['daily_km'],'km/대/일',resolved['daily_basis']),
        _input('버스 속도 경우',','.join(str(v) for v in resolved['speeds_kmh']),'km/h','사용자 입력(검증 전)' if f.get('speed_kmh') is not None else '명시한 스트레스 가정 · 확률/신뢰구간 아님'),
        _input('버스 제작군',resolved['vehicle_month'],'','사용자 입력' if f.get('vehicle_month') else '2005-06 제작군 검토 가정'),
        _input('보일러 연간 기준 연료량',resolved['annual_reference_gas_m3'],'m³/대/년','사용자 입력(검증 전)' if f.get('annual_gas_m3') is not None else '명시한 검토 가정'),
        _input('기존 보일러 효율',resolved['reference_efficiency'],'비율','사용자 입력' if f.get('reference_efficiency') is not None else '명시한 검토 가정'),
        _input('대안 보일러 효율',resolved['policy_efficiency'],'비율','KEEI 연구 적용값 · 해당 가구 실측 아님'),
        _input('장치 시험기준',80,'%','공개 제1종 시험기준 시나리오 · 해당 제품/도로의 실제 효율 아님','device_efficiency_annex')]
    for action in doc['unit_response']['actions']:
        inputs.extend([_input(action['name']+' 상한',action['capacity'],'대',action['capacity_basis']),
            _input(action['name']+' 계획 지원예약액',action['public_cost_krw'],'원/대','공개표를 적용한 설계 지원단가 · 실제 지급액 아님')])
    inputs.extend(_input(s+' 연평균 최소 순감축 목표',v*1000,'kg/년','사용자 동시 제약') for s,v in averages.items())
    inputs.extend(_input(s+' 최소 순감축 목표',v,'t','연평균 목표의 평가기간 환산' if s in averages else '사용자 동시 제약')
                  for s,v in minima.items())
    if f.get('cost_detail')=='total_project_breakdown':
        inputs.append(_input('총사업비 별도 표시 요청','설치·민간부담·전체 운영비 추가 자료 필요','','미확보 · 공공지원 한도와 구분','지원금 한도를 총사업비 한도로 바꾸지 않음'))
    stages=[dict(stage='emissions',status='partial',reason='실행량×공개 물리계수·시험조건; 미평가 물질과 입경 한계 보존')]
    stages.extend(dict(stage=s,status='missing',reason=reason) for s,reason in [
        ('concentration','지역·계절·공동 화학반응에 맞는 검증된 농도모형 연결 필요'),('exposure','같은 농도 경계의 수용 인구·노출자료 필요'),
        ('health','같은 노출·기간·연령의 역학계수·기저 발생률 필요'),('welfare','지출 주체·사회적 자원비용·건강 가치평가의 추가 연결 필요')])
    selected=[p for p in doc['candidates'] if p['id'] in doc['best_ids']]
    metrics=[_metric('공공지원 예산',request['budget_krw'],'원','국비·시도비·구비 미분리, 표시 범위의 예약액')]
    if selected:
        best=selected[0];metrics.extend([_metric('우선안 지원예약액',best['public_cost_krw'],'원'),
            _metric('우선안 '+doc['primary_pollutant']+' 최소 경우',best['minimum_reductions'][doc['primary_pollutant']],'t','명시한 속도 경우 중 최소 · 통계적 하한 아님')])
        metrics.extend(_metric(s+' 조건부 연평균 순감축',value*1000/years,'kg/년','같은 제한 시나리오의 평가기간 누적값 ÷ 평가 연수')
                       for s in averages if (value:=best['minimum_reductions'].get(s)) is not None)
    return _envelope('portfolio','예산별 실행 정책·조합 검토',summary(doc)+annual_goal_note(averages,int(years),minima),metrics,effect_rows(doc),inputs,doc,doc['conditions'],
        adapter_request=dict(fields=deepcopy(fields),question=question,today=today),
        tables={'실행 정책 비교':plan_rows(doc)},stages=stages)


def portfolio(fields,resources,question,today):
    if legacy_average_rates(fields):
        from .conversation_models import NeedInput
        from .feasibility_intake import INTENT

        if (fields.get('quantity_mode')=='support_count_v1' or fields.get('feasibility_mode')==INTENT
                or fields.get('inventory_proxy_basis') or fields.get('calendar_mode') or fields.get('funding_mode')
                or fields.get('execution_mode')=='fixed'):
            raise NeedInput('현재 선택한 실행 경로에서는 연평균 목표를 제약으로 적용하는 계산을 확인할 수 없습니다. '
                            '공공지원금 조합 최적화로 검토할지, 이 경로에 적용할 평가기간 누적 목표를 알려주세요.',
                            reason='확인한 연평균 목표는 입력표에 보관합니다.')
    if fields.get('quantity_mode')=='support_count_v1':
        from .support_capacity import evaluate
        return evaluate(fields,resources,question,today)
    _check_requested_scope(fields)
    from .feasibility_intake import INTENT,SITE_DESIGN
    if fields.get('feasibility_mode')==INTENT and fields.get('feasibility_evidence')=='site_required' and fields.get('feasibility_scope')!='scenario_confirmed':
        from .conversation_models import NeedInput
        raise NeedInput('실제 집행 가능성은 관내 지원 적격 물량과 현재 재원·시공 여건 확인이 필요합니다. 별도로 가정에 따른 조건부 설계 가능안을 검토할 수 있습니다.',[SITE_DESIGN],reason='계산상 가능과 현장 집행 가능을 구분합니다.')
    if fields.get('view_purpose') or fields.get('execution_mode'):
        _check_policy_scope(fields,question);_check_cost_inputs(fields)
    from .inventory_proxy_intake import offer,CONFIRMED
    proxy=offer(fields,resources)
    if proxy:
        from .conversation_models import NeedInput
        raise NeedInput(**proxy)
    if fields.get('inventory_proxy_basis')==CONFIRMED:
        from .calendar_policy import evaluate
        return evaluate(fields,resources,question,today)
    if fields.get('feasibility_mode')==INTENT:
        from .calendar_policy import evaluate
        return evaluate(fields,resources,question,today)
    if fields.get('calendar_mode')=='execution_v1' or fields.get('funding_mode')=='earmarked_calendar_v1':
        from .calendar_policy import evaluate
        return evaluate(fields,resources,question,today)
    if fields.get('execution_mode')=='fixed':
        from .fixed_policy import evaluate
        return evaluate(fields,resources,question,today)
    if fields.get('support_mode')=='requirements_v1':
        from .support_requirements import evaluate
        return evaluate(fields,resources,question,today)
    return _portfolio_v1(fields,resources,question,today)
