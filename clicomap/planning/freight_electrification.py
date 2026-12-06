"""Compare truck conversion at equal service and quantify charging-related trip loss."""

from math import isclose, isfinite

from .grid_loss_reference import LOSS_2025


ARMS = {'full': '전체 전환안', 'priority': '장거리 우선안'}
SPECS = {
    'full_count': ('전체 전환 대수', '대', 100_000),
    'priority_count': ('장거리 우선 전환 대수', '대', 100_000),
    'days': ('연간 실제 운행일', '일', 366),
    'full_km': ('전체 차량의 대당 평균 주행거리', 'km/운행일', 10_000),
    'priority_km': ('장거리군 대당 평균 주행거리', 'km/운행일', 10_000),
    'common_nox': ('두 차량군에 적용할 경유 NOx 계수', 'g/km', 1_000),
    'full_nox': ('전체 차량군의 거리 가중 NOx 계수', 'g/km', 1_000),
    'priority_nox': ('장거리군의 거리 가중 NOx 계수', 'g/km', 1_000),
    'speed': ('두 군에 적용할 운행 평균차속', 'km/h', 100),
    'electricity': ('충전 전력 소비 원단위', 'kWh/km', 20),
    'grid': ('충전 소비단 전력 NOx 계수', 'g/kWh', 1_000),
    'generation': ('발전단 NOx 계수', 'g/kWh', 1_000),
    'delivery_loss': ('송배전 손실률', '%', 99.9),
    'lost_trips': ('충전으로 줄어드는 대당 하루 운행 횟수', '회/대·운행일', 100),
    'initial_trips': ('충전 전 대당 하루 운행 횟수', '회/대·운행일', 100),
    'restored_pct': ('다른 배차로 보충하는 운행 비중', '%', 100),
    'trip_tonnes': ('미충족 운행 1회당 평균 화물량', 't/회', 200),
}
KTDB = dict(title='국가교통DB · 2022년 제7권 해상화물 OD 본조사',
            url='https://www.ktdb.go.kr/DATA/pblcte/20230510102651997.pdf')
PORT = dict(title='평택지방해양수산청 · 공공데이터 개방 현황',
            url='https://pyeongtaek.mof.go.kr/ko/page.do?menuIdx=2094')
TS = dict(title='한국교통안전공단 · 자동차 주행거리 통계 조사 방법',
          url='https://main.kotsa.or.kr/portal/contents.do?menuCode=01060203')
CAPSS = dict(title='국가미세먼지정보센터 · 국가 대기오염물질 배출량 산정방법 편람 Ⅶ',
             url='https://capss.air.go.kr/article/view.do?articleId=491&boardId=8&currentPageNo=1&menuId=49')
SURVEY = '2022년 8월 22~26일 전국 조사 기간의 평택항 게이트 표본'
GATE_COUNTS = {'반입': (519, 757), '반출': (200, 296)}  # KTDB, printed p. 40, Table 2-12.
PORT_CHOICES = ('보령기력', '인천복합')
GRID_CHOICE = '2025년 {plant} 공표 발전 NOx를 전력 대용값으로 적용'
CAPSS_ROWS = {'tractor': ('특수차 견인차', '07060201', '2-9', 42.7393, -1.2949),
              'truck': ('대형 화물차', '07050401', '2-10', 18.0405, -1.0986)}
ROAD_CHOICE = '2015년 이후 경유 {category} CAPSS NOx 참고식을 두 군에 적용'


def _validate(fields):
    for key,(label,unit,limit) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        if (type(value) not in (int,float) or not isfinite(value) or not 0<=value<=limit
                or unit in ('대','일') and value%1 or key in ('full_km','priority_km','electricity') and value==0):
            raise ValueError(f'{label}의 범위와 단위를 확인해 주세요. 최대 {limit:,} {unit}입니다.')
    if {'full_count','priority_count'} <= fields.keys() and fields['priority_count']>fields['full_count']:
        raise ValueError('장거리 우선 전환 대수는 같은 차량군의 전체 대수 이하여야 합니다.')
    if {'full_km','priority_km'} <= fields.keys() and fields['priority_km']<fields['full_km']:
        raise ValueError('장거리 우선군의 평균 주행거리는 전체 평균 이상이어야 합니다.')
    if {'initial_trips','lost_trips'} <= fields.keys() and fields['lost_trips']>fields['initial_trips']:
        raise ValueError('충전으로 줄어드는 횟수는 원래 운행 횟수 이하여야 합니다.')
    if 'speed' in fields and fields['speed']<10:
        raise ValueError('평균차속 참고식은 10~100km/h의 주행 시나리오에 적용합니다. 공회전은 별도 산정합니다.')


