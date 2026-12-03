"""Capacity-constrained heat dispatch under discrete test points and explicit duty assumptions."""
from copy import deepcopy
import math

VERSION = 'heating-dispatch-v1'
EVIDENCE = ('가정','대용값','사용자 제공 관측(미검증)')
KEYS = {'question','heatpump_id','units','boiler_id','heat_value_id','base_capacity_kw',
    'backup_kind','backup_capacity_kw','electric_backup_efficiency','segments','base_aux_kwh',
    'policy_aux_kwh','gas_price_krw_nm3','electric_price_krw_kwh','scope_note','aux_note','cost_note','confirmed'}
SEGMENT_KEYS = {'label','hours','load_kw','condition_id','evidence','note'}
BACKUPS = {'none':'없음','gas_boiler':'LNG 온수보일러','electric_resistance':'전기저항 열원'}


def allocate_load(load, heatpump, boiler):
    """Use the available heat pump output before assigning backup heat."""
    covered = min(load, heatpump)
    residual = max(0., load - covered)
    backup = min(residual, boiler)
    return covered, backup, max(0., residual - backup)


def _number(value, label, maximum=1e6, positive=False):
    if type(value) not in (int,float) or not math.isfinite(value) or value < 0 or value > maximum or (positive and value == 0):
        raise ValueError(label+'의 유한한 값·단위를 확인하세요.')
    return value


def _text(value, label, required=True):
    if not isinstance(value,str) or len(value)>4000 or (required and not value.strip()):
        raise ValueError(label+'의 설명을4,000자 이내로 입력하세요.')


def _find(rows, identity, label):
    found = [row for row in rows if row['id']==identity]
    if len(found)!=1:
        raise ValueError(label+'을 확보한 자료에서 선택하세요.')
    return deepcopy(found[0])


def _sum_complete(rows, key):
    return None if any(row[key] is None for row in rows) else sum(row[key] for row in rows)


