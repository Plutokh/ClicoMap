"""Compare one road sweeper on a common workday and check charging in sequence."""

from math import floor, isfinite


CHUNGJU = dict(title='충주시의회 · 2026 본예산 노면청소차 청소솔',
               url='https://council.chungju.go.kr/minutes/svc/web/cms/mnts/SvcMntsViewer.php?mode=spkr1&schSn=4011&spkrCd=MBR9110')
LOGS = dict(title='충주시 공무용 차량 관리 규칙',url='https://www.law.go.kr/ordinInfoP.do?ordinSeq=2126697')
CALTRANS = dict(title='Caltrans · 경유 노면청소차 실도로 PEMS, 그림 5-20·표 8-1',
                url='https://dot.ca.gov/-/media/dot-media/programs/research-innovation-system-information/documents/final-reports/ca22-task-3130-dor.pdf')
COLD = dict(title='NREL · 한파 조건에서 전기차와 충전 운영',url='https://www.nrel.gov/docs/fy24osti/89889.pdf')
INVENTORY = dict(title='국가미세먼지정보센터 · 도로이동오염원과 비산먼지 분류',
                 url='https://air.go.kr/contents/view.do?contentsId=3&menuId=26')
BRUSH_BUDGET = 20_000_000
PEMS = {'travel':23.26,'idle':8.03,'work':14.49}
PEMS_CHOICE = 'Caltrans NOx 실도로 운전 상태별 대용값 적용'
RESUSPENSION = '도로 재비산 효과는 별개로 보겠습니다.'
SPECIES = ('NOx','PM2.5','PM10','CO','VOC')
MODES = {'travel':'비청소 이동','idle':'장치 정지 공회전','work':'청소장치 가동'}
SPECS = {
    'km':('차량 총 주행거리','km',1500),'work_km':('청소장치 켠 주행거리','km',1500),
    'travel_h':('비청소 이동 시간','시간',24),'idle':('장치 정지 공회전','시간',24),'work':('청소장치 가동','시간',24),
    'travel_coeff':('비청소 이동 배출계수','g/km',5000),'travel_hour_coeff':('비청소 이동 시간당 배출계수','g/h',10000),
    'idle_coeff':('장치 정지 공회전 배출계수','g/h',10000),'work_coeff':('청소장치 가동 중 차량 배출계수','g/h',10000),
    'travel_pct':('비청소 이동 장치 감축률','%',100),'idle_pct':('공회전 장치 감축률','%',100),'work_pct':('청소장치 가동 중 저감률','%',100),
    'grid_kwh':('같은 작업일 청구 전력량','kWh',10000),'grid_coeff':('소비단 전력 배출계수','g/kWh',5000),
    'grid_price':('전력 변동 단가','원/kWh',100000),'diesel_litres':('저감장치안 하루 경유 사용량','L',5000),
    'diesel_price':('경유 단가','원/L',100000),'retrofit_cost':('저감장치 설치비','원',10**10),'electric_cost':('전기 청소차 구매비','원',10**10),
    'charges':('교대 중 충전 횟수','회',12),'charge_min':('회당 실제 충전시간','분',1440),'overhead':('회당 충전 대기·이동시간','분',1440),
    'shift':('하루 교대시간','분',1440),'need_min':('예정 이동·청소시간','분',1440),
    'net_kw':('한파 회당 배터리 유입 평균전력','kW',1000),'capacity':('한파 사용가능 배터리 용량','kWh',5000),
    'initial':('한파 출발 사용가능 에너지','kWh',5000),
}


def chungju(place):
    return str(place or '').endswith('충주시')


def _valid(value,limit):
    return type(value) in (int,float) and isfinite(value) and 0<=value<=limit


