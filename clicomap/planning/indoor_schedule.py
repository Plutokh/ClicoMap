"""Piecewise-constant single-room balances with continuous concentration state."""
from copy import deepcopy
import math

from clicomap.planning.policy_workspace import _room

VERSION='indoor-schedule-v1'
EVIDENCE=('가정','대용값','사용자 제공 관측(미검증)')
KEYS={'question','space_note','volume_evidence','initial_evidence','reference_house_id','volume_m3','initial_ug_m3','segments',
      'price_krw_kwh','price_note','confirmed'}
SEGMENT_KEYS={'label','hours','outside_ug_m3','source_ug_h','deposition_h','base_air_h','base_penetration',
    'base_cadr_m3h','policy_air_h','policy_penetration','policy_cadr_m3h','occupied',
    'base_power_w','policy_power_w','evidence','note'}


def _number(x,label,high=1e12,positive=False):
    if type(x) not in (int,float) or not math.isfinite(x) or x<0 or x>high or (positive and x==0):
        raise ValueError(label+'의 유한한 값·단위를 확인하세요.')
    return x


def _text(x,label,required=True):
    if not isinstance(x,str) or len(x)>4000 or (required and not x.strip()):
        raise ValueError(label+'의 설명·근거를4,000자 이내로 입력하세요.')


