"""Municipal execution questions over real dates; keep assumptions reviewable."""
from copy import deepcopy
from datetime import date
import math
import pandas as pd

from .portfolio_parse import CONFIRM


def evaluate(fields,resources,question,today):
    from .conversation_models import NeedInput,_envelope,_input,_metric
    from .conversation_parse import SPECIES_KEYS,RATE_FIELDS
    from .portfolio import _check_policy_scope,_check_cost_inputs
    from .inventory_proxy_intake import CONFIRMED
    from .feasibility_intake import INTENT
    proxy=fields.get('inventory_proxy_basis')==CONFIRMED
    feasibility=fields.get('feasibility_mode')==INTENT
    fiscal=fields.get('funding_mode')=='earmarked_calendar_v1' or proxy or feasibility
    if feasibility:from clicomap.planning.feasibility_calendar_policy import assess,unit_response
    elif proxy:from clicomap.planning.inventory_calendar_policy import assess,unit_response
    elif fiscal:from clicomap.planning.funded_calendar_policy import assess,unit_response
    else:from clicomap.planning.calendar_policy import assess,unit_response
    from .funding_intake import policy_caps,clarification as fiscal_clarification
    pending=fiscal_clarification(fields)
    if pending:raise NeedInput(pending['prompt'],reason=pending['reason'])
    from clicomap.reporting.calendar_policy import summary,plans,effects,boiler_winter_comparison
    f=deepcopy(fields);_check_policy_scope(f,question);_check_cost_inputs(f)
    if fiscal and '화물차' in question and f.get('portfolio_menu')!='supported':raise NeedInput('화물차 계수·지원 자격은 버스와 다릅니다. 화물차 실행 경로 연결을 확인하며 버스 계수로 대체하지 않습니다.')
    if not resources.get('portfolio') or not resources.get('seasonal'):raise NeedInput('실행 정책 또는 월별 가스 이용의 공개 근거를 읽지 못했습니다.')
    if not f.get('region'):raise NeedInput('어느 시도·시군구의 실행 계획을 검토할까요?',['서울 강남구','울산 남구'])
    if f.get('calendar_recheck'):raise NeedInput(f['calendar_recheck'],reason='모호한 평가창을 이전 기간이나 연수로 자동 대체하지 않습니다.')
    if f.get('installed_context'):
        raise NeedInput('이미 설치한 설비는 신규 지원금을 다시 지출하거나 새 장치의 보증기간을 시작하는 것으로 보지 않습니다. 설치일·남은 운행거리와 이번 비용의 범위(기지출·추가 운영비)를 알려주세요. 현재 신규 설치 계산으로 자동 대체하지 않습니다.',reason='기설치 사업의 남은 수명과 증분 비용을 신규 사업과 구분합니다.')
    start_month=f.get('start_month')
    start=f.get('start') or (start_month+'-01' if start_month else None)
    seasonal_comparison=f.get('calendar_comparison')=='winter_in_first_year'
    if seasonal_comparison and not start:
        raise NeedInput('보일러 교체를 시작하는 연월을 알려주세요. 정확한 교체 시작일을 알고 있으면 날짜로 입력할 수 있습니다.',reason='시작 월과 일자 단위 입력을 구분합니다.')
    if f.get('calendar_season') and not start:
        raise NeedInput('평가 시작월과 종료월을 알려주세요. 예를 들어 2027년 4월부터 6월까지로 지정할 수 있습니다.',reason='계절을 지정한 경우 실제 평가창과 설치일을 확인합니다.')
    start=start or today
    end=f.get('calendar_end')
    if end is None:
        months=f.get('period_months')
        if months is None and f.get('years') is not None:months=12*int(f['years'])
        if months is None:raise NeedInput('평가할 연수(1~3년),1~36개월 또는 실제 시작·종료일을 알려주세요.')
        end=(pd.Timestamp(start)+pd.DateOffset(months=int(months))-pd.Timedelta(days=1)).date().isoformat()
    if not date.fromisoformat(start)<=date.fromisoformat(end)<(pd.Timestamp(start)+pd.DateOffset(years=3)).date():
        raise NeedInput('평가 종료일은 시작일 이후이고, 현재 장치 근거의 최대3년 이내여야 합니다. 원래 평가창을 다시 알려주세요.')
    if f.get('budget_scope') in ('local_only','total_project_cost'):
        raise NeedInput('현재 단가는 국비·지방비 합계 지원액과 표시된 유지관리 예약액입니다. 자체재원 또는 전체 사업비 한도를 같은 값으로 판정할 수 없습니다. 실제 부담주체별 비용을 보완하거나 공공지원 합계 범위로 검토해 주세요.',['합산 공공지원금 예산으로 검토'])
    if RATE_FIELDS&f.keys() or {'reduction_pct','industrial_reduction_pct'}&f.keys():raise NeedInput('이 계산은 실제 평가창의 활동량과 실행 대수로 감축량을 계산합니다. 감축률 입력의 적용 방식을 먼저 확인해 주세요.')
    fixed=f.get('execution_mode')=='fixed'
    boiler_active=not (fiscal and f.get('execution_focus')=='vehicle') and (not fixed or f.get('boiler_quantity') not in (None,0))
    if boiler_active and f.get('boiler_applicants') is not None and f.get('uptake_basis') not in ('planned_scenario','confirmed_execution'):
        count=int(f['boiler_applicants'])
        if fixed:
            planned=f.get('boiler_quantity')
            choices=['지원 적격 보일러 정확히'+str(count)+'대의 효과로 검토']
            if planned is not None:choices.append('보일러 정확히'+str(int(planned))+'대 설치 계획을 가정해 계산')
            raise NeedInput('보일러의 계획 물량'+(' '+str(int(planned))+'대' if planned is not None else '')+'와 신청 가구 '+str(count)+'가구를 구분하겠습니다. 신청한 가구가 지원 적격·실제 설치 대상인지 확인해 주세요. 실제 지원 대수 또는 계획 물량의 시나리오를 알려주세요.',choices,field='boiler_quantity',reason='계획·신청·적격·실제 설치량을 같은 수치로 자동 간주하지 않습니다.')
        raise NeedInput('신청 가구 '+str(count)+'가구를 지원 적격·실제 시공 가능한 보일러 상한으로 보아도 되는지 확인해 주세요. 기존 계획 상한과 신청 수를 자동으로 같은 값으로 두지 않습니다.',['지원 적격 보일러 최대'+str(count)+'대까지만 비교'],field='boiler_capacity',reason='실제 참여 상한을 사용자에게 확인하며 현장 검증값으로 간주하지 않습니다.')
    quantities={key:f.get(key) for key in ('bus_quantity','boiler_quantity')}
    if fixed:
        if all(q is None for q in quantities.values()):raise NeedInput('계산할 버스 장치·LNG 보일러의 대수를 알려주세요. 대당 효과만 먼저 볼 수도 있습니다.',['LNG 보일러1대당 효과부터 보기'])
        quantities={k:0 if q is None else int(q) for k,q in quantities.items()}
    else:quantities=dict(bus_quantity=None,boiler_quantity=None)
    if seasonal_comparison and (not fixed or quantities['bus_quantity'] or not quantities['boiler_quantity'] or fiscal):
        raise NeedInput('겨울·연간 비교에 적용할 보일러 교체 대수를 알려주세요.',reason='동일한 보일러 실행안의 월별 효과를 집계합니다.')
    if seasonal_comparison and end!=(pd.Timestamp(start)+pd.DateOffset(months=12)-pd.Timedelta(days=1)).date().isoformat():
        raise NeedInput('겨울과 첫 12개월을 함께 보려면 시작 시점부터 12개월로 맞춰 주세요.',reason='두 결과는 같은 실행안의 연간 원장을 사용합니다.')
    mode='feasibility' if feasibility else 'fixed_effect' if fixed else 'min_cost' if f.get('objective')=='min_cost' else 'max_reduction'
    minima={s:float(f[k+'_minimum_tonnes']) for s,k in SPECIES_KEYS.items() if f.get(k+'_minimum_tonnes') is not None}
    goal=None if feasibility else f.get('portfolio_goal') or f.get('primary_pollutant') or ('all' if fixed else next(iter(minima)) if len(minima)==1 else None)
    if not feasibility and goal not in {*SPECIES_KEYS,'all' if fixed else ''}:raise NeedInput('무엇을 우선해서 줄일까요? 서로 다른 물질의 톤수를 더하지 않습니다.',['NOx 우선','직접 PM2.5 우선'])
    if f.get('minimum_tonnes') is not None:
        if goal in ('all',None):raise NeedInput('최소 목표량이 어느 물질인지 알려주세요. 예: NOx 최소100kg.')
        minima[goal]=float(f['minimum_tonnes'])
    if feasibility and not minima:raise NeedInput('확인할 물질별 감축 조건을 알려주세요. 예: NOx 100kg 이상 감축.')
    if mode=='min_cost' and not minima:raise NeedInput('역산할 물질과 최소 감축량을 함께 알려주세요. 예: NOx 최소100kg.')
    raw=None if f.get('budget_million') is None else f['budget_million']*1_000_000
    if raw is not None and not math.isclose(raw,round(raw),rel_tol=0,abs_tol=1e-4):raise NeedInput('예산 상한은 정수 원 단위로 알려주세요.')
    if mode=='max_reduction' and raw is None and not (fiscal and policy_caps(f)):raise NeedInput('공공지원 합계 예산의 한도를 알려주세요. 목표의 최소 지원규모나 지정량 효과 계산에는 예산 상한이 필요하지 않습니다.',field='budget_million')
    if f.get('capacity_mode')=='site' and any(f.get(k) is None for k in ('bus_capacity','boiler_capacity')):raise NeedInput('현장 지원·시공 상한을 버스와 보일러별로 알려주세요. 대상이 없으면0대라고 적어주세요.')
    names={row['code']:row['name'] for row in resources['regions']}
    r=dict(question=question,region=f['region'],region_name=names[f['region']],start=start,end=end,
        budget_krw=None if raw is None else int(round(raw)),goal=goal,mode=mode,minimum_tonnes=minima,allow_mix=f.get('mix_mode')!='single',
        bus_capacity=None if f.get('bus_capacity') is None else int(f['bus_capacity']),boiler_capacity=None if f.get('boiler_capacity') is None else int(f['boiler_capacity']),
        daily_km=f.get('daily_km'),speed_kmh=f.get('speed_kmh'),vehicle_month=f.get('vehicle_month'),annual_gas_m3=f.get('annual_gas_m3'),
        reference_efficiency=f.get('reference_efficiency'),lead_days=None if f.get('lead_months') is not None else int(f.get('lead_days',30)),
        lead_months=None if f.get('lead_months') is None else int(f['lead_months']),confirmed=True,budget_scope='public_support_reserve',gas_price_krw_m3=f.get('gas_price_krw_m3'),**quantities)
    material=deepcopy(resources['portfolio'])|dict(profile=deepcopy(resources['seasonal']['profile']),seasonal_versions=deepcopy(resources['seasonal']['versions']))
    gas_rate=material.pop('public_gas_rate',None)
    if boiler_active and r['boiler_capacity']!=0 and r['gas_price_krw_m3'] is None:
        if resources.get('household_gas_tariffs'):
            from clicomap.data_access.household_gas_tariffs import reference
            gas_rate=reference(resources['household_gas_tariffs'],r['region'],start,today,end=end)
        if gas_rate is not None:
            material['public_gas_rate']=gas_rate
    else:
        gas_rate=None
    if fiscal:r.update(policy_fund_caps_krw=policy_caps(f),policy_focus=f.get('execution_focus'))
    if proxy:
        if not resources.get('inventory_fuel_proxy'):raise NeedInput('검수한 CAPSS 가정용 LNG 기본계수 자료를 읽지 못했습니다. 대용 효과를 임의로 채우지 않습니다.')
        packet=resources['inventory_fuel_proxy']
        material.update(inventory_fuel_facts=deepcopy(packet['facts']),inventory_fuel_versions=deepcopy(packet['versions']))
        from clicomap.planning.inventory_fuel_proxy import PERMISSIONS
        r['inventory_fuel_permissions']={key:True for key in sorted(PERMISSIONS)}
    if f.get('portfolio_basis')!='references_confirmed':
        preview,_=unit_response(material,r);resolved=preview['resolved']
        if not fixed:
            active=[a for a in preview['actions'] if a['capacity']!=0]
            missing=lambda a:{s for s in {goal,*minima} if s is not None and any(v.get(s) is None for v in a['effects_kg'].values())}
            if active and all(missing(a) for a in active) and (not minima or any(minima.values())):
                raise NeedInput('현재 연결 후보에는 요청한 우선·동시 목표의 효과 계수가 부족합니다. '+('; '.join(a['name']+': '+', '.join(sorted(missing(a))) for a in active))+'. 원래 지역·기간·목표는 유지하며 미평가 물질을0으로 두지 않습니다.',reason='효과 근거가 없는 요청에 대용값 사용 동의를 먼저 반복하지 않습니다.')
        assumptions=[]
        if (not fiscal or r['policy_focus']!='boiler') and (not fixed or r['bus_quantity']):assumptions.append('차량 제작군'+resolved['vehicle_month']+'·주행량'+str(resolved['daily_km'])+'km/일('+resolved['daily_basis']+')·속도'+str(resolved['speeds_kmh'])+'km/h 경우이며 현재 적격 재고·잔여 운행기간은 미검증입니다')
        if (not fiscal or r['policy_focus']!='vehicle') and (not fixed or r['boiler_quantity']):assumptions.append('보일러는 연'+str(resolved['annual_reference_gas_m3'])+'m³·효율'+format(resolved['reference_efficiency']*100,'g')+'%→'+format(resolved['policy_efficiency']*100,'g')+'%의 입력·명시 가정을 사용하며2025전국 가정용 월별 비중과 일별 균등 사용을 대조합니다. 관내 실측·순수 난방 수요·신뢰구간이 아닙니다')
        if gas_rate:
            assumptions.append('가스 변동단가 미입력 시 '+gas_rate['basis'].rstrip('.'))
        if fiscal:
            assumptions.append('질문에서 지정한 정책 종류에 한정하며 넓은 비교도 현재 연결한 대형 경유버스 장치·LNG 보일러 두 후보만 다룹니다')
            assumptions.append('목적별 재원 한도는 공개 지원금과 표시된 유지관리 예약액에 각각 적용합니다. 실제 잔여 재원·분담표·전체 운영비 확인값은 아닙니다. 보일러는2025년 강남구 지원표를 신규 사업 설계에 전용하는 참고 시나리오이며 현재 신청 가능한 사업 확인과 구분합니다')
        lead=str(r['lead_months'])+'달력 개월' if r['lead_months'] is not None else str(r['lead_days'])+'일'
        timing=(f'입력한 시작 월은 {start_month}입니다. 월별 계산 기준일은 {start}로 둡니다. ' if start_month else '')
        if seasonal_comparison:timing+='첫 12개월 안의 첫 겨울(12~2월 해당 일수)과 전체 12개월을 비교합니다. '
        raise NeedInput(timing+'평가창 '+start+'–'+end+'에서 준비기간 '+lead+' 전 효과는0으로 두고 계산합니다. '+'. '.join(assumptions)+'. 지원예약액은 한 번 반영하며 실제 설치·운영 총비용과 구분합니다. 이 가정으로 예비 계산할까요?',[CONFIRM,'현장 물량을 입력할게요'],reason='계절·설치 시차·관내 적격 재고·실제 지출을 구분합니다.')
    doc=assess(material,r);chosen=next((p for p in doc['candidates'] if p['id']==doc['display_plan_id']),None);v=doc['unit_response']['resolved']
    if gas_rate:
        tariff_source=gas_rate['sources'][1]
        tariff_citation=tariff_source['title']+' · '+gas_rate['locator']+' · '+tariff_source['url']
        if monthly_heat:=gas_rate.get('monthly_heat'):
            price_input=_input('주택난방 공표 변동단가',gas_rate['krw_per_mj'],'원/MJ',gas_rate['basis'],tariff_citation)
        else:
            price_input=_input('주택난방 기본 변동단가 범위',gas_rate['krw_per_nm3_range'],'원/Nm³',gas_rate['basis'],tariff_citation)
    else:
        price_input=_input('가스 변동단가',r['gas_price_krw_m3'],'원/m³','사용자 입력의 일치 부피 단위 · 미입력 시 임의 요금 적용 없음')
    start_input=_input('사업 시작 월',start_month,'','사용자 입력 연월 · 월별 계산 기준일 '+start) if start_month else _input('평가 시작일',start,'','사용자 입력 또는 계산일의 달력 출발점')
    inputs=[_input('지역',r['region_name']),start_input,_input('평가 종료일',end,'','원문 날짜 또는 명시 개월·연수의 달력 계산'),
        _input('준비 완료 후 활동 시작일',v['active_start'],'','실제 달력 월수 또는 준비 일수를 더한 계산'),_input('준비기간',r['lead_months'] if r['lead_months'] is not None else r['lead_days'],'개월' if r['lead_months'] is not None else '일','사용자 입력 또는30일 기본 가정'),
        _input('공공지원 예산 한도',r['budget_krw'],'원','미입력 시 예산 충족 판정 없음'),_input('보일러 연간 기준 연료량',v['annual_reference_gas_m3'],'m³/대/년','사용자 입력 또는 연1000m³ 가정'),
        _input('기준·대안 보일러 효율',[v['reference_efficiency'],v['policy_efficiency']],'비율','사용자 기준 또는80%·연구 적용92.3%'),
        _input('월별 연료 이용 분포','전국2025잠정 가정용 도시가스','','공개 전국 에너지 비중 전용 · 현장 계량기·순수 난방 수요 아님','keei_2026_10_city_gas'),
        price_input,
        _input('차량 주행거리',v['daily_km'],'km/대/일',v['daily_basis']),_input('차량 속도 경우',v['speeds_kmh'],'km/h','사용자 입력 또는20/30/40 고정속도 가정'),_input('차량 제작군',v['vehicle_month'],'','사용자 입력 또는2005-06 가정 · 현재 지원적격 미검증')]
    if gas_rate and (monthly_heat:=gas_rate.get('monthly_heat')):
        heat_source=gas_rate['sources'][0]
        inputs.insert(inputs.index(price_input)+1,_input('공급사 월별 고위발열량',
            ' / '.join(f'{month} {value:g}' for month,value in monthly_heat.items()),'MJ/Nm³',
            gas_rate['heat_supplier']+' 도매 공급 실적 · 개별 가구 고지 열량과 별도',heat_source['url']))
    inputs.extend(_input(a['name']+' 실행 상한',a['capacity'],'대',a['capacity_basis']) for a in doc['unit_response']['actions'])
    if proxy:
        facts=material['inventory_fuel_facts']
        inputs.extend(_input(s+' 공통 연료 배출계수',value,'kg/1000m³ LNG','CAPSS주거용 기타/LNG 기본계수 · 실제 장치 전후 측정 아님',facts['source']['id']) for s,value in facts['factors_kg_per_1000m3'].items())
        inputs.append(_input('공동 물질의 별도 시나리오 동의','전후 같은 계수 · 같은 인벤토리 부피 기준 · 세 물질 추가 방지처리효율0','','사용자 별도 동의 · 현장 검증 아님'))
    if fiscal:
        inputs.extend(_input(('차량' if name=='vehicle' else '보일러')+' 전용 재원 한도',amount,'원','사용자 선언 · 공개 지원금·유지관리 예약액에 적용 · 현재 잔여 재원 확인 전') for name,amount in r['policy_fund_caps_krw'].items())
        inputs.append(_input('비교할 정책 종류',{'vehicle':'대형 경유버스 장치','boiler':'LNG 보일러','both':'두 연결 후보',None:'현재 연결 후보'}[r['policy_focus']],'','사용자가 요청한 기술 범위 · 제외를 적격 재고0으로 보지 않음'))
        for name in ('vehicle','boiler'):
            key='advisory_'+name+'_fund_krw'
            if key in f:inputs.append(_input(('차량' if name=='vehicle' else '보일러')+' 참고 배분액',f[key],'원','사용자 명시 전용 허용으로 한도 적용에서 제외 · 실제 전용 권한 검증 아님'))
    if fixed:inputs.extend(_input(label,r[key],'대','사용자가 지정한 실행량 · 최적화로 변경하지 않음') for key,label in [('bus_quantity','버스 지정 대수'),('boiler_quantity','보일러 지정 대수')])
    inputs.extend(_input(s+' 최소 순감축 목표',v,'t','사용자 동시 제약') for s,v in minima.items())
    if feasibility:inputs.append(_input('검토 목적','조건을 충족하는 대표 가능안','','우선 물질이나 미입력 예산을 임의로 정하지 않음 · 실제 현장 적격성과 재원은 확인 전'))
    metrics=[_metric('평가창',start+'~'+end,'','실제 날짜·월별 활동량')]
    if chosen:metrics.append(_metric('계획 공공지원예약액',chosen['public_cost_krw'],'원','일회 반영 · 기간에 비례해 나누지 않음 · 총사업비 아님'))
    answer=summary(doc)
    tables={'실행량·지원규모':plans(doc)}
    if seasonal_comparison:
        comparison=boiler_winter_comparison(doc)
        tables['겨울·첫 12개월 감축']=comparison
        nox=next((row for row in comparison if row['물질']=='NOx' and row['연료분포']=='전국 월별 비중'),None)
        if nox:
            metrics.extend([_metric('첫 겨울 NOx 순감축',nox['겨울_감축_kg'],'kg','전국 월별 연료 비중 시나리오'),
                            _metric('첫 12개월 NOx 순감축',nox['연간_감축_kg'],'kg','같은 실행안과 연료 비중 시나리오')])
            answer=f"보일러 {r['boiler_quantity']}대 교체의 NOx 감축은 첫 겨울 {nox['겨울_감축_kg']:,.2f}kg, 첫 12개월 {nox['연간_감축_kg']:,.2f}kg입니다. 겨울은 {nox['겨울_시작']}–{nox['겨울_종료']}의 해당 범위입니다. "+answer
    energy=(chosen or {}).get('energy_by_shape',{}).get('national_monthly',{})
    cost_range=energy.get('variable_cost_reduction_range_krw')
    if cost_range is not None:
        lo,hi=(f'{round(value):,}' for value in cost_range)
        metrics.append(_metric('공표단가 기준 연료 변동비 절감',lo+'~'+hi,'원',gas_rate['basis']))
        answer+=f' 월별 가스 사용 비중과 {gas_rate["effective_date"]} 공표단가를 적용한 연료 변동비 절감은 {lo}~{hi}원입니다.'
    elif monthly:=energy.get('monthly_costs'):
        cost=round(energy['variable_cost_reduction_krw'])
        metrics.append(_metric('공급열량 기준 연료 변동비 절감',cost,'원',gas_rate['basis']))
        answer+=f' 월별 공급열량과 {gas_rate["effective_date"]} 공표단가를 적용한 연료 변동비 절감 추정은 {cost:,}원입니다.'
        tables['월별 공급열량과 연료비']=[dict(월=row['month'],절감_가스_Nm3=row['reduction_nm3'],
            고위발열량_MJ_Nm3=row['gross_mj_nm3'],공표단가_원_MJ=row['rate_krw_mj'],
            추정_절감액_원=row['savings_krw']) for row in monthly]
    return _envelope('calendar','실제 일정의 정책 효과·지원규모',answer,metrics,effects(doc),inputs,doc,doc['conditions'],
        adapter_request=dict(fields=deepcopy(fields),question=question,today=today),tables=tables)
