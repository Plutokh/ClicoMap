"""Paired road-cleaning trial accounting, winter capacity, and follow-up observations."""

from math import fsum, isfinite


PLANS = {'a':'흡입안','b':'병행안'}
EVENT = {
    **{f'{plan}_{key}':(label+' '+name,unit) for plan,label in PLANS.items() for key,name,unit in (
        ('cost','운영비','원'),('mass','직접 재비산 PM10 감축','kg'),
        ('rain','강우 후 경과','시간'),('extra','자체 PM10 배출','kg'))},
}
WINTER = {
    'planned':('계획 물청소일','일'), 'blocked':('결빙 물청소 중지일','일'),
    'dry':('중지일 중 흡입 가능한 노면일','일'), 'available':('중지일 중 대체 배차 가능일','일'),
    'overlap':('흡입 가능·배차 동시 충족일','일'),
}
MONITOR = {
    **{f'{site}_{when}':(label+' '+time,'') for site,label in (('treated','청소구간'),('control','대조구간'))
       for when,time in (('pre','청소 전'),('now','청소 직후'),('later','지연 관측'))},
}
UNITS = {'air':'µg/m³','surface':'g/m²'}
WATER = {'wash_km':('물청소 실제 작업거리','km'), 'wash_price':('용수 공급 단가','원/톤')}
WATER_RATE = (1.5,2)
WATER_CHOICE = '서울시 2016년 매뉴얼 용수 참고량 적용'
WATER_PRICE_CHOICE = '2023년 이후 서울시 일반용 상수도 참고 단가 적용'
WATER_PRICE_KRW_M3 = 1270
WATER_PRICE_BASIS = '서울시 일반용 상수도 사용요율 · 물 1톤 ≈ 1m³ 환산 가정'
WATER_PRICE_LIMIT = ('2023년 이후 서울시 일반용 유료 상수도를 가정한 사용료입니다. '
                     '기본료·물이용부담금·하수도요금·운반비는 별도입니다. 현장 급수원과 정산을 확인해야 합니다.')
COMMON_SCOPE = '같은 노선·거리·작업 범위의 비교쌍'
MATCHED = '같은 입경·측정법·시각 기준의 비교 관측'
SOURCES = {
    'winter':dict(title='서울시 2016년 도로분진청소 작업매뉴얼 · 11쪽 동절기 작업',
                  url='https://opengov.seoul.go.kr/og/com/download.php?dtype=basic&nid=7844568&rid=F0000047125208&uri=%2Ffiles%2Fdcdata%2F100035%2F20160309%2FF0000047125208.pdf'),
    'study':dict(title='환경부·한국환경공단 제3차 계절관리제 · 붙임 2, 종료 30~60분 후 측정',
                 url='https://www.me.go.kr/home/web/board/read.do?boardCategoryId=&boardId=1520540&boardMasterId=1&menuId=286'),
    'keco':dict(title='한국환경공단 도로 재비산먼지 · 이동측정 타이어 평균 − 배경',
                url='https://www.keco.or.kr/web/lay1/S1T166C1022/contents.do'),
    'seoul':dict(title='서울시 2023년 도로청소 종합계획 · 자치구 노선 계획 및 GPS 작업거리',
                 url='https://opengov.seoul.go.kr/og/com/download.php?dtype=basic&fid=198746&nid=28151511&uri=%2Fsites%2Fdefault%2Ffiles%2Fpublic_new%2F202303%2F198746.pdf'),
    'jungnang':dict(title='중랑구의회 제265회 · 2024년 예산안에 보고한 당시 살수차 운행 노선·용수비',
                    url='https://council.jungnang.go.kr/viewer/minutes.do?uid=6208'),
}
SOURCES['water'] = dict(title='서울시 2016년 도로분진청소 작업매뉴얼 · 9쪽 작업거리당 용수 참고량',url=SOURCES['winter']['url'])
SOURCES['water_tariff'] = dict(title='서울시 물가정보 · 2023년부터 일반용 상수도 사용요금',
                              url='https://sftc.seoul.go.kr/seoul/mulga/main/contents.do?menuNo=200013')


def uses_seoul_water_tariff(fields):
    return (fields.get('water_reference') is True and fields.get('water_price_reference') is True
            and fields.get('wash_price') is None and seoul_water_scope(fields))


def seoul_water_scope(fields):
    return str(fields.get('place',{}).get('code','')).startswith('11')


def _number(value,label,*,minimum=0,maximum=1e10,integer=False):
    if (type(value) not in (int,float) or not isfinite(value) or not minimum<=value<=maximum
            or integer and int(value)!=value):
        raise ValueError(f'{label}의 값과 단위를 확인해 주세요.')
    return value