def assess(data,request):
    if not isinstance(request,dict) or set(request)!=KEYS:raise ValueError('실내 운전 입력 항목을 확인하세요.')
    r=deepcopy(request)
    if r['confirmed'] is not True:raise ValueError('완전혼합·구간별 일정 계수·전용 가정을 확인하세요.')
    for k in ('question','space_note','price_note'):_text(r[k],k,required=k!='price_note')
    if any(r[k] not in EVIDENCE for k in ('volume_evidence','initial_evidence')):
        raise ValueError('공간과 초기농도의 근거 구분을 각각 선택하세요.')
    v=_number(r['volume_m3'],'실 체적 m³',1e9,True)
    initial=_number(r['initial_ug_m3'],'초기 PM2.5 µg/m³',1e6)
    house=None
    if r['reference_house_id'] is not None:
        matches=[x for x in data['records']['houses'] if x['id']==r['reference_house_id']]
        if len(matches)!=1 or matches[0]['experimental_volume_m3']!=v or r['volume_evidence']!='대용값':
            raise ValueError('공개 주택의 실험체적과 대용 구분을 확인하세요.')
        house=deepcopy(matches[0])
    if not isinstance(r['segments'],list) or not 1<=len(r['segments'])<=1000:
        raise ValueError('시간순으로 연속된1~1,000개 운전 구간을 입력하세요.')
    for n,s in enumerate(r['segments'],1):
        if not isinstance(s,dict) or set(s)!=SEGMENT_KEYS:raise ValueError(f'{n}구간 입력 항목을 확인하세요.')
        for k in ('label','note'):_text(s[k],f'{n}구간 '+k)
        if s['evidence'] not in EVIDENCE or type(s['occupied']) is not bool:
            raise ValueError(f'{n}구간의 근거 구분과 체류 여부를 확인하세요.')
        _number(s['hours'],f'{n}구간 시간 h',8760,True)
        _number(s['outside_ug_m3'],f'{n}구간 외기 PM2.5',1e6)
        _number(s['source_ug_h'],f'{n}구간 실내발생 µg/h',1e15)
        _number(s['deposition_h'],f'{n}구간 침착1/h',1e5)
        for prefix in ('base','policy'):
            _number(s[prefix+'_air_h'],f'{n}구간 자연상태 외기교환1/h',1e5)
            _number(s[prefix+'_penetration'],f'{n}구간 외기입자 통과율',1)
            _number(s[prefix+'_cadr_m3h'],f'{n}구간 유효CADR m³/h',1e12)
            if s[prefix+'_power_w'] is not None:_number(s[prefix+'_power_w'],f'{n}구간 전체전력 W',1e9)
    total_hours=sum(s['hours'] for s in r['segments'])
    if total_hours>8760:raise ValueError('총 평가시간은8,760시간 이내입니다. 연간 관측값으로 자동 해석하지 않습니다.')
    tariff=r['price_krw_kwh']
    if tariff is not None:
        _number(tariff,'전력단가 원/kWh',1e6)
        _text(r['price_note'],'전력요금 시점·세금·요금제·전력 범위')
    c=dict(base=initial,policy=initial)
    integrals=dict(base=0.,policy=0.);occupied_integrals=dict(base=0.,policy=0.)
    occupied_peaks=dict(base=None,policy=None);energy=dict(base=0.,policy=0.)
    occupied_hours=0.;elapsed=0.;rows=[];curve=[]
    for index,s in enumerate(r['segments']):
        h=s['hours'];row=dict(index=index+1,label=s['label'],start_h=elapsed,end_h=elapsed+h,occupied=s['occupied'])
        starts=dict(c);terms={}
        for prefix in ('base','policy'):
            air=s[prefix+'_air_h'];cadr=s[prefix+'_cadr_m3h']
            forcing=air*s[prefix+'_penetration']*s['outside_ug_m3']+s['source_ug_h']/v
            loss=air+s['deposition_h']+cadr/v
            terms[prefix]=(forcing,loss)
            z=_room(c[prefix],forcing,loss,h);integral=z['mean']*h
            row[prefix+'_initial_ug_m3']=c[prefix]
            row[prefix+'_end_ug_m3']=z['end'];row[prefix+'_mean_ug_m3']=z['mean']
            row[prefix+'_integral_ug_h_m3']=integral
            # Conservation residual is a numerical diagnostic, not observed mass.
            row[prefix+'_balance_residual_ug']=v*(z['end']-c[prefix])+loss*v*integral-forcing*v*h
            integrals[prefix]+=integral
            if s['occupied']:
                occupied_integrals[prefix]+=integral
                peak=max(c[prefix],z['end'])
                occupied_peaks[prefix]=peak if occupied_peaks[prefix] is None else max(peak,occupied_peaks[prefix])
            power=s[prefix+'_power_w']
            e=None if power is None else power*h/1000
            row[prefix+'_kwh']=e
            energy[prefix]=None if energy[prefix] is None or e is None else energy[prefix]+e
            c[prefix]=z['end']
        for step in range(21):
            t=h*step/20
            curve.append(dict(time_h=elapsed+t,segment=index+1,occupied=s['occupied'],
                base_ug_m3=_room(starts['base'],*terms['base'],t)['end'],
                policy_ug_m3=_room(starts['policy'],*terms['policy'],t)['end']))
        if s['occupied']:occupied_hours+=h
        elapsed+=h;rows.append(row)
    result=dict(hours=total_hours,occupied_hours=occupied_hours,
        base_mean_ug_m3=integrals['base']/total_hours,policy_mean_ug_m3=integrals['policy']/total_hours,
        mean_reduction_ug_m3=(integrals['base']-integrals['policy'])/total_hours,
        base_end_ug_m3=c['base'],policy_end_ug_m3=c['policy'],
        base_occupied_mean_ug_m3=None if not occupied_hours else occupied_integrals['base']/occupied_hours,
        policy_occupied_mean_ug_m3=None if not occupied_hours else occupied_integrals['policy']/occupied_hours,
        occupied_exposure_reduction_ug_h_m3=None if not occupied_hours else occupied_integrals['base']-occupied_integrals['policy'],
        base_occupied_peak_ug_m3=occupied_peaks['base'],policy_occupied_peak_ug_m3=occupied_peaks['policy'],
        base_kwh=energy['base'],policy_kwh=energy['policy'],
        energy_cost_saving_krw=None if tariff is None or None in energy.values() else (energy['base']-energy['policy'])*tariff,
        actual_installation_paid_krw=None,actual_incremental_om_paid_krw=None,
        regional_pm25_reduction_kg=None,health_benefit_krw=None,full_net_benefit_krw=None)
    if any(not math.isfinite(x) for row in [result,*rows,*curve] for x in row.values() if type(x) in (int,float)):
        raise ValueError('계산 결과가 범위를 벗어났습니다.')
    return dict(schema_version=1,model_version=VERSION,request=r,result=result,rows=rows,curve=curve,
        selected_house_snapshot=house,
        data_versions=deepcopy(data['versions']),source_snapshot=deepcopy(data['manifest']),
        reference_snapshot=deepcopy(data['records']),actual_policy_effect_verified=False,
        method='dC/dt=a·p·C외기+S/V−(a+k+CADR/V)·C. 구간별 지수해·해석적 적분, 종료농도 연속 전달; 구간 평균CADR로 대체하지 않음.',
        curve_note='표시 점은 각 구간20등분 시각의 해석해입니다. 계산의 시간적분은 이 점들의 수치적분이 아닙니다.',
        limitations=deepcopy(data['records']['limitations']))


def example_request(question='교실 청정기 연속 운전과 체류시간 운전 비교'):
    """Explicit hypothetical inputs; never a replay of the domestic experiments."""
    segments=[]
    for i in range(4):
        occupied=i%2==0
        segments.append(dict(label=('체류' if occupied else '비움')+str(i//2+1),hours=2.,occupied=occupied,
            outside_ug_m3=35.,source_ug_h=0.,deposition_h=.1,base_air_h=.5,base_penetration=1.,
            base_cadr_m3h=300.,policy_air_h=.5,policy_penetration=1.,policy_cadr_m3h=300. if occupied else 0.,
            base_power_w=None,policy_power_w=None,evidence='가정',
            note='설명용 가상 운전. W·실제 현장자료 없음; 정지 중 대기전력도 미확보.'))
    return dict(question=question,space_note='설명용 가상150m³·초기35µg/m³. 국내 실험일 재현 아님. 모든 운전·침기·발생·체류 조건 가정.',
        volume_evidence='가정',initial_evidence='가정',reference_house_id=None,volume_m3=150.,initial_ug_m3=35.,
        segments=segments,price_krw_kwh=None,price_note='',confirmed=False)