def assess(data, request):
    if not isinstance(request,dict) or set(request)!=KEYS:
        raise ValueError('난방 용량 검토 입력 항목을 확인하세요.')
    r = deepcopy(request)
    if r['confirmed'] is not True:
        raise ValueError('구간별 일정 부하·시험점 전용·동등 듀티·용량 가정을 확인하세요.')
    for key in ('question','scope_note','aux_note','cost_note'):
        _text(r[key],key,required=key in ('question','scope_note'))
    hp = _find(data['records']['heatpumps'],r['heatpump_id'],'히트펌프')
    boiler = _find(data['records']['boilers'],r['boiler_id'],'온수보일러')
    if not boiler['comparison_eligible'] or not boiler['warm_water']:
        raise ValueError('양의 HHV효율이 명시된 온수보일러만 비교합니다.')
    eta = _number(boiler['hhv_efficiency'],'보일러 HHV효율',1,True)
    heat_value = _find(data['heat_values'],r['heat_value_id'],'발열량 판본')
    hhv = _number(heat_value['gross'],'HHV MJ/Nm³',1000,True)
    units = r['units']
    if type(units) is not int or not 1 <= units <= 10000:
        raise ValueError('동일 기종 대수는1~10,000대의 정수로 입력하세요.')
    base_capacity = _number(r['base_capacity_kw'],'기준 현장 유효출력 용량 kW',positive=True)
    if not isinstance(r['backup_kind'],str) or r['backup_kind'] not in BACKUPS:
        raise ValueError('보조열원 종류를 선택하세요.')
    if r['backup_kind']=='none':
        if r['backup_capacity_kw'] is not None or r['electric_backup_efficiency'] is not None:
            raise ValueError('보조열원 없음은 용량·효율을 비워 두세요.')
        backup_capacity = 0.
    else:
        backup_capacity = _number(r['backup_capacity_kw'],'보조열원 유효출력 용량 kW',positive=True)
        if r['backup_kind']=='electric_resistance':
            _number(r['electric_backup_efficiency'],'전기저항 유효열/전력 효율',1,True)
        elif r['electric_backup_efficiency'] is not None:
            raise ValueError('LNG 보조열원에 전기저항 효율을 적용하지 않습니다.')
    for key in ('base_aux_kwh','policy_aux_kwh','gas_price_krw_nm3','electric_price_krw_kwh'):
        if r[key] is not None:
            _number(r[key],key,1e12 if key.endswith('kwh') and 'price' not in key else 1e6)
    if any(r[k] is not None for k in ('base_aux_kwh','policy_aux_kwh')):
        _text(r['aux_note'],'양쪽 부대·대기전력의 범위·근거 (0도 가정)')
    if any(r[k] is not None for k in ('gas_price_krw_nm3','electric_price_krw_kwh')):
        _text(r['cost_note'],'단가 시점·세금·적용 범위')
    if not isinstance(r['segments'],list) or not 1 <= len(r['segments']) <= 1000:
        raise ValueError('1~1,000개 부하 구간을 입력하세요.')
    conditions = {c['id']:deepcopy(c) for c in data['records']['conditions']}
    for i, segment in enumerate(r['segments'],1):
        if not isinstance(segment,dict) or set(segment)!=SEGMENT_KEYS:
            raise ValueError(f'{i}구간 입력 항목을 확인하세요.')
        for key in ('label','note'):
            _text(segment[key],f'{i}구간 '+key)
        _number(segment['hours'],f'{i}구간 시간 h',8760,True)
        _number(segment['load_kw'],f'{i}구간 일정 유효열부하 kW')
        if not isinstance(segment['condition_id'],str) or segment['condition_id'] not in conditions or segment['evidence'] not in EVIDENCE:
            raise ValueError(f'{i}구간의 시험조건·근거 구분을 선택하세요. 온도 보간은 지원하지 않습니다.')
    hours = sum(s['hours'] for s in r['segments'])
    if hours>8760:
        raise ValueError('총 시간은8,760시간 이내입니다. 연간 실적으로 자동 해석하지 않습니다.')
    rows = []
    for i, s in enumerate(r['segments'],1):
        h = s['hours']; load = s['load_kw']; demand = load*h
        performance = deepcopy(hp['condition_performance'].get(s['condition_id']))
        base_served = min(load,base_capacity)*h
        row = dict(index=i,label=s['label'],hours=h,load_kw=load,demand_kwh=demand,
            condition_snapshot=deepcopy(conditions[s['condition_id']]),performance_snapshot=performance,
            evidence=s['evidence'],note=s['note'],issues=[],
            base_served_kwh=base_served,base_unserved_kwh=max(0.,load-base_capacity)*h,
            base_gas_nm3=base_served*3.6/hhv/eta)
        if performance is None or performance['capacity_role_ambiguous']:
            row['issues'].append('능력 보고값의 역할 미확정 또는 조건별 능력·전력쌍 미확보. 정격으로 대체하지 않습니다.')
            for key in ('hp_max_heat_kwh','hp_heat_kwh','runtime_h_per_unit','hp_main_kwh',
                        'backup_heat_kwh','backup_gas_nm3','backup_electric_kwh','policy_served_kwh',
                        'policy_unserved_kwh','heat_balance_residual_kwh'):
                row[key] = None
        else:
            capacity = _number(performance['reported_capacity_w'],'조건별 능력 W',1e10,True)/1000
            power = _number(performance['reported_effective_power_w'],'조건별 유효소비전력 W',1e10,True)/1000
            hp_kw, backup_kw, unserved_kw = allocate_load(load,capacity*units,backup_capacity)
            runtime = hp_kw/(capacity*units)*h
            hp_heat = hp_kw*h; backup_heat = backup_kw*h
            unserved = unserved_kw*h
            row.update(hp_max_heat_kwh=capacity*units*h,hp_heat_kwh=hp_heat,
                runtime_h_per_unit=runtime,hp_main_kwh=power*units*runtime,
                backup_heat_kwh=backup_heat,
                backup_gas_nm3=backup_heat*3.6/hhv/eta if r['backup_kind']=='gas_boiler' else 0.,
                backup_electric_kwh=backup_heat/r['electric_backup_efficiency'] if r['backup_kind']=='electric_resistance' else 0.,
                policy_served_kwh=hp_heat+backup_heat,policy_unserved_kwh=unserved,
                heat_balance_residual_kwh=demand-hp_heat-backup_heat-unserved)
            if not performance['usual_2dp_rounding_overlap']:
                row['issues'].append('표시COP와 능력/전력비의 통상 두자리 반올림 대조 불일치. 원문 쌍의 산술 시나리오이며 표시COP를 덮어쓰지 않습니다.')
        rows.append(row)
    totals = {key:_sum_complete(rows,key) for key in (
        'demand_kwh','base_served_kwh','base_unserved_kwh','base_gas_nm3','hp_heat_kwh','hp_main_kwh',
        'backup_heat_kwh','backup_gas_nm3','backup_electric_kwh','policy_served_kwh','policy_unserved_kwh')}
    complete = totals['policy_unserved_kwh'] is not None
    same_service = None if not complete else totals['base_unserved_kwh']==0 and totals['policy_unserved_kwh']==0
    policy_core = None if not complete else totals['hp_main_kwh']+totals['backup_electric_kwh']
    policy_total = None if policy_core is None or r['policy_aux_kwh'] is None else policy_core+r['policy_aux_kwh']
    gp = r['gas_price_krw_nm3']; ep = r['electric_price_krw_kwh']
    base_cost = None if gp is None or ep is None or r['base_aux_kwh'] is None else totals['base_gas_nm3']*gp+r['base_aux_kwh']*ep
    policy_cost = None if gp is None or ep is None or policy_total is None else totals['backup_gas_nm3']*gp+policy_total*ep
    saving = None if same_service is not True or base_cost is None or policy_cost is None else base_cost-policy_cost
    result = dict(totals,hours=hours,complete=complete,
        known_policy_hours=sum(row['hours'] for row in rows if row['policy_served_kwh'] is not None),
        known_hp_heat_subtotal_kwh=sum(row['hp_heat_kwh'] for row in rows if row['hp_heat_kwh'] is not None),
        same_full_demand_met_assuming_inputs=same_service,policy_core_kwh=policy_core,policy_total_kwh=policy_total,
        base_supply_energy_cost_krw=base_cost,policy_supply_energy_cost_krw=policy_cost,
        same_service_energy_cost_saving_krw=saving,
        actual_capacity_feasibility_verified=False,seasonal_cop=None,actual_installation_paid_krw=None,
        actual_incremental_om_paid_krw=None,nox_reduction_kg=None,pm25_reduction_kg=None,
        health_benefit_krw=None,full_net_benefit_krw=None)
    if any(not math.isfinite(v) for values in (result,*rows) for v in values.values() if type(v) in (int,float)):
        raise ValueError('난방 용량 검토 산출 범위를 벗어났습니다.')
    return dict(schema_version=1,model_version=VERSION,title='난방 부하별 용량·보조열원 검토',request=r,
        result=result,rows=rows,heatpump_snapshot=hp,boiler_snapshot=boiler,heat_value_snapshot=heat_value,
        source_snapshot=deepcopy(data['manifest']),source_review_snapshot=deepcopy(data['review']),
        data_versions=deepcopy(data['versions']),limitations=deepcopy(data['review']['limitations']),
        actual_policy_effect_verified=False,validated_weather_or_partload_model=False,
        method='구간별 HP출력=min(부하,보고능력×대수), 보조출력=min(남는부하,명시한보조용량), 나머지는미공급. 등가운전시간=HP열/(능력×대수), 본체전력=보고전력×대수×등가운전시간. LNG=공급열×3.6/(HHV×HHV효율). 용량 경계의 구간별 선형식이며 실제 비선형 부분부하·기상 예측모델은 아님.')


def example_request(question='히트펌프 한 대로 시간별 난방 수요를 충족할 수 있을까?'):
    return dict(question=question,heatpump_id='hp-26-5',units=1,boiler_id='boiler-26-20',
        heat_value_id='energy2022',base_capacity_kw=120.,backup_kind='none',backup_capacity_kw=None,
        electric_backup_efficiency=None,segments=[
            dict(label='낮은 부하',hours=1.,load_kw=40.,condition_id='heating1',evidence='가정',note='설명용1시간40kW 부하 가정. 현장 관측 아님.'),
            dict(label='피크 부하',hours=1.,load_kw=100.,condition_id='heating1',evidence='가정',note='설명용1시간100kW 부하 가정. 현장 관측 아님.')],
        base_aux_kwh=None,policy_aux_kwh=None,gas_price_krw_nm3=None,electric_price_krw_kwh=None,
        scope_note='설명용2시간·유효열140kWh·출수45°C. 기준용량120kW 가정. 같은 시험점에서 동일기종 동등듀티·손실/기동/축열 미반영 가정. 현장 최대부하 충족 검증 아님.',
        aux_note='',cost_note='',confirmed=True)