def _comparison(fields):
    threshold = fields.get('rain_hours')
    if threshold is not None:
        _number(threshold,'강우 직후 제외시간',maximum=8760)
    exclude = fields.get('exclude_rain')
    events = fields.get('events',{})
    if len(events)>50:
        raise ValueError('한 번에 비교할 쌍은 50개 이하로 나눠 주세요.')
    used, wet, unknown = [], [], []
    for event,values in events.items():
        for key,value in values.items():
            label,unit = EVENT[key]
            _number(value,label,minimum=-1e7 if key.endswith('_mass') else 0,maximum=8760 if unit=='시간' else 1e10)
        rain = [values.get(f'{plan}_rain') for plan in PLANS]
        if not exclude:
            used.append(event)
        elif threshold is None:
            unknown.append(event)
        elif any(value is not None and value<threshold for value in rain):
            wet.append(event)
        elif None in rain:
            unknown.append(event)
        else:
            used.append(event)

    keys = {kind:tuple(f'{plan}_{kind}' for plan in PLANS) for kind in ('cost','mass','extra')}
    costs = [event for event in used if set(keys['cost'])<=events[event].keys()] if fields.get('scope') else []
    mass = [event for event in used if set(keys['mass'])<=events[event].keys()] if fields.get('scope') else []
    net = [event for event in mass if set(keys['extra'])<=events[event].keys()] if fields.get('net') else []
    result = dict(included=used,excluded=wet,unconfirmed=unknown,cost_pairs=costs,mass_pairs=mass,net_pairs=net)
    if costs:
        result['costs'] = {plan:fsum(events[e][f'{plan}_cost'] for e in costs) for plan in PLANS}
        result['cost_gap'] = result['costs']['b']-result['costs']['a']
    if mass:
        result['gross'] = {plan:fsum(events[e][f'{plan}_mass'] for e in mass) for plan in PLANS}
        result['gross_gap'] = result['gross']['b']-result['gross']['a']
    if net:
        result['net_components'] = {plan:{kind:fsum(events[e][f'{plan}_{kind}'] for e in net) for kind in ('mass','extra')}
                                    for plan in PLANS}
        result['net'] = {plan:part['mass']-part['extra'] for plan,part in result['net_components'].items()}
        result['net_gap'] = result['net']['b']-result['net']['a']
    if fields.get('water_reference'):
        for key,(label,_) in WATER.items():
            if key in fields:
                _number(fields[key],label)
        if 'wash_km' in fields:
            result['water_volume'] = [fields['wash_km']*rate for rate in WATER_RATE]
            price = WATER_PRICE_KRW_M3 if uses_seoul_water_tariff(fields) else fields.get('wash_price')
            if price is not None:
                result['water_cost'] = [quantity*price for quantity in result['water_volume']]
    return result


def _winter(fields):
    for key,(label,_) in WINTER.items():
        if key in fields:
            _number(fields[key],label,maximum=366,integer=True)
    planned,blocked,dry,available,matched = (fields.get(key) for key in WINTER)
    if planned is not None and blocked is not None and blocked>planned:
        raise ValueError('결빙 중지일은 같은 계획 물청소일에 포함되는 날짜만 세어 주세요.')
    result = {}
    if blocked is None:
        return result
    result['blocked'] = blocked
    if planned is not None:
        result['water'] = planned-blocked
    if any(value is not None and value>blocked for value in (dry,available,matched)):
        raise ValueError('흡입 가능일과 배차 가능일은 같은 결빙 중지일 안에서만 세어 주세요.')
    low = max(0,dry+available-blocked) if None not in (dry,available) else 0
    high = min(value for value in (dry,available,blocked) if value is not None)
    if matched is not None and not low<=matched<=high:
        raise ValueError('동시 충족일이 흡입 가능일·배차 가능일의 교집합과 맞지 않습니다.')
    if matched is not None or low==high:
        result['substitute'] = matched if matched is not None else low
        result['uncovered'] = blocked-result['substitute']
    elif dry is not None or available is not None:
        result['low'],result['high'] = low,high
    return result


