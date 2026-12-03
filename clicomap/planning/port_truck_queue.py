"""Compare direct truck queue emissions over the same observation window."""

from math import isfinite


SPECS = {
    'base_trips': ('기준 방문 건수', '건'),
    'book_trips': ('예약안 방문 건수', '건'),
    'trip_growth': ('방문 건수 증감률', '%'),
    'cargo_growth': ('물동량 증감률', '%'),
    'load_growth': ('방문당 평균 적재량 증감률', '%'),
    'base_wait': ('기준 대기시간', '분'),
    'book_wait': ('예약안 대기시간', '분'),
    'base_idle': ('기준 실제 공회전', '분'),
    'book_idle': ('예약안 실제 공회전', '분'),
    'idle_share': ('정차·엔진 가동 비중', '%'),
    'base_idle_share': ('기준 대기 대비 실제 공회전 비중', '%'),
    'book_idle_share': ('예약안 대기 대비 실제 공회전 비중', '%'),
    'power_off': ('전원공급으로 줄인 전체 방문 평균 공회전', '분'),
    'idle_factor': ('공회전 배출계수', 'g/시간'),
    'divert_count': ('다른 부두 전환 건수', '건'),
    'divert_idle': ('전환 차량당 도착 부두 공회전', '분'),
    'detour_km': ('전환 차량당 추가 도로거리', 'km'),
    'road_factor': ('도로 주행 배출계수', 'g/km'),
    'adjacent_idle': ('잔류 차량당 인근 도로 추가 공회전', '분'),
    'inside_base': ('기준 부두 안 실제 공회전', '분'),
    'inside_book': ('예약안 부두 안 실제 공회전', '분'),
}
COUNTS = {'base_trips', 'book_trips', 'divert_count'}
SPECIES = ('NOx', 'PM2.5', 'PM10', 'CO2', 'CO')
PUBLIC_WAITS = (28.23, 23.93)
IDLE_SHARES = ('base_idle_share','book_idle_share')


def load_based_visits(fields):
    return {'cargo_growth','load_growth'} <= fields.keys() and not {'book_trips','trip_growth'} & fields.keys()


def assess(fields):
    for key, (label, _) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        if not isfinite(value) or value < (-100 if key in ('trip_growth','cargo_growth','load_growth') else 0):
            raise ValueError(f'{label}의 입력 범위를 확인해 주세요.')
        if key=='load_growth' and value<=-100:
            raise ValueError('적재량이 0이면 물동량으로 방문 건수를 환산할 수 없습니다. 방문 건수를 알려주세요.')
        if key in ('idle_share',*IDLE_SHARES) and value > 100:
            raise ValueError(f'{label}은 0~100%입니다.')
        if key in COUNTS and value != int(value):
            raise ValueError(f'{label}은 정수 건수로 알려주세요.')

    source_waits = fields.get('public_wait', False) and not {'base_wait','book_wait'} & fields.keys()
    waits = [fields.get(key, PUBLIC_WAITS[index] if source_waits else None)
             for index, key in enumerate(('base_wait', 'book_wait'))]
    shares = [fields.get(key,fields.get('idle_share')) for key in IDLE_SHARES]
    idle = [fields.get(key,wait*share/100 if share is not None and wait is not None else None)
            for key,wait,share in zip(('base_idle','book_idle'),waits,shares,strict=True)]
    if any(wait is not None and running is not None and running > wait
           for wait, running in zip(waits, idle, strict=True)):
        raise ValueError('실제 공회전 시간은 같은 차량의 전체 대기시간을 넘을 수 없습니다.')
    base_count = fields.get('base_trips')
    growth = fields.get('trip_growth')
    if growth is None and fields.get('cargo_per_visit_same'):
        growth = fields.get('cargo_growth')
    book_count = fields.get('book_trips')
    if base_count is not None and book_count is not None and 'trip_growth' in fields:
        if abs(book_count-base_count*(1+fields['trip_growth']/100)) > 1e-7:
            raise ValueError('방문 증감률과 예약안 방문 건수가 일치하도록 확인해 주세요.')
    if load_based_visits(fields):
        ratio = (1+fields['cargo_growth']/100)/(1+fields['load_growth']/100)
    else:
        ratio = (book_count / base_count if base_count and book_count is not None else
                 1 + growth / 100 if growth is not None else None)
    if book_count is None and base_count is not None and ratio is not None:
        book_count = base_count * ratio

    divert_count = fields.get('divert_count', 0 if fields.get('no_shift') else None)
    extra_idle = fields.get('adjacent_idle', 0 if fields.get('no_shift') else None)
    if book_count is not None and divert_count is not None and divert_count > book_count:
        raise ValueError('전환 건수는 예약안 전체 방문 건수를 넘을 수 없습니다.')
    retained = book_count - divert_count if book_count is not None and divert_count is not None else None
    power_off = fields.get('power_off')
    if power_off is not None and idle[0] is not None and power_off > idle[0]:
        raise ValueError('전원공급으로 줄인 분수는 기준 실제 공회전을 넘을 수 없습니다.')

    def duration(count, minutes):
        if count == 0 or minutes == 0:
            return 0
        return count * minutes / 60 if count is not None and minutes is not None else None

    def mass(hours):
        factor = fields.get('idle_factor')
        if hours == 0:
            return 0
        return hours * factor / 1000 if hours is not None and factor is not None else None

    initial = mass(duration(base_count, idle[0]))
    booked = mass(duration(retained, idle[1]))
    destination = mass(duration(divert_count, fields.get('divert_idle')))
    adjacent = mass(duration(retained, extra_idle))
    km = fields.get('detour_km')
    ef = fields.get('road_factor')
    detour = (0 if divert_count == 0 or km == 0 else divert_count * km * ef / 1000
              if divert_count is not None and km is not None and ef is not None else None)

    origin_saved = initial - booked if initial is not None and booked is not None else None
    shifted = destination + adjacent + detour if all(value is not None for value in (destination, adjacent, detour)) else None
    net = origin_saved - shifted if origin_saved is not None and shifted is not None else None
    inside_saved = combined_net = None
    if fields.get('include_inside') and fields.get('zone') == '부두 밖 원래 대기구간':
        before = mass(duration(base_count, fields.get('inside_base')))
        after = mass(duration(retained, fields.get('inside_book')))
        if before is not None and after is not None:
            inside_saved = before-after
            if net is not None:
                combined_net = net+inside_saved
    power = mass(duration(base_count, power_off))
    wait_change = 1 - waits[1] / waits[0] * ratio if waits[0] and waits[1] is not None and ratio is not None else None
    max_growth = (waits[0] / waits[1] - 1) * 100 if all(waits) else None
    return dict(waits=waits, public_wait=source_waits, idle=idle, base_count=base_count, book_count=book_count, retained=retained,
                ratio=ratio, divert_count=divert_count, extra_idle=extra_idle, initial=initial, booked=booked,
                destination=destination, adjacent=adjacent, detour=detour, origin_saved=origin_saved,
                shifted=shifted, net=net, inside_saved=inside_saved, combined_net=combined_net,
                power=power, wait_change=wait_change, max_growth=max_growth)