def assess(fields, *, power_reference=None):
    _validate(fields)
    full_count, priority_count = fields.get('full_count'), fields.get('priority_count')
    full_km, priority_km = fields.get('full_km'), fields.get('priority_km')
    if None not in (full_count,priority_count,full_km,priority_km):
        full_day, priority_day = full_count*full_km, priority_count*priority_km
        if priority_day>full_day or full_count==priority_count and not isclose(full_day,priority_day):
            raise ValueError('같은 차량군의 장거리 부분집합이 전체 주행거리와 맞는지 확인해 주세요.')
    days = fields.get('days')
    grid = fields.get('grid')
    power = None
    loss_pct = fields.get('delivery_loss')
    if grid is None and 'generation' in fields and loss_pct is not None:
        grid = fields['generation']/(1-loss_pct/100)
    if grid is None and fields.get('grid_plant') and 'generation' not in fields:
        if (not isinstance(power_reference,dict) or power_reference.get('plant')!=fields['grid_plant']
                or power_reference.get('year')!=2025):
            raise ValueError('해당 발전소의 같은 연도 배출량과 발전량을 확인해 주세요.')
        rate=power_reference.get('generation_g_kwh')
        if type(rate) not in (int,float) or not isfinite(rate) or rate<0:
            raise ValueError('발전단 NOx 대용값의 수치와 단위를 확인해 주세요.')
        power=power_reference.copy()
        loss_pct = LOSS_2025['percent'] if loss_pct is None else loss_pct
        grid = rate/(1-loss_pct/100)
    use_road_ref = 'common_nox' not in fields and not {'full_nox','priority_nox'}<=fields.keys()
    basis = CAPSS_ROWS.get(fields.get('road_reference')) if use_road_ref else None
    speed = fields.get('speed')
    reference_factor = basis[3]*speed**basis[4] if basis and speed is not None else None
    common = fields.get('common_nox',reference_factor)
    electricity = fields.get('electricity')
    lost = fields.get('lost_trips')
    restored = fields.get('restored_pct')
    tonnes = fields.get('trip_tonnes')
    arms = {}
    for key in ARMS:
        count = fields.get(key+'_count')
        km = fields.get(key+'_km')
        factor = fields.get(key+'_nox',common)
        operating = count*days if None not in (count,days) else None
        distance = operating*km if None not in (operating,km) else None
        direct = distance*factor/1_000 if None not in (distance,factor) else None
        kwh = distance*electricity if None not in (distance,electricity) else None
        upstream = kwh*grid/1_000 if None not in (kwh,grid) else None
        net = direct-upstream if None not in (direct,upstream) else None
        gross_loss = operating*lost if None not in (operating,lost) else None
        unserved = gross_loss*(1-restored/100) if None not in (gross_loss,restored) else None
        lost_tonnes = unserved*tonnes if None not in (unserved,tonnes) else None
        arms[key] = dict(count=count,km=km,factor=factor,operating=operating,distance=distance,direct=direct,
                         kwh=kwh,upstream=upstream,net=net,gross_loss=gross_loss,unserved=unserved,lost_tonnes=lost_tonnes)
    if None not in (arms['full']['direct'],arms['priority']['direct']):
        first,second = arms['full']['direct'],arms['priority']['direct']
        if second>first and not isclose(first,second) or full_count==priority_count and not isclose(first,second):
            raise ValueError('장거리 부분집합의 직접 배출과 전체 차량군의 직접 배출이 일치하는 범위인지 확인해 주세요.')
    road = dict(zip(('category','scc','table','coefficient','exponent'),basis,strict=True)) if basis else None
    return dict(arms=arms, power=power, grid=grid, loss_pct=loss_pct, road=road, reference_factor=reference_factor)


def next_input(fields,work):
    view = fields['view']
    if view=='evidence':
        return (), '', []
    if view=='logistics' and 'lost_trips' not in fields:
        return ('lost_trips',), '충전 대기로 전환 차량 한 대가 하루에 몇 회 덜 운행하나요?', []
    if view=='logistics' and {'full_count','priority_count'}.isdisjoint(fields):
        return ('full_count','priority_count'), '각 안에서 실제로 전환할 차량은 몇 대인가요? 비교할 안이 하나라면 그 안의 대수만 알려주세요.', []
    if view!='logistics' and (keys:=tuple(key for key in ('full_count','priority_count') if key not in fields)):
        return keys, '전체 전환안과 장거리 우선안에서 실제로 전환할 대수를 알려주세요.', []
    if 'days' not in fields:
        return ('days',), '전환 차량이 1년에 실제로 며칠 운행하나요?', []
    if view=='logistics':
        if fields.get('wants_tonnes') and 'restored_pct' not in fields:
            return ('restored_pct',), '다른 차량이나 시간대로 보충하는 운행은 몇 %인가요? 보충하지 않는 시나리오는 0%로 입력할 수 있습니다.', []
        if fields.get('wants_tonnes') and 'trip_tonnes' not in fields:
            return ('trip_tonnes',), '보충하지 못한 운행 1회당 평균 몇 톤을 운송하나요?', []
        return (), '', []
    if keys:=tuple(key for key in ('full_km','priority_km') if key not in fields):
        return keys, '같은 운행일 기준에서 전체 차량과 장거리 우선군 각각의 대당 평균 주행거리를 알려주세요.', []
    if keys:=tuple(key+'_nox' for key,row in work['arms'].items() if row['factor'] is None):
        if fields.get('road_reference') and 'speed' not in fields:
            return ('speed',), '선택한 2015년 이후 경유 차종에 적용할 운행 평균차속을 km/h로 알려주세요.', []
        return keys, '경유 차량의 NOx 계수(g/km)를 알려주세요. 두 군의 차종·연식이 같다면 공개 참고식을 선택할 수 있습니다.', [
            ROAD_CHOICE.format(category=row[0]) for row in CAPSS_ROWS.values()]
    if view=='emissions' and 'electricity' not in fields:
        return ('electricity',), '충전기 입력에서 실제로 소비하는 주행 1km당 전력량(kWh/km)을 알려주세요.', []
    if view=='emissions' and work['grid'] is None:
        if 'generation' in fields:
            return ('delivery_loss',), '입력한 발전단 계수를 소비단으로 환산할 송배전 손실률은 몇 %인가요?', []
        return ('grid',), '충전 소비단 전력의 NOx 계수(g/kWh)를 알려주세요. 공표 발전 실적을 대용값으로 비교할 수도 있습니다.', [
            GRID_CHOICE.format(plant=plant) for plant in PORT_CHOICES]
    return (), '', []