def _validate(fields):
    for key,(label,unit,limit) in SPECS.items():
        if key not in fields:
            continue
        x = fields[key]
        if not _valid(x,limit) or unit in ('회','분','원') and int(x)!=x:
            raise ValueError(f'{label}은 0~{limit:,} {unit} 범위로 알려주세요.')
    if {'km','work_km'}<=fields.keys() and fields['work_km']>fields['km']:
        raise ValueError('청소장치 켠 주행거리는 같은 날의 차량 총 주행거리 이하입니다.')
    if sum(fields.get(key,0) for key in ('travel_h','idle','work'))>24:
        raise ValueError('서로 겹치지 않는 이동·공회전·청소 시간이 하루 24시간을 넘습니다.')
    if {'initial','capacity'}<=fields.keys() and fields['initial']>fields['capacity']:
        raise ValueError('출발 사용가능 에너지는 한파 사용가능 용량 이하여야 합니다.')
    if fields.get('species') not in (None,*SPECIES):
        raise ValueError('배출 물질을 다시 확인해 주세요.')
    if 'demands' in fields:
        values = fields['demands']
        if not isinstance(values,list) or not 1<=len(values)<=13 or not all(_valid(x,5000) for x in values):
            raise ValueError('충전 사이 각 구간의 필요 에너지를 kWh로 확인해 주세요.')
        if 'charges' in fields and len(values)!=fields['charges']+1:
            raise ValueError('구간별 에너지 개수는 충전 횟수보다 하나 많아야 합니다.')


def _product(left,right):
    return left*right if left is not None and right is not None else None


def _segments(demands,initial,capacity,incoming):
    rows = []
    before = initial
    for index,demand in enumerate(demands):
        after_work = max(0,before-demand)
        received = min(capacity-after_work,incoming) if index<len(demands)-1 else 0
        next_charge = after_work+received
        rows.append(dict(segment=index+1,start=before,demand=demand,unmet=max(0,demand-before),received=received,end=next_charge))
        before = next_charge
    return rows


def _duration_floor(demands,initial,capacity,power):
    def shortage(minutes):
        return sum(row['unmet'] for row in _segments(demands,initial,capacity,power*minutes/60))

    low,high = 0,1440
    if shortage(high)>1e-9:
        return None,None
    while low<high:
        middle = (low+high)//2
        if shortage(middle)>1e-9:
            low = middle+1
        else:
            high = middle
    return low,shortage(low-1) if low else None


def _battery(fields):
    count = fields.get('charges')
    minutes = fields.get('charge_min')
    overhead = fields.get('overhead')
    stop = 0 if count==0 else count*(minutes+overhead) if None not in (count,minutes,overhead) else None
    shift, need = fields.get('shift'),fields.get('need_min')
    available = max(0,shift-stop) if None not in (shift,stop) else None
    gap = max(0,need-available) if None not in (need,available) else None
    rows = []
    minimum,previous_shortage = None,None
    maximum = floor((shift-need)/count-overhead) if count and None not in (shift,need,overhead) else None
    keys = {'charges','capacity','initial','demands'} | ({'net_kw','charge_min'} if count else set())
    if keys<=fields.keys():
        cycle = fields['demands'], fields['initial'], fields['capacity']
        rows = _segments(*cycle,fields['net_kw']*minutes/60 if count else 0)
        if count:
            minimum,previous_shortage = _duration_floor(*cycle,fields['net_kw'])
    return dict(stop=stop,available=available,gap=gap,segments=rows,
                unmet=sum(row['unmet'] for row in rows) if rows else None,
                minimum=minimum,maximum=maximum,previous_shortage=previous_shortage)


