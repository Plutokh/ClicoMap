"""Keep observed collection accounting separate from bounded, transferred dry-road EFs."""
from copy import deepcopy
import math

VERSION='road-dust-v1'
KEYS={'question','mode','route_id','uniform_density_confirmed','segments','context_note',
      'incremental_cost_krw','cost_note','confirmed'}
SEGMENT_KEYS={'label','vkt','base_silt_g_m2','policy_silt_g_m2','mean_weight_mg','mean_speed_kph',
              'dry_paved','evidence','note'}
EVIDENCE=('가정','대용값','사용자 제공 관측(미검증)')


def _number(value,label,maximum=1e12):
    if type(value) not in (int,float) or not math.isfinite(value) or value<0 or value>maximum:
        raise ValueError(label+'의 유한한 값·단위를 확인하세요.')
    return value


def _text(value,label,required=True):
    if not isinstance(value,str) or len(value)>4000 or (required and not value.strip()):
        raise ValueError(label+'의 설명을4,000자 이내로 입력하세요.')


def _complete_sum(rows,key):
    return None if any(row[key] is None for row in rows) else sum(row[key] for row in rows)


def assess(data,request):
    if not isinstance(request,dict) or set(request)!=KEYS:
        raise ValueError('도로먼지 입력 항목을 확인하세요.')
    r=deepcopy(request)
    if r['confirmed'] is not True:
        raise ValueError('수거·부피·질량·재비산과 전용 가정의 경계를 확인하세요.')
    for key in ('question','context_note','cost_note'):
        _text(r[key],key,required=key!='cost_note')
    if type(r['uniform_density_confirmed']) is not bool:
        raise ValueError('균일밀도 전용 여부를 명시하세요.')
    if r['incremental_cost_krw'] is not None:
        _number(r['incremental_cost_krw'],'명시한 추가비용 원',1e15)
        _text(r['cost_note'],'추가비용 기간·항목·가격시점·가정 근거')
    if not isinstance(r['segments'],list):
        raise ValueError('도로먼지 구간 입력을 확인하세요.')
    result=dict(actual_installation_paid_krw=None,actual_incremental_om_paid_krw=None,
        actual_observed_pm10_capture_kg=None,actual_observed_pm25_capture_kg=None,
        causal_pm10_reduction_kg=None,causal_pm25_reduction_kg=None,ambient_pm25_change_ug_m3=None,
        health_benefit_krw=None,full_net_benefit_krw=None,
        assumed_incremental_cost_krw=r['incremental_cost_krw'])
    if r['mode']=='collection':
        routes={road['id'] for road in data['records']['roads']}
        if not isinstance(r['route_id'],str) or r['route_id'] not in routes|{'all'} or r['segments']:
            raise ValueError('공개 수거 검토는 대상 도로를 선택하고 일반교통 구간을 비워 두세요.')
        trips=[deepcopy(t) for t in data['records']['trips'] if r['route_id']=='all' or t['road_id']==r['route_id']]
        km=sum(t['cleaning_vehicle_km'] for t in trips)
        mass=sum(t['collected_silt_kg'] for t in trips)
        rows=[]
        for trip in trips:
            row=dict(trip,proxy_geometric_pm10_kg=None,proxy_geometric_pm25_kg=None)
            if r['uniform_density_confirmed']:
                row['proxy_geometric_pm10_kg']=trip['collected_silt_kg']*trip['reported_volume_pm10_pct']/100
                row['proxy_geometric_pm25_kg']=trip['collected_silt_kg']*trip['reported_volume_pm25_pct']/100
            rows.append(row)
        result.update(complete=True,study_design_coverage_verified=False,visits=len(rows),observed_cleaning_vehicle_km=km,
            observed_collected_silt_kg=mass,collected_silt_g_per_cleaning_km=mass*1000/km,
            published_row_mean_estimated_pm10_g_km=sum(t['published_estimated_pm10_g_km'] for t in trips)/len(trips),
            published_row_mean_estimated_pm25_g_km=sum(t['published_estimated_pm25_g_km'] for t in trips)/len(trips),
            reported_all_roads_mean_pm10_g_km=data['records']['collection_context']['published_mean_estimated_pm10_g_km'],
            reported_all_roads_mean_pm25_g_km=data['records']['collection_context']['published_mean_estimated_pm25_g_km'],
            proxy_geometric_pm10_kg=_complete_sum(rows,'proxy_geometric_pm10_kg'),
            proxy_geometric_pm25_kg=_complete_sum(rows,'proxy_geometric_pm25_kg'),
            conditional_resuspended_pm10_change_kg=None,conditional_resuspended_pm25_change_kg=None)
        for pm in ('pm10','pm25'):
            proxy=result['proxy_geometric_'+pm+'_kg']
            result['proxy_'+pm+'_g_per_total_cleaning_km']=None if proxy is None else proxy*1000/km
        method='선택한 공개 회차의 청소차 반복 운행거리·75µm이하 수거 미사를 합산. 선택 시에만 균일밀도 가정으로 미사kg×레이저입도 부피비를 기하학적 입도 질량 대용으로 산술 환산. 원단위의 평균과 총질량/총거리를 구분. 대기배출 감축으로 자동 전환하지 않음.'
    elif r['mode']=='dry_ef':
        if r['route_id'] is not None or r['uniform_density_confirmed'] is not False:
            raise ValueError('건조 재비산 모드에 수거 도로·균일밀도 가정을 자동 연결하지 않습니다.')
        if not 1<=len(r['segments'])<=1000:
            raise ValueError('일반교통의1~1,000개 구간을 입력하세요.')
        factors=data['records']['dry_paved_ef'];rows=[]
        numeric=('vkt','base_silt_g_m2','policy_silt_g_m2','mean_weight_mg','mean_speed_kph')
        for i,s in enumerate(r['segments'],1):
            if not isinstance(s,dict) or set(s)!=SEGMENT_KEYS:
                raise ValueError(f'{i}구간 입력 항목을 확인하세요.')
            for key in ('label','note'):
                _text(s[key],f'{i}구간 '+key)
            if s['evidence'] not in EVIDENCE or type(s['dry_paved']) is not bool:
                raise ValueError(f'{i}구간의 근거 구분·건조 포장도로 여부를 확인하세요.')
            row=dict(index=i,input_snapshot=deepcopy(s),issues=[])
            for key in numeric:
                if s[key] is None:
                    row['issues'].append(key+' 미확보')
                else:
                    _number(s[key],f'{i}구간 '+key)
            w=None if s['mean_weight_mg'] is None else s['mean_weight_mg']*1000/factors['kg_per_short_ton']
            row['mean_weight_short_ton']=w
            for key,bounds in [('base_silt_g_m2',factors['silt_g_m2_range']),
                               ('policy_silt_g_m2',factors['silt_g_m2_range']),
                               ('mean_speed_kph',factors['speed_kph_range'])]:
                if s[key] is not None and not bounds[0]<=s[key]<=bounds[1]:
                    row['issues'].append(key+'는 확보한 원식 시험범위 밖')
            if w is not None and not factors['weight_short_ton_range'][0]<=w<=factors['weight_short_ton_range'][1]:
                row['issues'].append('fleet 평균중량은 환산 후 원식 W2~42short ton 범위 밖')
            if not s['dry_paved']:
                row['issues'].append('건조 포장도로 조건 미확인; 살수·강우 효과를 원식으로 대체하지 않음')
            for pm,source_key in [('pm10','PM10'),('pm25','PM25')]:
                k=factors['k_g_vkt'][source_key]
                for prefix in ('base','policy'):
                    ef=None if row['issues'] else k*s[prefix+'_silt_g_m2']**factors['silt_exponent']*w**factors['weight_exponent']
                    row[prefix+'_ef_'+pm+'_g_vkt']=ef
                    row[prefix+'_'+pm+'_kg']=None if ef is None else ef*s['vkt']/1000
                row[pm+'_change_kg']=None if row['issues'] else row['base_'+pm+'_kg']-row['policy_'+pm+'_kg']
            rows.append(row)
        result.update(complete=all(not row['issues'] for row in rows),segments=len(rows),
            known_supported_segments=sum(not row['issues'] for row in rows),
            requested_traffic_vkt=_complete_sum(r['segments'],'vkt'),
            known_supported_traffic_vkt=sum(row['input_snapshot']['vkt'] for row in rows if not row['issues']))
        for pm in ('pm10','pm25'):
            for prefix in ('base','policy'):
                result['conditional_'+prefix+'_'+pm+'_kg']=_complete_sum(rows,prefix+'_'+pm+'_kg')
            change=_complete_sum(rows,pm+'_change_kg')
            result['conditional_resuspended_'+pm+'_change_kg']=change
            known=[row[pm+'_change_kg'] for row in rows if row[pm+'_change_kg'] is not None]
            result['known_'+pm+'_change_subtotal_kg']=sum(known) if known else None
            result['conditional_cost_per_'+pm+'_kg']=None if change is None or change<=0 or r['incremental_cost_krw'] is None else r['incremental_cost_krw']/change
        method='건조 포장도로 구간별 E(g/VKT)=k×sL^0.91×W(short ton)^1.02. Mg→short ton=NIST환산. 같은 일반교통VKT에서(기준EF−대안EF)×VKT/1000kg을 합산. 전체fleet 평균중량1개 사용·범위밖 외삽과 습윤보정·수거자료 자동전용 없음. 외국 경험식의 비선형 시나리오이며 국내 검증효과 아님.'
    else:
        raise ValueError('공개 수거 검토 또는 건조 재비산 모드를 선택하세요.')
    if any(not math.isfinite(v) for v in result.values() if type(v) in (int,float)):
        raise ValueError('도로먼지 산출 범위를 벗어났습니다.')
    return dict(schema_version=1,model_version=VERSION,title='도로 청소 관측·재비산 검토',request=r,
        result=result,rows=rows,method=method,actual_policy_effect_verified=False,
        korea_emission_model_validated=False,source_snapshot=deepcopy(data['manifest']),
        reference_snapshot=deepcopy(data['records']),data_versions=deepcopy(data['versions']),
        limitations=deepcopy(data['records']['limitations']))


def example_request(question='도로 청소 수거 기록과 실제 미세먼지 감축은 어떻게 다를까?'):
    return dict(question=question,mode='collection',route_id='all',uniform_density_confirmed=False,segments=[],
        context_note='서울 관악2018 공개 수거 관측 조회. 다른 지역/기간으로 전용하지 않으며 부피분율을 실측PM 질량으로 바꾸지 않음.',
        incremental_cost_krw=None,cost_note='',confirmed=True)
