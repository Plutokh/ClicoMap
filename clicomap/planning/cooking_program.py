"""Evaluate restaurant installation grants and independent emissions scenarios."""

from decimal import Decimal
from math import isfinite

from .cooking import SIDE_KEYS, assess, example_request
from . import cooking_duct_reference
from .cooking_program_notices import ROUND_LABELS, notice_for


SEOUL_2026 = {'rate_pct': 90, 'max_krw': 36_000_000}
SEOUL_SOURCE = 'https://www.seocho.go.kr/site/seocho/ex/bbs/View.do?bcIdx=407868&cbIdx=57'
REFERENCE_IDS = {'esp-catalyst', 'esp-catalyst-autoclean'}
GROUPS = {'base': '일반 대상', 'weekend': '주말 영업 대상'}
DAYS = {'weekday': '평일', 'weekend': '주말'}
SCOPES = {'public': '전체 공공지원금', 'district': '구비만', 'unknown': '예산 범위 확인 중'}
INPUTS = {
    'eligible': ('검토 대상 점포', '곳'), 'budget': ('설치 지원 예산', '원'),
    'unit_install': ('점포당 인정 설치비', '원/곳'), 'unit_grant': ('점포당 공공지원금', '원/곳'),
    'unit_district': ('점포당 구비 부담', '원/곳'), 'rate_pct': ('보조율', '%'), 'max_krw': ('곳당 지원 상한', '원/곳'),
    'filter_y': ('점포당 연간 필터비', '원/곳·년'), 'filter_each': ('필터 교체 1회 비용', '원/회'),
    'filter_times': ('점포당 연간 필터 교체', '회/년'), 'effect_sites': ('배출 비교 점포', '곳'),
    'capture_pct': ('후드 포집률', '%'), 'delivery_pct': ('덕트 전달률', '%'),
    'old_pct': ('기존 장치 질량 제거율', '%'), 'new_pct': ('신설 장치 질량 제거율', '%'),
    'duct_in': ('덕트 입구 농도', 'mg/m³'), 'duct_out': ('덕트 출구 농도', 'mg/m³'),
    'street_base': ('보행자 높이 시행 전 농도', 'µg/m³'), 'street_after': ('보행자 높이 시행 후 농도', 'µg/m³'),
    'annual_meat_kg': ('전체 연간 원육 조리량','kg/년'),
    'site_annual_meat_kg': ('점포당 연간 원육 조리량','kg/곳·년'),
}
for group, name in GROUPS.items():
    for day, title in DAYS.items():
        INPUTS[f'{group}_{day}_hours'] = (f'{name} {title} 조리시간', '시간/곳·년')
for day, title in DAYS.items():
    INPUTS[day+'_rate'] = (f'{title} 조리 발생률', 'g/시간')
FLAGS = {'keep_cookers', 'effect_requested', 'observations', 'split_requested', 'capacity_requested',
         'duct_study', 'duct_reduction_requested', 'duct_site_only'}