def assess(fields):
    _validate(fields)
    travel_distance = fields['km']-fields['work_km'] if {'km','work_km'}<=fields.keys() else None
    use_reference = fields.get('reference') and fields.get('species')=='NOx'
    travel_by_hour = 'travel_coeff' not in fields and ('travel_hour_coeff' in fields or use_reference)
    quantities = dict(travel=fields.get('travel_h') if travel_by_hour else travel_distance,idle=fields.get('idle'),work=fields.get('work'))
    coefficients = dict(travel=fields.get('travel_hour_coeff',PEMS['travel'] if use_reference else None) if travel_by_hour else fields.get('travel_coeff'),
                        idle=fields.get('idle_coeff',PEMS['idle'] if use_reference else None),work=fields.get('work_coeff',PEMS['work'] if use_reference else None))
    base = {key:0 if quantities[key]==0 else _product(quantities[key],coefficients[key]) if fields.get('species') else None for key in MODES}
    remaining = {key:0 if base[key]==0 else base[key]*(1-fields[key+'_pct']/100) if base[key] is not None and key+'_pct' in fields else None for key in MODES}
    baseline = sum(base.values()) if all(x is not None for x in base.values()) else None
    retrofit = sum(remaining.values()) if all(x is not None for x in remaining.values()) else None
    grid = _product(fields.get('grid_kwh'),fields.get('grid_coeff')) if fields.get('species') else None
    return dict(travel_distance=travel_distance,travel_by_hour=travel_by_hour,quantities=quantities,coefficients=coefficients,
                base=base,baseline=baseline,remaining=remaining,retrofit=retrofit,grid=grid,
                electricity_cost=_product(fields.get('grid_kwh'),fields.get('grid_price')),
                diesel_cost=_product(fields.get('diesel_litres'),fields.get('diesel_price')),battery=_battery(fields))


def next_input(fields, work):
    view = fields['view']
    if view=='activity':
        missing = tuple(k for k in ('km','work_km','work') if k not in fields)
        return missing,'거리계에서 총거리와 장치 작동 중 거리, 장치 로그에서 가동시간을 알려주세요.' if missing else '',[]
    if view=='charging':
        keys = ('charges','shift','need_min')+(() if fields.get('charges')==0 else ('charge_min','overhead'))
        if missing:=tuple(k for k in keys if k not in fields):
            return missing,'일정에 필요한 값은 '+', '.join(SPECS[k][0] for k in missing)+'입니다.',[]
        if work['battery']['gap']>0:
            return (), '', []
        keys = ('initial','capacity','demands')+(() if fields.get('charges')==0 else ('net_kw',))
        labels = {**{k:entry[0] for k,entry in SPECS.items()},'demands':'충전 사이 구간별 필요 에너지'}
        missing = tuple(k for k in keys if k not in fields)
        return missing,'배터리가 각 구간을 버티는지 확인할 항목은 '+', '.join(labels[k] for k in missing)+'입니다.' if missing else '',[]
    if 'species' not in fields:
        return ('species',),'비교할 직접 배출 물질을 알려주세요. NOx·PM2.5·PM10을 평가할 수 있습니다.',[PEMS_CHOICE]
    missing = tuple(k for k in (('travel_h',) if work['travel_by_hour'] else ('km','work_km'))+('idle','work') if k not in fields)
    if missing:
        return missing,'같은 날의 작업량 기록에서 다음 값이 필요합니다. '+', '.join(SPECS[k][0] for k in missing)+'.',[]
    rate_keys = dict(travel='travel_hour_coeff' if work['travel_by_hour'] else 'travel_coeff',idle='idle_coeff',work='work_coeff')
    if missing:=tuple(rate_keys[k] for k in MODES if work['base'][k] is None):
        return missing,'각 구간에서 따로 측정한 동일 물질의 배출계수를 알려주세요.',[PEMS_CHOICE] if fields['species']=='NOx' else []
    if missing:=tuple(k+'_pct' for k in MODES if work['remaining'][k] is None):
        return missing,'저감장치 감축률은 실제 운전 상태별로 알려주세요. 세 구간에 공통으로 적용할 비율도 명시할 수 있습니다.',[]
    if view=='layers':
        missing = tuple(k for k in ('grid_kwh','grid_coeff','grid_price','diesel_litres','diesel_price') if k not in fields)
        return missing,'전력 배출과 변동비 계산에 필요한 값은 '+', '.join(SPECS[k][0] for k in missing)+'입니다.' if missing else '',[]
    return (), '', []
