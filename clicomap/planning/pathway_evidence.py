"""Reuse reviewed domestic unit facts, preserving proxy and eligibility limits."""
from calendar import monthrange,isleap
from copy import deepcopy
from .policy_pathways import months
from .portfolio_units import build as resolve,_factor
from .vehicle_cohorts import deterioration
from .calendar_activity import validate_profile

def public_request(resources,region,start,annual_budgets,*,focus='both',goal='NOx'):
    if not 1<=len(annual_budgets)<=5:raise ValueError('공개 참고 연결은1~5년 평가입니다.')
    catalog=resources['portfolio']['catalog'];n=len(annual_budgets)*12;clock=months(start,n)
    native=dict(region=region,start=start+'-01',years=1,lead_days=0,budget_krw=sum(annual_budgets),bus_capacity=0,boiler_capacity=0,
      daily_km=None,speed_kmh=None,vehicle_month=None,annual_gas_m3=None,reference_efficiency=None)
    resolved=resolve(catalog,native)['resolved'];vehicle=catalog['vehicle'];boiler=catalog['boiler'];shares=validate_profile(resources['seasonal']['profile'])
    cases={f'{shape}_speed_{speed}' for shape in ('seasonal','uniform') for speed in (20,30,40)}
    bus={c:{s:[] for s in ('NOx','PM2.5')} for c in sorted(cases)};boilers={c:{s:[] for s in boiler['reference_kg_per_1000m3']} for c in sorted(cases)};vkt=[]
    for month in clock:
        year,mo=map(int,month.split('-'));days=monthrange(year,mo)[1];distance=days*resolved['daily_km'];vkt.append(distance)
        for c in sorted(cases):
            speed=int(c.rsplit('_',1)[1]);seasonal=c.startswith('seasonal')
            for s in ('NOx','PM2.5'):
                ef,_=_factor(vehicle['road_factors'],resolved['vehicle_month'],s,speed)
                bus[c][s].append(distance*ef*deterioration('bus_large','diesel',resolved['vehicle_month'],year,s)/1000*vehicle['device_fraction']['NOx' if s=='NOx' else 'PM2_5'])
            gas=resolved['annual_reference_gas_m3']*(shares[mo-1] if seasonal else days/(366 if isleap(year) else 365))
            after=gas*resolved['reference_efficiency']/resolved['policy_efficiency']
            for s in boilers[c]:boilers[c][s].append((gas*boiler['reference_kg_per_1000m3'][s]-after*boiler['policy_kg_per_1000m3'][s])/1000)
    support=resolved['support'];p=[]
    descriptions=[('bus','경유버스 PM·NOx 동시저감장치',bus,support['grant_krw']+support['maintenance_reserve_krw'],36,
        '공개 속도함수·제작군'+resolved['vehicle_month']+'·시도 경유승합 주행거리 대용 '+str(resolved['daily_km'])+'km/일. 현재 장착 적합성·관내 재고 미검증. 36개월/보장거리까지만 효과 계산.'),
      ('boiler','가정용 LNG 콘덴싱 보일러',boilers,boiler['support']['grant_krw'],60,
        '공개 연소계수·동일 열서비스 효율 '+str(resolved['reference_efficiency'])+'→'+str(resolved['policy_efficiency'])+'·연1000m³ 기본 검토 가정 및 전국2025월별 가스 에너지 비중/균등 사용 대조. 현장 계량 아님. 60개월 수명은 사용자 확인 전 평가 가정.')]
    for pid,name,kernels,cost,life,basis in descriptions:
        if focus not in ('both',pid):continue
        stock=min(100000,int(sum(annual_budgets)//max(cost,1)))
        item=dict(id=pid,name=name,domain='transport' if pid=='bus' else 'heating',pool=pid+'_independent_target_pool',stock=stock,capacity=[stock]*n,participation=[1.]*n,
          capex_krw=[cost]*n,opex_krw=[0]*n,duty=[1.]*n,orders=[None]*n,existing=[],lead_months=1,lag_months=0,ramp_months=0.,life_months=life,decay_annual=0.,
          seasonal_weights=[1/12]*12,effects_annual_kg={c:{s:sum(values[:12]) for s,values in es.items()} for c,es in kernels.items()},monthly_effects_kg=kernels,
          monthly_activity=vkt if pid=='bus' else [1.]*n,activity_limit=vehicle['warranty_km'] if pid=='bus' else 1e15,
          effect_basis=basis+' 기본 적격 재고와 월 시공 상한은 총예산/대당 지원액에서 산출한 계산상 가정이며 실제 적격 대상·시공능력은 미확인.',cost_basis='공개 공공지원 참고단가. 버스 포함 관리 예약액은 일회 반영. 추가 월 관리지원액0원은 검토 가정이며 전체 설치·민간 운영비가0이라는 뜻이 아님. 현재 지원 자격·예산 공고 미확인. 정책 근거: '+str(vehicle.get('source_id','')) if pid=='bus' else '공개2025강남구 보일러 지원단가를 전용한 공공지원 시나리오. 월 관리지원액0원 가정. 실제 총사업비·현재 자격 미확인.')
        p.append(item)
    names={x['code']:x['name'] for x in resources['regions']}
    return dict(schema=1,region=region,region_name=names[region],start=start,months=n,mode='max_reduction',goal=goal,budget_krw=[annual_budgets[t//12] if t%12==0 else 0 for t in range(n)],
      carryover=True,budget_period_months=12,discount_rate=.045,policies=p,targets=[],rules=[],observations=[],frozen_months=0,cost_scope='public_support',source_limits=[],
      provenance=dict(kind='public_proxy',catalog=deepcopy(catalog),profile=deepcopy(resources['seasonal']['profile']),versions=deepcopy(resources['portfolio'].get('versions',{})),seasonal_versions=deepcopy(resources['seasonal']['versions']),sources=deepcopy(catalog['sources']),derived_delivery_bounds={item['id']:dict(upper=item['stock'],unit_cost_krw=item['capex_krw'][0],total_budget_krw=sum(annual_budgets),stock=True,capacity=True,capacity_mask=[True]*n) for item in p}))
