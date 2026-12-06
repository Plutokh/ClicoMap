"""Compare electric delivery motorcycle grants, rental and comparable activity."""

from math import isclose, isfinite


NOTICE = dict(title='대구광역시 제2026-319호 전기이륜차 보급 1차 공고',
              url='https://www.daegu.go.kr/index.do?menu_id=00940170&menu_link=/front/daeguSidoGosi/daeguSidoGosiView.do?gosi_gbn%3DA&sno=45351')
MODEL_LIST = dict(title='무공해차 통합누리집 · 지자체 차종·모델별 보조금',
                  url='https://ev.or.kr/nportal/buySupprt/initPsLocalCarPirceAction.do')
CAPSS = dict(title='국가미세먼지정보센터 배출량 산정편람 Ⅶ 표 1-11',
             url='https://capss.air.go.kr/article/view.do?articleId=491&boardId=8&currentPageNo=1&menuId=49')
STATION = dict(title='2026 전기이륜차 배터리교환형 충전시설 설치 보조사업 지침',
               url='https://ev.or.kr/nportal/board/generalView.do?ARTC_ID=23601&boardType=guide&curPage=1&searchValue=')
COUNTS = dict(title='국토교통부 · 이륜자동차 신고 현황 통계',
              url='https://stat.molit.go.kr/portal/cate/statMetaView.do?hFormId=1242&hRsId=58&hSelectId=1242&sStyle=')
DAEGU_PLAN = {'annual':694,'first':415,'second':279}
CAPS = {'light':('경형',1_400_000,980_000), 'small':('소형',2_300_000,1_600_000)}
CAP_CHOICE = '대구 1차 공고 {} 일반형·공유형 지원 상한으로 비교'
ENGINE_CLASSES = ('50cc 미만','50cc 이상 100cc 미만','100cc 이상 260cc 미만','260cc 이상')
CAPSS_ERAS = {
    '2008~2017년': {'NOx':(.016,.117,.117,.157),'VOC':(.189,.114,.114,.085),'CO':(3.289,1.522,1.522,.812)},
    '2018년 이후': {'NOx':(.016,.040,.030,.037),'VOC':(.189,.098,.101,.084),'CO':(3.289,.495,.501,.611)},
}
CAPSS_CHOICE = '기존 휘발유 이륜차 CAPSS {} · {} 적용'
CAPSS_CHOICES = {f'{era[:4]}_{idx}':CAPSS_CHOICE.format(era,size) for era in CAPSS_ERAS for idx,size in enumerate(ENGINE_CLASSES)}
SPECS = {
    'count':('전환 대수','대',100_000), 'years':('공통 평가 기간','년',30),
    'grant_a':('구매안 대당 공공 구매 보조금','원',10**8), 'grant_b':('구독안 대당 공공 구매 보조금','원',10**8),
    'rent':('연간 대당 배터리 구독료','원/대·년',10**8), 'rent_pct':('예상 대비 구독료','%',200),
    'private_pct':('구독료 업체 부담률','%',100),
    'registered':('업체 등록 대수','대',100_000), 'dispatched':('하루 실제 배달 투입','대',100_000),
    'fleet_km':('예상 연간 대체 주행거리 합계','km/년',10**9), 'distance_pct':('예상 대비 연간 주행거리','%',200),
    'factor':('기존 이륜차 배기관 배출계수','g/km',1_000),
    'fuel':('기존 차량 연간 연료비 합계','원/년',10**10), 'electricity':('전환 차량 연간 충전비 합계','원/년',10**10),
    'replacement':('평가 기간 별도 배터리 교체비 합계','원',10**10),
}
PAYERS = {'operator':'업체', 'government':'지자체', 'provider':'배터리 공급사', 'rider':'라이더'}
PAYMENT_KEYS = {'fuel_payer':'기존 연료비', 'electricity_payer':'전환 후 충전비', 'replacement_payer':'별도 배터리 교체비'}
EQUAL_GRANT = '두 안의 대당 구매 보조금은 같음'
EXTRA_INCLUDED = '배터리 교체비는 구독 계약에 포함'
RENT_SPLIT = '구독료의 업체 부담 외 나머지는 지자체가 전액 부담'
STABLE_ACTIVITY = '업체 등록과 하루 투입은 같은 업체·차량군 기준'
SPECIES = ('NOx','PM2.5','PM10','VOC','CO')
ELECTRIC = '전기 이륜차로 전환'
DIRECT_FACTORS = {species: 'factor_'+species.lower().replace('.','')
                  for species in (*SPECIES,'SOx','NH3','BC','TSP')}
DIRECT_SPECS = {
    'replacement_km':('연간 실제 대체 주행거리 합계','km/년',10**9),
    'per_vehicle_km':('대당 연간 실제 대체 주행거리','km/년',10**6),
    **{key:(f'기존 이륜차 {species} 배출계수','g/km',1_000) for species,key in DIRECT_FACTORS.items()},
}