def missing(fields, work):
    mode = fields['mode']
    if mode in ('evidence', 'public'):
        return (), ''
    if fields.get('diversion_known') and 'divert_count' not in fields:
        return ('divert_count',), '예약안 방문 중 다른 부두로 돌려보낸 건수는 몇 건인가요?'
    if work['wait_change'] is None and 'cargo_growth' in fields and work['ratio'] is None:
        return ('trip_growth',), '트럭 방문 건수나 차량 한 대당 평균 적재량이 몇 % 바뀌었나요? 적재량이 같다고 가정할 경우 그 조건을 적용할 수 있습니다.'
    if 'load_growth' in fields and 'cargo_growth' not in fields and work['ratio'] is None:
        return ('cargo_growth',), '같은 기간의 전체 물동량이 몇 % 바뀌었나요? 방문당 평균 적재량과 함께 방문 변화율을 계산합니다.'
    if mode == 'growth' and work['wait_change'] is None and None not in work['waits'] and work['ratio'] is None and work['base_count'] is None:
        return ('trip_growth',), '같은 기간의 트럭 방문 건수는 몇 % 바뀌었나요?'
    if work['base_count'] is None:
        return ('base_trips',), '비교할 같은 기간에 기준 부두를 찾은 트럭은 몇 건인가요?'
    if 'species' not in fields:
        return ('species',), '어느 물질의 직접 배출을 볼까요?'
    if work['idle'][0] is None:
        return ('base_idle',), '기준의 차량당 실제 공회전은 몇 분인가요? 대기시간 자료만 있다면 정차·엔진 가동 비중을 명시할 수 있습니다.'
    if work['idle'][1] is None:
        return ('book_idle',), '예약안의 차량당 실제 공회전은 몇 분인가요?'
    if work['book_count'] is None:
        return ('book_trips',), '같은 기간의 예약안 방문은 총 몇 건인가요? 다른 부두로 이동한 건수도 총수에 포함해 주세요.'
    if 'idle_factor' not in fields:
        return ('idle_factor',), f"{fields['species']} 공회전 배출계수를 g/시간으로 알려주세요."
    if work['divert_count'] is None:
        return ('divert_count',), '다른 부두로 전환한 방문은 몇 건인가요? 같은 범위에서 이동·우회가 없다면 그 조건을 확인할 수 있습니다.'
    if work['divert_count'] and work['destination'] is None:
        return ('divert_idle',), '전환 차량은 도착한 부두에서 평균 몇 분 공회전했나요?'
    if work['divert_count'] and work['detour'] is None:
        if 'detour_km' not in fields:
            return ('detour_km',), '전환 차량당 기존 경로 대비 추가 주행거리는 몇 km인가요?'
        return ('road_factor',), '같은 물질의 해당 도로 배출계수를 g/km로 알려주세요.'
    if work['adjacent'] is None:
        return ('adjacent_idle',), '기존 부두에 남은 차량 한 건당 인근 도로로 새로 옮겨간 공회전은 평균 몇 분인가요?'
    if fields.get('include_inside') and fields.get('zone') == '부두 밖 원래 대기구간':
        inside = tuple(key for key in ('inside_base','inside_book') if key not in fields)
        if inside:
            return inside, '부두 안 감소도 계산하려면 부두 밖 대기에 포함되지 않은 실제 공회전 분수를 기준과 예약안으로 알려주세요.'
    if mode == 'compare' and work['power'] is None:
        return ('power_off',), '전원공급으로 실제 엔진을 끈 공회전 분수는 전체 기준 방문당 평균 몇 분인가요? 미사용 차량도 평균에 포함해 주세요.'
    return (), ''
