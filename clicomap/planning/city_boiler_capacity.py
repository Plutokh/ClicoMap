"""Evaluate a municipal contribution against its own budget denominator."""

from copy import deepcopy

from .boiler_program_notices import notice_for
from .documents import fingerprint


VERSION = 'city_boiler_capacity_v1'
# Only notices that explicitly give the city share of the public subsidy.
CITY_SHARE_PCT = {('30000', 2025): 40, ('44270', 2025): 40}
REQUEST_KEYS = {'question', 'region', 'region_name', 'city_budget_krw', 'stated_unit_krw',
                'unit_basis', 'city_share_pct', 'program_year'}


def assess(request):
    from .support_capacity import _integer

    if not isinstance(request,dict) or set(request) != REQUEST_KEYS:
        raise ValueError('시비 지원 물량의 입력 항목을 확인하세요.')
    r = deepcopy(request)
    if any(not isinstance(r[k], str) or not r[k].strip() or len(r[k]) > 4000
           for k in ('region', 'region_name', 'question')):
        raise ValueError('대상 지역과 질문을 확인하세요.')
    city_budget, stated_unit, share, year = (r[key] for key in (
        'city_budget_krw', 'stated_unit_krw', 'city_share_pct', 'program_year'))
    _integer(city_budget, '시비 한도', 1_000_000_000_000)
    _integer(stated_unit, '가구당 지원단가', 1_000_000_000)
    _integer(share, '시비 분담률', 100)
    notice, planned_city_budget = None, None
    basis = r['unit_basis']
    if basis == 'notice':
        share = CITY_SHARE_PCT.get((r['region'],year))
        notice = notice_for(r['region'],year)
        if not notice or not share or stated_unit is not None or r['city_share_pct'] is not None:
            raise ValueError('공고의 시비 분담과 사용자 단가를 구분해 주세요.')
        stated_unit = notice['rate_krw']
        planned_city_budget = notice['budget_krw']*share//100
    elif year is not None or basis not in ('city','total','all_city'):
        raise ValueError('적용할 시비 분담 기준을 확인하세요.')
    if not stated_unit:
        raise ValueError('가구당 지원액은 0원보다 커야 합니다.')
    share_applies = basis in ('total','notice')
    if share_applies and not share:
        raise ValueError('전체 지원금 중 가구당 시비 분담률을 확인하세요.')
    if not share_applies and share is not None:
        raise ValueError('시비 단가와 전체 지원금의 분담률을 함께 적용할 수 없습니다.')
    # Keep division exact. Confirm a won-denominated allocation when the share yields fractional won.
    city_unit, remainder = divmod(stated_unit*share,100) if share_applies else (stated_unit,0)
    if remainder or not city_unit:
        raise ValueError('분담률 적용 후 가구당 시비가 정수 원이 되도록 실제 시비 단가를 알려주세요.')
    if city_budget is None and planned_city_budget is None:
        raise ValueError('적용할 시비 한도를 알려주세요.')
    limits = [value for value in (city_budget,planned_city_budget) if value is not None]
    ceiling = min(limits)
    affordable = ceiling//city_unit
    quantity = min(affordable,notice['announced_units']) if notice else affordable
    city_cost = quantity*city_unit
    doc = dict(model=VERSION, request=r, applied_city_budget_krw=ceiling, city_unit_krw=city_unit,
               total_unit_krw=stated_unit if basis != 'city' else None,
               applied_city_share_pct=share if share_applies else 100 if basis=='all_city' else None,
               notice=notice, notice_city_budget_krw=planned_city_budget, budget_only_quantity_upper=affordable,
               conditional_quantity_upper=quantity, city_support_at_upper_krw=city_cost,
               balance_krw=ceiling-city_cost)
    return {**doc, 'seal':fingerprint(doc)}


def validate(doc):
    if doc.get('model') != VERSION or assess(doc['request']) != doc:
        raise ValueError('시비 한도·분담 기준·편성 물량의 재계산 결과가 다릅니다.')
    return doc
