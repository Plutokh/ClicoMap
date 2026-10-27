"""Equal useful heat under discrete declared test conditions, not a seasonal forecast."""
from copy import deepcopy
import math

VERSION='heating-certificates-v2'
KEYS={'question','heatpump_id','boiler_id','condition_id','useful_heat_kwh','heat_value_id',
    'boiler_aux_kwh','heatpump_aux_kwh','gas_price_krw_nm3','electric_price_krw_kwh','grid_id',
    'gas_nox_factor_kg_knm3','scope_note','cost_note','emissions_note','confirmed','grid_proxy_confirmed'}


def _number(value,label,*,positive=False,signed=False):
    if type(value) not in (int,float) or not math.isfinite(value) or (value<=0 if positive else value<0 and not signed):
        raise ValueError(label+'의 유한한 값·단위를 확인하세요.')
    return value


def _find(rows,identity,label):
    found=[r for r in rows if r['id']==identity]
    if len(found)!=1:
        raise ValueError(label+'을 확보한 자료에서 선택하세요.')
    return deepcopy(found[0])


def assess(data,request):
    if not isinstance(request,dict) or set(request)!=KEYS:
        raise ValueError('난방 전환 입력 항목을 확인하세요.')
    r=deepcopy(request)
    if r['confirmed'] is not True:
        raise ValueError('동일 열서비스·인증값 전용·조건별 시나리오 가정을 확인하세요.')
    for key in ('question','scope_note','cost_note','emissions_note'):
        if not isinstance(r[key],str) or len(r[key])>4000:
            raise ValueError('설명은4,000자 이내로 입력하세요.')
    if not r['scope_note'].strip():
        raise ValueError('평가기간·유효열량·공급수온·부하와 현장 전용 가정을 입력하세요.')
    hp=_find(data['records']['heatpumps'],r['heatpump_id'],'히트펌프 기종')
    boiler=_find(data['records']['boilers'],r['boiler_id'],'기준 온수보일러')
    if not boiler['comparison_eligible'] or not boiler['warm_water']:
        raise ValueError('명시된 양의 HHV효율이 있는 온수보일러만 비교합니다. 입열률·증기를 효율로 쓰지 않습니다.')
    condition=_find(data['records']['conditions'],r['condition_id'],'난방 시험조건')
    heat_value=_find(data['heat_values'],r['heat_value_id'],'연료 발열량 판본')
    q=_number(r['useful_heat_kwh'],'동일 유효열량 kWh',positive=True)
    eta=_number(boiler['hhv_efficiency'],'총발열량 기준 효율',positive=True)
    if eta>1:
        raise ValueError('총발열량 기준 효율은100%를 넘을 수 없습니다.')
    hhv=_number(heat_value['gross'],'총발열량 MJ/Nm³',positive=True)
    cop=_number(hp['heating_cop'][condition['id']],'해당 난방조건 COP',positive=True)
    performance=deepcopy(hp.get('condition_performance',{}).get(condition['id']))
    gas=_number(q*3.6/hhv/eta,'시나리오 LNG Nm³')
    main_power=_number(q/cop,'히트펌프 본체 전력 kWh')
    for key in ('boiler_aux_kwh','heatpump_aux_kwh','gas_price_krw_nm3','electric_price_krw_kwh','gas_nox_factor_kg_knm3'):
        if r[key] is not None:
            _number(r[key],key)
    if any(r[k] is not None for k in ('gas_price_krw_nm3','electric_price_krw_kwh')) and not r['cost_note'].strip():
        raise ValueError('요금의 시점·가격·세금·적용범위를 입력하세요.')
    if r['gas_nox_factor_kg_knm3'] is not None and not r['emissions_note'].strip():
        raise ValueError('기준 보일러의 연료·제어장치·NOx계수 근거 또는 대용 가정을 입력하세요.')
    total_power=None if r['heatpump_aux_kwh'] is None else _number(main_power+r['heatpump_aux_kwh'],'히트펌프 전체 전력')
    extra=None if total_power is None or r['boiler_aux_kwh'] is None else _number(total_power-r['boiler_aux_kwh'],'추가 전력',signed=True)
    gas_cost=None if r['gas_price_krw_nm3'] is None else _number(gas*r['gas_price_krw_nm3'],'기준 연료비')
    ep=r['electric_price_krw_kwh']
    bcost=None if gas_cost is None or ep is None or r['boiler_aux_kwh'] is None else _number(gas_cost+r['boiler_aux_kwh']*ep,'기준 에너지비')
    hcost=None if ep is None or total_power is None else _number(total_power*ep,'대안 에너지비')
    saving=None if bcost is None or hcost is None else _number(bcost-hcost,'에너지비 차이',signed=True)
    grid=None
    if r['grid_id'] is not None:
        if r['grid_proxy_confirmed'] is not True:
            raise ValueError('선택 발전소 연간 실적을 추가 전력의 대용값으로 쓰는 가정을 확인하세요.')
        grid=_find(data['grid'],r['grid_id'],'발전소 연간 실적 대용값')
    power_nox=None if extra is None or grid is None else _number(extra/1000*grid['nox_kg_mwh'],'추가 전력 NOx',signed=True)
    gas_nox=None if r['gas_nox_factor_kg_knm3'] is None else _number(gas/1000*r['gas_nox_factor_kg_knm3'],'기준 보일러 NOx 가정')
    net_nox=None if gas_nox is None or power_nox is None else _number(gas_nox-power_nox,'순 NOx 시나리오',signed=True)
    result=dict(useful_heat_kwh=q,gas_nm3=gas,heatpump_main_kwh=main_power,heatpump_total_kwh=total_power,
        reported_test_capacity_w=None if performance is None else performance['reported_capacity_w'],
        reported_test_effective_power_w=None if performance is None else performance['reported_effective_power_w'],
        boiler_aux_kwh=r['boiler_aux_kwh'],additional_power_kwh=extra,
        assumed_gas_cost_krw=gas_cost,assumed_boiler_energy_cost_krw=bcost,assumed_heatpump_energy_cost_krw=hcost,
        assumed_energy_cost_saving_krw=saving,assumed_boiler_nox_kg=gas_nox,
        assumed_additional_power_nox_kg=power_nox,assumed_net_nox_reduction_kg=net_nox,
        pm25_reduction_kg=None,health_benefit_krw=None,actual_installation_paid_krw=None,
        actual_incremental_om_krw=None,full_net_benefit_krw=None,capacity_feasible=None,seasonal_cop=None,
        status='제품 보고 시험값과 명시한 사용자 조건의 시나리오; 현장 실현값·계절 예측 아님')
    return dict(schema_version=1,model_version=VERSION,title='조건별 공기-물 히트펌프 난방 전환',request=r,result=result,
        heatpump_snapshot=hp,boiler_snapshot=boiler,condition_snapshot=condition,heat_value_snapshot=heat_value,
        condition_performance_snapshot=performance,
        grid_snapshot=grid,source_snapshot=deepcopy(data['manifest']),data_versions=deepcopy(data['versions']),
        coverage=deepcopy(data['records']['coverage']),limitations=deepcopy(data['records']['limitations']),
        method='유효열량 보존: LNG=Q×3.6/(HHV×HHV효율), 본체전력=Q/COP. 조건 간 보간·계절COP 추정 없음.',
        validated_seasonal_or_weather_model=False,causal_policy_effect_verified=False)
