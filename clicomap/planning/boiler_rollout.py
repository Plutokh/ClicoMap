"""Evaluate household boiler support from appropriation through installation and payment."""

from decimal import Decimal


KIND = 'boiler_rollout'
STAGES = ('applied', 'eligible', 'installed', 'paid')
FIELDS = {
    'region_name': ('대상 지역',''), 'target': ('지원 대상 가구','가구'),
    'applied': ('실제 신청 가구','가구'), 'eligible': ('적격 확인 가구','가구'),
    'installed': ('실제 설치 완료 가구','가구'), 'paid': ('실제 지급 가구','가구'),
    'as_of': ('같은 사업의 집계 기준일',''), 'program_year': ('사업 연도','년'),
    'base_share': ('기준 신청률','%'), 'after_share': ('변경 후 신청률','%'),
    'city_budget_krw': ('시비 한도','원'), 'public_budget_krw': ('전체 공공지원 예산','원'),
    'prior_project_budget_krw': ('전체 사업비 한도','원'),
    'city_unit_krw': ('가구당 시비 부담액','원'), 'total_unit_krw': ('가구당 전체 공공지원금','원'),
    'install_price': ('가구당 설치비','원'), 'base_copay': ('기준 자부담','원'),
    'after_copay': ('변경 후 자부담','원'), 'payer': ('자부담 감소분의 부담 주체',''),
}


def _financial_limit(fields, city_rate, total_rate):
    ceilings = {}
    for key, rate in (('city', city_rate), ('public', total_rate)):
        if rate and (budget := fields.get(key+'_budget_krw')) is not None:
            ceilings[key] = budget//rate
    if (cap := fields.get('notice_cap')) is not None:
        ceilings['notice'] = cap
    return ceilings


def _limit(target, applications, caps):
    bounds = [value for value in caps.values()]
    if target is not None:
        bounds.append(target)
    if applications is not None:
        bounds.append(applications)
    return min(bounds) if caps else None


def _apply_rate(count, rate):
    return int(count*Decimal(str(rate))/100) if count is not None and rate is not None else None


def assess(fields):
    target = fields.get('target')
    counts = {key:fields[key] for key in STAGES if key in fields}
    supplied = [n for n in (target, *(counts.get(key) for key in STAGES)) if n is not None]
    if supplied != sorted(supplied,reverse=True):
        raise ValueError('같은 사업과 기준일의 대상 ≥ 신청 ≥ 적격 ≥ 설치 완료 ≥ 지급 순으로 가구 수를 확인해 주세요.')
    distinct = 'as_of' in fields
    city_unit, total_unit = (fields.get(key) for key in ('city_unit_krw','total_unit_krw'))
    if city_unit is not None and total_unit is not None and city_unit > total_unit:
        raise ValueError('시비 부담이 전체 공공지원금을 넘습니다. 재원별 가구당 지급액을 확인해 주세요.')
    if (price := fields.get('install_price')) is not None and total_unit is not None and total_unit > price:
        if fields.get('public_rate_cap') and (city_unit is None or city_unit == total_unit):
            city_unit = price if city_unit is not None else None
            total_unit = price
        else:
            raise ValueError('가구당 지급액이 설치비를 넘습니다. 실제 공공지원금 또는 적용 상한과 재원별 부담액을 확인해 주세요.')
    base_copay = fields.get('base_copay')
    if price is not None and total_unit is not None:
        residual = price-total_unit
        if base_copay is not None and base_copay != residual:
            raise ValueError('입력한 설치비, 전체 지원금, 자부담 합계가 일치하는지 확인해 주세요.')
        base_copay = residual
    after_copay = fields.get('after_copay')
    if base_copay is not None and after_copay is not None and after_copay > base_copay:
        raise ValueError('자부담 감소 후 금액이 기준보다 큽니다. 두 금액을 확인해 주세요.')
    payer = fields.get('payer')
    delta = base_copay-after_copay if base_copay is not None and after_copay is not None else None
    caps = _financial_limit(fields,city_unit,total_unit)
    missing_money = [key for budget,key,rate in (('city_budget_krw','city_unit_krw',city_unit),
                     ('public_budget_krw','total_unit_krw',total_unit)) if budget in fields and rate is None]
    projected, projected_after = (_apply_rate(target,fields.get(key)) for key in ('base_share','after_share'))
    applicants = counts.get('applied') if distinct else None
    eligible = counts.get('eligible') if distinct else None
    demand = next((count for count in (eligible,applicants,projected) if count is not None),None)
    upper = _limit(target,demand,caps) if not missing_money else None
    after_caps = None
    if delta is not None and (payer or delta==0) and caps and not missing_money:
        city_after = city_unit+delta if payer=='city' and city_unit is not None else city_unit
        total_after = total_unit+delta if payer=='city' and total_unit is not None else total_unit
        after_caps = _financial_limit(fields,city_after,total_after)
    alternative = _limit(target,projected_after,after_caps) if after_caps else None
    cases = []
    for rate in fields.get('application_cases',()):
        requests = _apply_rate(target,rate)
        maximum = _limit(target,requests,caps) if not missing_money and requests is not None else None
        cases.append(dict(rate=rate,requests=requests,upper=maximum,
                          public_spend=maximum*total_unit if maximum is not None and total_unit is not None else None,
                          city_spend=maximum*city_unit if maximum is not None and city_unit is not None else None))
    return dict(caps=caps, upper=upper, target=target, counts=counts if distinct else {},
                projected=projected, projected_after=projected_after, demand=demand,
                base_copay=base_copay, after_copay=after_copay, delta=delta, alternative=alternative,
                after_caps=after_caps or {}, city_unit=city_unit, total_unit=total_unit,missing_money=missing_money,cases=cases)