def daegu(place):
    return str(place or '').startswith('대구')


def reference_factor(profile,species):
    if profile not in CAPSS_CHOICES or species not in SPECIES:
        return None
    if species in ('PM2.5','PM10'):
        return .00276 if species=='PM2.5' else .003
    year, size = profile.split('_')
    return next(rows[species][int(size)] for era,rows in CAPSS_ERAS.items() if era.startswith(year))


def assess(fields):
    for key,(label,unit,limit) in (SPECS | DIRECT_SPECS).items():
        if key not in fields:
            continue
        lower = 1 if key in ('count','years','registered') else 0
        x = fields[key]
        if (type(x) not in (int,float) or not isfinite(x) or not lower<=x<=limit
                or unit in ('대','년','원','원/년','원/대·년') and int(x)!=x):
            raise ValueError(f'{label}은 {lower:,}~{limit:,} {unit} 범위로 알려주세요.')
    if fields.get('species') is not None and fields['species'] not in SPECIES:
        raise ValueError('지원하는 배기관 배출 물질을 선택해 주세요.')
    if fields.get('aligned') and {'registered','dispatched'}<=fields.keys() and fields['registered']<fields['dispatched']:
        raise ValueError('같은 차량군의 실제 투입 대수가 업체 등록 대수를 넘습니다. 배달에 투입된 외부 차량이 포함됐는지 확인해 주세요.')
    if fields.get('included') and (fields.get('replacement',0)>0 or fields.get('replacement_payer')):
        raise ValueError('구독에 포함된 교체비와 구독료 밖에서 지급하는 교체비를 구분해 주세요.')
    cap = CAPS.get(fields.get('cap'))
    if cap and not daegu(fields.get('place')):
        raise ValueError('대구시 1차 공고 상한을 적용하려면 대상 지역을 대구로 확인해 주세요.')
    if fields.get('capss') is not None and fields['capss'] not in CAPSS_CHOICES:
        raise ValueError('CAPSS 배출계수의 실적용연식과 배기량 구간을 확인해 주세요.')

    count,years = fields.get('count'),fields.get('years')
    grant_a = fields.get('grant_a',cap[1] if cap else None)
    grant_b = fields.get('grant_b',grant_a if fields.get('equal_grant') else cap[2] if cap else None)
    purchase_a = count*grant_a if None not in (count,grant_a) else None
    purchase_b = count*grant_b if None not in (count,grant_b) else None
    rent = fields.get('rent')
    effective_rent = rent*fields.get('rent_pct',100)/100 if rent is not None else None
    total_rent = count*years*effective_rent if None not in (count,years,effective_rent) else None
    private_pct = fields.get('private_pct')
    operator_rent = total_rent*private_pct/100 if None not in (total_rent,private_pct) else None
    unassigned_rent = total_rent-operator_rent if operator_rent is not None else None
    public_rent = unassigned_rent if fields.get('city_balance') or unassigned_rent==0 else None
    public_total_b = purchase_b+public_rent if None not in (purchase_b,public_rent) else None
    public_gap = public_total_b-purchase_a if None not in (public_total_b,purchase_a) else None

    base_km = fields.get('fleet_km')
    distance_pct = fields.get('distance_pct')
    actual_km = base_km*distance_pct/100 if None not in (base_km,distance_pct) else None
    reference = reference_factor(fields.get('capss'),fields.get('species'))
    from_reference = 'factor' not in fields and reference is not None
    factor = fields.get('factor',reference) if fields.get('species') else None
    base_effect = base_km*factor/1000 if None not in (base_km,factor) else None
    actual_effect = actual_km*factor/1000 if None not in (actual_km,factor) else None
    usage = fields['dispatched']/fields['registered']*100 if fields.get('aligned') and {'registered','dispatched'}<=fields.keys() else None

    obligations = []
    for key,payer_key in (('fuel','fuel_payer'),('electricity','electricity_payer'),('replacement','replacement_payer')):
        amount = fields.get(key)
        payer = fields.get(payer_key)
        if key=='replacement' and fields.get('included'):
            obligations.append(dict(key='included',amount=0,payer='구독 계약에 포함'))
        elif amount is not None or payer:
            total = (amount*years if None not in (amount,years) else None) if key!='replacement' else amount
            obligations.append(dict(key=key,amount=total,payer=PAYERS.get(payer)))
    work = dict(grant_a=grant_a,grant_b=grant_b,purchase_a=purchase_a,purchase_b=purchase_b,total_rent=total_rent,effective_rent=effective_rent,
                operator_rent=operator_rent,unassigned_rent=unassigned_rent,public_rent=public_rent,public_total_b=public_total_b,
                public_gap=public_gap,actual_km=actual_km,base_effect=base_effect,actual_effect=actual_effect,usage=usage,
                factor=factor,factor_reference=from_reference,
                obligations=obligations)
    if fields['view']=='direct':
        work.update(_direct(fields))
    return work