def validate(fields):
    for key, value in fields.items():
        if key in FLAGS:
            if value is not True:
                raise ValueError('확인한 조리매연 검토 범위를 알려주세요.')
        elif key == 'program_year':
            if type(value) is not int or not 2000 <= value <= 2099:
                raise ValueError('공고 연도를 확인해 주세요.')
        elif key in ('region', 'region_name', 'scope', 'rule', 'reference', 'pollutant', 'meat_kind', 'cooking_method', 'program_round'):
            allowed = {'scope': SCOPES, 'rule': ('seoul2026','custom'),
                       'reference': REFERENCE_IDS, 'pollutant': ('PM25','PM10'), 'meat_kind': cooking_duct_reference.MEATS,
                       'cooking_method': ('charcoal','other'), 'program_round': ROUND_LABELS}
            if not isinstance(value, str) or not value or key in allowed and value not in allowed[key]:
                raise ValueError('지역 또는 지원금 기준을 확인해 주세요.')
        elif key in INPUTS:
            maximum = 100 if key.endswith('_pct') else 8760 if key.endswith('_hours') else 1e12
            if type(value) not in (int, float) or not isfinite(value) or not 0 <= value <= maximum:
                raise ValueError(INPUTS[key][0]+'의 값과 단위를 확인해 주세요.')
            if INPUTS[key][1] in ('원','원/곳','원/회','원/곳·년','곳','회/년') and int(value) != value:
                raise ValueError(INPUTS[key][0]+'은 정수로 입력해 주세요.')
        else:
            raise ValueError('지원하는 조리매연 변수를 확인해 주세요.')
    if fields.get('rule') == 'seoul2026':
        if not fields.get('region_name', '').startswith('서울'):
            raise ValueError('서울시 공고를 적용할 서울 시군구를 확인해 주세요.')
        if any(key in fields for key in ('rate_pct','max_krw','unit_grant')):
            raise ValueError('서울시 공고와 직접 입력 보조조건 중 하나를 골라 주세요.')
    if 'unit_install' in fields and 'reference' in fields:
        raise ValueError('설치비 실입력과 문헌 참고비 중 하나를 골라 주세요.')
    if 'unit_grant' in fields and any(key in fields for key in ('rate_pct','max_krw')):
        raise ValueError('곳당 보조금과 보조율 방식을 구분해 주세요.')
    if 'filter_y' in fields and ('filter_each' in fields or 'filter_times' in fields):
        raise ValueError('연간 필터비와 회당 필터비 방식은 각각 비교해 주세요.')
    if fields.get('effect_sites', 0) > fields.get('eligible', 1e12):
        raise ValueError('배출 비교 점포 수가 대상 점포 수보다 많습니다.')
    if {'annual_meat_kg','site_annual_meat_kg'} <= fields.keys():
        raise ValueError('전체 연간 원육량과 점포당 연간 원육량 중 이번 계산에 쓸 기준 하나를 알려주세요.')
    for group in GROUPS:
        if sum(fields.get(f'{group}_{day}_hours', 0) for day in DAYS) > 8760:
            raise ValueError(f'{GROUPS[group]}의 연간 조리시간 합계를 확인해 주세요.')