def _monitor(fields):
    dimension = fields.get('measure')
    if dimension not in (None,*UNITS):
        raise ValueError('이동측정 재비산 PM10 농도 또는 노면 침적 PM10 면적당 질량을 선택해 주세요.')
    if 'late_hours' in fields:
        _number(fields['late_hours'],'지연 관측 시간',minimum=0.01,maximum=168)
    for key,(label,_) in MONITOR.items():
        if key in fields:
            _number(fields[key],label,minimum=-100_000 if dimension=='air' else 0,maximum=100_000)
    if not (dimension and fields.get('matched')):
        return {}
    result = {}
    for when in ('now','later'):
        if when=='later' and 'late_hours' not in fields:
            continue
        treated = (fields.get('treated_pre'),fields.get(f'treated_{when}'))
        control = (fields.get('control_pre'),fields.get(f'control_{when}'))
        if None not in treated:
            result[when] = {'treated_delta':treated[0]-treated[1]}
            if None not in control:
                result[when].update(control_delta=control[0]-control[1],adjusted=(treated[0]-treated[1])-(control[0]-control[1]))
    if {'now','later'}<=result.keys() and all('adjusted' in p for p in result.values()):
        result['adjusted_drop'] = result['now']['adjusted']-result['later']['adjusted']
    return result


def assess(fields):
    return {'compare':_comparison,'winter':_winter,'monitor':_monitor}[fields['mode']](fields)


def missing(fields,work):
    mode = fields['mode']
    if mode=='compare':
        if fields.get('water_reference'):
            if 'wash_km' not in fields:
                return ('wash_km',),'물청소를 실제 수행할 작업거리만 km로 알려주세요. 흡입 청소와 공차 이동은 빼 주세요.'
            if 'wash_price' not in fields and not uses_seoul_water_tariff(fields):
                if seoul_water_scope(fields):
                    return ('wash_price',),'현장 단가를 원/톤으로 알려주세요. 서울시의 일반용 유료 상수도를 쓰는 안이면 공개 단가를 적용할 수 있습니다.'
                return ('wash_price',),'용수 구매분만 비용으로 보려면 현장 적용 단가를 원/톤으로 알려주세요.'
            if not fields.get('events'):
                return (),''
        if fields.get('exclude_rain') and fields.get('rain_hours') is None:
            return ('rain_hours',),'비가 그치고 몇 시간 미만인 비교쌍을 제외할까요? 두 안 중 한쪽이라도 해당하면 그 쌍을 뺍니다.'
        if not fields.get('scope') and fields.get('events'):
            return ('scope',),'두 안을 각각 같은 노선·거리·작업 범위에서 비교한 짝인가요?'
        if not fields.get('events'):
            return ('events',),'비교쌍별로 두 안의 운영비와 직접 재비산 PM10 감축량을 알려주세요. 비용만 있으면 비용부터 비교할 수 있습니다.'
        if work['unconfirmed']:
            return ('events',),'강우 경과가 확인되지 않은 쌍은 따로 뒀습니다. 해당 쌍 번호와 두 안의 강우 후 경과시간을 알려주세요.'
        if fields.get('net') and not work['net_pairs'] and work['included']:
            return ('events',),'같은 비교쌍의 두 안에서 직접 재비산 PM10 감축량과 청소 차량 자체 PM10 배출 총량을 각각 kg으로 알려주세요.'
        if not work['mass_pairs'] and work['included']:
            return ('events',),'두 안의 같은 비교쌍에서 직접 재비산 PM10 감축량을 각각 kg으로 알려주세요. 농도 자료가 있다면 별도 전후 비교가 가능합니다.'
        if not work['cost_pairs'] and work['included'] and not fields.get('net'):
            return ('events',),'두 안의 같은 비교쌍에서 운영비를 각각 원 단위로 알려주세요.'
    elif mode=='winter':
        for key in ('blocked','dry','available'):
            if key not in fields and 'substitute' not in work:
                label,_ = WINTER[key]
                return (key,),f'{label}은 며칠인가요? 흡입 가능일과 배차 가능일은 결빙 중지일 안에서만 세어 주세요.'
        if 'low' in work and 'high' in work:
            return ('overlap',),'중지일 중 노면이 흡입 가능하고 대체 배차도 가능한 같은 날짜가 며칠인가요?'
    else:
        if 'measure' not in fields:
            return ('measure',),'보유 자료는 이동측정 재비산 PM10 농도(µg/m³)인가요, 노면에 쌓인 PM10 질량(g/m²)인가요?'
        for key in ('treated_pre','treated_now','treated_later','late_hours'):
            if key not in fields:
                label = MONITOR.get(key,('지연 관측 시간',''))[0]
                return (key,),f'{label}을 알려주세요.'
        if not fields.get('matched'):
            return ('matched',),'청소 전·직후·지연 자료의 입경, 측정법, 시각 기준이 비교 가능한가요?'
    return (),''