def _direct(fields):
    pollutants = fields.get('pollutants',[])
    if not isinstance(pollutants,list) or any(species not in DIRECT_FACTORS for species in pollutants):
        raise ValueError('배기관에서 비교할 물질을 확인해 주세요.')
    annual = fields.get('replacement_km')
    per_vehicle = fields.get('per_vehicle_km')
    count = fields.get('count')
    if None not in (annual,per_vehicle,count) and not isclose(annual,per_vehicle*count,abs_tol=.001):
        raise ValueError('연간 대체 주행거리 합계와 전환 대수 × 대당 연간 대체 주행거리가 다릅니다. 적용할 거리 기준을 하나로 알려주세요.')
    from_count = annual is None and None not in (per_vehicle,count)
    if from_count:
        annual = per_vehicle*count
    rows = []
    for species in dict.fromkeys(pollutants):
        key = DIRECT_FACTORS[species]
        reference = reference_factor(fields.get('capss'),species)
        factor = fields.get(key,reference)
        amount = annual*factor/1000 if fields.get('electric') is True and None not in (annual,factor) else None
        rows.append(dict(species=species,key=key,factor=factor,reference=key not in fields and factor is not None,amount=amount))
    return dict(direct_emissions=rows,direct_km=annual,direct_km_from_count=from_count)


def next_input(fields, work):
    view = fields['view']
    if view=='direct':
        if fields.get('electric') is not True:
            return ('electric',),'전환 후 차량은 전기 이륜차인가요? 배기관 감축 계산에 필요한 조건입니다.',[ELECTRIC]
        distance_key = 'count' if 'per_vehicle_km' in fields else 'replacement_km'
        keys = () if work['direct_km'] is not None else (distance_key,)
        keys += tuple(row['key'] for row in work['direct_emissions'] if row['factor'] is None)
        keys += () if fields.get('pollutants') else ('pollutants',)
        if not keys:
            return (), '', []
        labels = {**{key: spec[0] for key,spec in (SPECS | DIRECT_SPECS).items()},'pollutants':'대상 배출 물질'}
        needs_reference = any(row['species'] in SPECIES and row['factor'] is None for row in work['direct_emissions'])
        choices = list(CAPSS_CHOICES.values()) if not fields.get('capss') and needs_reference else []
        return keys,f"지금 계산에 필요한 값은 {', '.join(labels[key] for key in keys)}입니다.",choices
    if view=='effect':
        if 'distance_pct' not in fields:
            return ('distance_pct',),'예상한 주행거리의 몇 %를 실제로 대체할지 알려주세요.',[]
        keys = tuple(key for key in ('fleet_km','species') if key not in fields)
        if work['factor'] is None and not fields.get('capss') and 'factor' not in fields:
            keys += ('factor',)
        choices = [CAPSS_CHOICES[key] for key in ('2008_2','2018_2')] if 'factor' in keys else []
        labels = ', '.join(SPECS[key][0] if key in SPECS else '대상 배출 물질' for key in keys)
        return (keys,f'절대 감축량 계산에 필요한 값은 {labels}입니다.',choices) if keys else ((),'',[])
    if view=='activity':
        keys = tuple(key for key in ('registered','dispatched') if key not in fields)
        if keys:
            return keys,'같은 업체의 등록 대수와 집계일에 배달에 실제 투입된 대수를 각각 알려주세요.',[]
        if not fields.get('aligned'):
            return ('aligned',),'등록과 실제 배달 기록이 같은 업체와 차량군에 해당하나요?',[STABLE_ACTIVITY]
        return (), '', []
    if view=='payers':
        keys = tuple(key for key in PAYMENT_KEYS if key not in fields and not (key=='replacement_payer' and fields.get('included'))
                     and (key!='electricity_payer' or 'electricity' in fields))
        if keys:
            labels = ', '.join(PAYMENT_KEYS[key] for key in keys)
            return keys,f'실제 계약의 부담 주체를 알려주세요. 확인 항목은 {labels}입니다.',[EXTRA_INCLUDED] if 'replacement_payer' in keys else []
        return (), '', []
    if missing:=tuple(key for key in ('count','grant_a','grant_b') if key not in fields and work.get(key) is None):
        choices = [EQUAL_GRANT]
        if daegu(fields.get('place')):
            choices += [CAP_CHOICE.format(row[0]) for row in CAPS.values()]
        labels = ', '.join(SPECS[key][0] for key in missing)
        return missing,f'공공 구매지원과 배터리 구독지원을 비교하려면 다음 값이 필요합니다. {labels}.',choices
    if missing:=tuple(key for key in ('years','rent','private_pct') if key not in fields):
        labels = ', '.join(SPECS[key][0] for key in missing)
        return missing,f'구독료와 업체 부담 계산에 필요한 값은 {labels}입니다.',[]
    if work['public_rent'] is None:
        return ('city_balance',),'업체 부담을 뺀 구독료 전액을 지자체가 부담하는 조건인가요?',[RENT_SPLIT]
    return (), '', []