def finance(fields, data):
    notice = notice_for(fields) if 'rule' not in fields else None
    reference = next((row for row in data['records']['cost_references'] if row['id']==fields.get('reference')), None)
    installation = reference['installation_reference_krw'] if reference else fields.get('unit_install')
    rule = SEOUL_2026 if fields.get('rule') == 'seoul2026' else fields
    rate, cap = (rule.get(key) for key in ('rate_pct','max_krw'))
    grant_basis = 'user_grant' if 'unit_grant' in fields else 'installation'
    rate_from_notice = cap_from_notice = False
    eligible_cost = installation
    grant = fields.get('unit_grant')
    public_budget = notice.get('public_budget_krw') if notice else None
    if notice:
        cost_cap = notice.get('eligible_cost_cap_krw')
        if eligible_cost is not None and cost_cap is not None:
            eligible_cost = min(eligible_cost, cost_cap)
        if rate is None and grant is None:
            rate, rate_from_notice = notice['rate_pct'], True
        if cap is None and grant is None and 'grant_cap_krw' in notice:
            cap, cap_from_notice = notice['grant_cap_krw'], True
        if grant is None and installation is None and rate is not None:
            if public_budget is not None:
                grant = min(cap, public_budget//notice['announced_units'])
                grant_basis = 'notice_allocation_proxy'
            elif cost_cap is not None:
                eligible_cost, grant_basis = cost_cap, 'notice_cap'
            elif cap_from_notice and rate_from_notice:
                grant, grant_basis = cap, 'notice_cap'
    if grant is None and eligible_cost is not None and rate is not None:
        grant = int(Decimal(str(eligible_cost))*Decimal(str(rate))/100)
        if cap is not None:
            grant = min(grant, int(cap))
    district = fields.get('unit_district')
    if grant is not None and installation is not None and grant > installation:
        raise ValueError('곳당 공공지원금이 인정 설치비를 초과합니다. 부가세 기준과 금액을 확인해 주세요.')
    if district is not None and grant is not None and district > grant:
        raise ValueError('곳당 구비가 전체 공공지원금보다 큽니다. 같은 범위의 금액을 확인해 주세요.')
    budget, eligible = (fields.get(key) for key in ('budget','eligible'))
    scope = fields.get('scope')
    if public_budget is not None:
        if scope is None and budget is None:
            scope = 'public'
        if scope == 'public':
            budget = public_budget if budget is None else min(budget, public_budget)
    covered = grant if scope == 'public' else district if scope == 'district' else None
    announced = notice.get('announced_units') if notice else None
    if announced is not None:
        eligible = min(eligible, announced) if eligible is not None else announced
    num, remainder = None, None
    if budget is not None and (eligible is not None or notice) and covered is not None and covered > 0:
        budget_count = int(budget)//int(covered)
        num = min(int(eligible), budget_count) if eligible is not None else budget_count
        remainder = budget-num*covered
    owner = installation-grant if None not in (installation, grant) else None
    filter_y = fields.get('filter_y')
    if filter_y is None and {'filter_each','filter_times'} <= fields.keys():
        filter_y = fields['filter_each']*fields['filter_times']
    cost = dict(reference=reference, installation=installation, grant=grant, district=district,
                rate=rate, cap=cap, covered=covered, budget=budget, eligible=eligible, count=num, balance=remainder,
                spent=None if num is None else num*covered, owner=owner, filter_y=filter_y,
                owner_total=None if None in (num, owner) else num*owner,
                filter_total=None if None in (num, filter_y) else num*filter_y)
    if notice:
        cost.update(notice=notice, announced=announced, eligible_cost=eligible_cost, grant_basis=grant_basis,
                    rate_from_notice=rate_from_notice, cap_from_notice=cap_from_notice)
    if public_budget is not None:
        cost.update(scope=scope, public_budget=public_budget)
    return cost


def evaluate_emissions(fields, data, sites):
    """Use the existing capture balance separately for both sourcing schedules."""
    controls = ('capture_pct','delivery_pct','old_pct','new_pct')
    if sites is None or 'pollutant' not in fields or not all(key in fields for key in controls):
        return {}
    c, t, old, new = (fields[key] for key in controls)
    results = {}
    for group, name in GROUPS.items():
        if not all(f'{group}_{day}_hours' in fields and (day+'_rate' in fields or fields[f'{group}_{day}_hours']==0) for day in DAYS):
            continue
        segments = []
        for day, title in DAYS.items():
            g = sites*fields[f'{group}_{day}_hours']*fields.get(day+'_rate',0)/1000
            segment = dict(label=title, evidence='가정', note='같은 조리기구·배기 경계에서 장치 제거율만 변경')
            for side, rate in (('base',old),('policy',new)):
                segment.update({side+'_'+key: value for key,value in zip(SIDE_KEYS,(g,c,t,rate,None),strict=True)})
            segments.append(segment)
        request = example_request('평일·주말 조리매연 장치 지원 검토')
        request.update(mode='capture_balance', site_id=None, pollutant=fields['pollutant'], segments=segments,
                       context_note='입력한 발생률·후드 포집·덕트 전달·장치 질량 제거율')
        out = assess(data, request)
        results[group] = dict(label=name, kg=out['result']['conditional_untreated_pathway_change_kg'], rows=out['rows'])
    return results


def compare(fields, data):
    validate(fields)
    cost = finance(fields, data)
    sites = fields.get('effect_sites', cost['count'] if cost['eligible'] is not None else None)
    if sites is not None and cost['count'] is not None and sites > cost['count']:
        raise ValueError('배출 비교 점포 수가 현재 예산의 지원 가능 점포 수를 넘습니다. 예산 또는 분석 점포 수를 확인해 주세요.')
    effects = evaluate_emissions(fields, data, sites)
    observed = {}
    if fields.get('observations'):
        request = example_request()
        request['pollutant'] = fields.get('pollutant','PM25')
        record = assess(data, request)
        observed.update(pollutant=request['pollutant'], result=record['result'], rows=record['rows'])
    duct, street = None, None
    if {'duct_in','duct_out'} <= fields.keys():
        if fields['duct_in'] == 0:
            raise ValueError('덕트 농도 비율을 구하려면 입구 농도가 0보다 커야 합니다.')
        duct = 100*(1-fields['duct_out']/fields['duct_in'])
    if {'street_base','street_after'} <= fields.keys():
        street = fields['street_base']-fields['street_after']
    work = dict(cost=cost, sites=sites, effects=effects, observed=observed, duct=duct, street=street)
    if fields.get('duct_study'):
        work['duct_sites'] = sites if sites is not None or 'budget' in fields else fields.get('eligible')
        work['duct_reference'] = None if fields.get('duct_site_only') else cooking_duct_reference.calculate(fields, work['duct_sites'])
    return work
