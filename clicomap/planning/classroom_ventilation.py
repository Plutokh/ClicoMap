"""Model supply filtration and outdoor-air control during occupied hours."""

from math import isfinite

from .policy_workspace import _room


KIND = 'classroom_ventilation'
FLOWS = ('base_flow','vent_flow','high_flow')
ARMS = {'base':'기존 운전', 'filter':'급기 필터 교체', 'vent':'외기량 조정', 'high':'고농도 시간 외기량 감축'}
REF_CHILD = .0025
REF_ADULT = .0047
REF_CONVERSION = 3600*293.15/273
FIELDS = {
    'place':('대상 지역',''), 'facilities':('대상 시설 수','곳'), 'hours':('재실 시간','시간'),
    'volume':('교실 체적','m³'), 'base_flow':('기존 기계 외기량','m³/h'),
    'vent_flow':('환기 조정안 기계 외기량','m³/h'), 'high_flow':('고농도 때 기계 외기량','m³/h'),
    'leak':('비여과 침기량','m³/h'), 'penetration':('침기 입자 통과율','%'),
    'base_filter':('기존 급기 필터 PM2.5 제거율','%'), 'new_filter':('새 급기 필터 PM2.5 제거율','%'),
    'cadr':('실내 재순환 유효 CADR','m³/h'), 'deposition':('PM2.5 침착률','회/h'),
    'pm_initial':('초기 실내 PM2.5','µg/m³'), 'pm_out':('보통 외기 PM2.5','µg/m³'),
    'pm_high':('고농도 구간 외기 PM2.5','µg/m³'), 'pm_source':('실내 PM2.5 발생률','µg/h'),
    'co_initial':('초기 실내 CO₂','ppm'), 'co_out':('외기 CO₂','ppm'), 'co_source':('총 실내 CO₂ 발생량','L/h'),
    'children':('교실 재실 아동','명'), 'adults':('교실 재실 성인','명'),
    'high_after':('재실 시작 후 고농도 시작','시간'), 'high_hours':('고농도 구간 길이','시간'),
    'short_minutes':('가장 짧은 제어·재실 변화 구간','분'), 'outside_minutes':('외기 원자료 시간 간격','분'),
    'base_w':('기존 팬 소비전력','W'), 'filter_w':('필터 교체안 팬 소비전력','W'),
    'vent_w':('환기 조정안 팬 소비전력','W'), 'high_w':('고농도 감축 운전 팬 소비전력','W'),
    'grid':('소비단 전력 PM2.5 계수','g/kWh'),
}
COUNTS = {'facilities','children','adults'}
PM_FIELDS = {'penetration','base_filter','cadr','deposition','pm_initial','pm_source'}
CO_FIELDS = {'co_initial','co_out','co_source'}


def validate(key,value):
    high = (100 if key in ('penetration','base_filter','new_filter') else 24 if key in ('hours','high_hours','high_after') else 1e8)
    positive = key in ('hours','volume','high_hours','short_minutes','outside_minutes','facilities')
    if (type(value) not in (int,float) or not isfinite(value) or not 0<=value<=high
            or positive and value==0 or key in COUNTS and int(value)!=value):
        raise ValueError(FIELDS[key][0]+'의 값과 단위를 확인해 주세요.')


def windows(f):
    """One occupied interval or three explicit blocks with a high-PM event."""
    if 'hours' not in f:
        return ()
    length = f['hours']
    if f.get('mode')!='high':
        return ((length,False),)
    if f.get('high_full'):
        return ((length,True),)
    if not {'high_after','high_hours'}<=f.keys():
        return ()
    before,during = f['high_after'],f['high_hours']
    after = length-before-during
    if after < -1e-10:
        raise ValueError('고농도 구간은 입력한 재실 시간 안에 있어야 합니다.')
    return tuple((h,high) for h,high in ((before,False),(during,True),(after,False)) if h>1e-10)


def generation(f):
    if 'co_source' in f:
        return f['co_source'],False
    if f.get('use_emission_ref') and {'children','adults'}<=f.keys():
        return (f['children']*REF_CHILD+f['adults']*REF_ADULT)*REF_CONVERSION,True
    return None,False


def _path(f,arm,blocks,species,source):
    initial = f['pm_initial' if species=='pm' else 'co_initial']
    current=initial
    moments=[dict(time=0.,level=initial)]
    total,peak,time=0.,initial,0.
    rows=[]
    v=f['volume']
    for span, high in blocks:
        q=f['vent_flow'] if arm=='vent' else f['high_flow'] if arm=='high' and high else f['base_flow']
        leak=f['leak']
        if species=='pm':
            outside=f['pm_high' if high else 'pm_out']
            eta=f['new_filter' if arm=='filter' else 'base_filter']/100
            forcing=((q*(1-eta)+leak*f['penetration']/100)*outside+f['pm_source'])/v
            loss=(q+leak+f['cadr'])/v+f['deposition']
        else:
            forcing=((q+leak)*f['co_out']+1000*source)/v
            loss=(q+leak)/v
        end=_room(current,forcing,loss,span)
        for step in range(1,13):
            h=span*step/12
            moments.append(dict(time=time+h,level=_room(current,forcing,loss,h)['end']))
        rows.append(dict(hours=span,high=high,flow=q,start=current,forcing=forcing,loss=loss,
                         mean=end['mean'],end=end['end']))
        time+=span
        current=end['end']
        total+=end['mean']*span
        peak=max(peak,current)
    return dict(mean=total/time,integral=total,peak=peak,rows=rows,curve=moments)


def compare(f):
    for key in (FIELDS.keys() & f.keys())-{'place'}:
        validate(key,f[key])
    if {'base_flow','high_flow'}<=f.keys() and f['high_flow']>f['base_flow']:
        raise ValueError('고농도 감축안의 기계 외기량은 기존 외기량보다 커질 수 없습니다.')
    blocks=windows(f)
    source,reference=generation(f)
    co_data=source is not None and {'co_initial','co_out'}<=f.keys()
    pm_data=(PM_FIELDS<=f.keys() and (not any(high for _,high in blocks) or 'pm_high' in f)
             and (not any(not high for _,high in blocks) or 'pm_out' in f))
    shared=blocks and {'volume','base_flow','leak'}<=f.keys()
    arms=['base']
    if f.get('mode')=='high':
        if 'high_flow' in f:
            arms.append('high')
    else:
        if 'new_filter' in f:
            arms.append('filter')
        if 'vent_flow' in f:
            arms.append('vent')
    pm, co, energy = {}, {}, {}
    for arm in arms:
        if shared and pm_data:
            pm[arm]=_path(f,arm,blocks,'pm',source)
        if shared and co_data:
            # Filter removal is absent from the CO₂ balance.
            co[arm]=_path(f,arm,blocks,'co',source)
        power_key=arm+'_w'
        if blocks and power_key in f and (arm!='high' or 'base_w' in f):
            energy[arm]=sum(span*(f['base_w'] if arm=='high' and not high else f[power_key])/1000 for span,high in blocks)
    sampled=None
    if {'volume','base_flow','leak','short_minutes'}<=f.keys():
        flows=[f[key]+f['leak'] for key in FLOWS if key in f]
        fastest=max(flows)
        tau=60*f['volume']/fastest if fastest else None
        sampled=dict(tau=tau,interval=min(15,f['short_minutes']/4,tau/4 if tau is not None else 15))
    return dict(pm=pm,co=co,energy=energy,blocks=blocks,emission=source,reference=reference,sampled=sampled)
