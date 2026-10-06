"""Replayable costs from installed vehicles/equipment, independent of emissions.

All quantities and prices are stored in the request. This module never reads
regional data during calculation. Legacy emission-goal inputs need a manual
cost or the legacy cost method; a reduction target is not an installed share.
"""
from calendar import isleap
from datetime import date, timedelta
import math
import pandas as pd

from clicomap.scenarios.regional import PolicyScenario
from .drafts import evaluation_window
from .ev_subsidies import uses_subsidy

PRICE_SOURCE = ('2024 코나 가솔린 2.0 모던 플러스 25.10백만원과 코나 일렉트릭 롱레인지 모던 플러스 '
                '45.66백만원의 공개 판매가 차액 20.56백만원. 승용차 한 차종의 예시이며 세금·사양 차이·잔존가치 미조정. '
                '전기차 세제혜택 후·구매보조금 차감 전. '
                'https://www.hyundaimotorgroup.com/ko/news/CONT0000000000133963 ; '
                'https://www.hyundaimotorgroup.com/ko/amp/CONT0000000000137598')
STOCK_SOURCE = ('추정: 2024년 말 전국 휘발유·경유·LPG 등록차량 23,371,000대 / 주민등록인구 '
                '51,217,221명 × 지역 인구. 지역별 실제 등록대수가 아니며 하이브리드·차종별 구성 제외. '
                '국토교통부 2025-01-22 자동차등록현황보고; '
                'https://www.i-kapa.org/uploadimg/file/2025_1738572950628_1741223662229.pdf')
NOTICE = ('실행량 기준 예비 비용 · 차량 수는 인구비례 추정, 사업장 수·설비·충전시설 단가는 예시입니다. '
          '선택 지역의 추가 지출만 계산하며 구매보조금·세금 조정·잔존가치·기존 자산의 과거 투자비는 제외합니다.')


def default_profile():
    return dict(version=1, price_year=2024, regions={},
        ev=dict(incremental_price=20.56, vehicles_per_charger=10., charger_price=2.,
                annual_operating=0., annual_savings=0., source=PRICE_SOURCE +
                ' 충전시설 10대당 1기·설치 포함 2백만원/기는 예시. 운영비 차액·연료비 절감 기본 0은 제외 가정.'),
        industry=dict(equipment='탈질설비(SCR) 예시', units_per_site=1., capacity_per_unit=500.,
                      capacity_unit='m³/min', price_per_capacity=.3, installation_pct=20.,
                      annual_om_pct=3., annual_savings_per_unit=0.,
                      source='사업장당 1대, 대당 500m³/min, 용량 단위당 0.3백만원, 설치 부대비 20%, 연 유지비 3%의 예시. '
                             '공식 표준단가·견적이 아님. 절감액 0은 제외 가정. 현장 설비와 견적으로 수정 필요.'))


def region_defaults(population):
    return dict(vehicles=round(population * 23371000 / 51217221), sites=100.,
                vehicle_source=STOCK_SOURCE,
                site_source='검토 대상 사업장 100곳을 둔 예시. 지역 실측 사업장 수가 아닙니다.')


def validate_profile(p):
    from .impact_contract import number, text
    if not isinstance(p, dict) or type(p.get('version')) is not int or p['version'] not in (1, 2):
        raise ValueError('실행량 비용 가정의 형식을 확인해 주세요.')
    expected = set(default_profile()) | ({'ev_subsidy'} if p['version'] == 2 else set())
    if set(p) != expected:
        raise ValueError('실행량 비용 가정의 형식을 확인해 주세요.')
    if p['version'] == 2:
        from .ev_subsidies import defaults
        subsidy = p['ev_subsidy']
        if (not isinstance(subsidy, dict) or set(subsidy) != set(defaults())
                or subsidy['basis'] not in ('subsidy', 'purchase_increment')):
            raise ValueError('전기차 지원금 산정 기준을 확인해 주세요.')
        for key in ('national', 'local'):
            number(subsidy[key], key, 0, 1e8)
        text(subsidy['source'], '지원금 출처')
    if type(p['price_year']) is not int or not 2000 <= p['price_year'] <= 2100:
        raise ValueError('실행량 비용의 가격연도를 확인해 주세요.')
    if not isinstance(p['regions'], dict) or len(p['regions']) > 250:
        raise ValueError('비용 대상 지역은 250개 이하여야 합니다.')
    for code, row in p['regions'].items():
        if (not isinstance(code, str) or len(code) != 5 or not code.isdigit()
                or not isinstance(row, dict) or set(row) != set(region_defaults(0))):
            raise ValueError('지역별 비용 대상 수량의 형식을 확인해 주세요.')
        for key in ('vehicles', 'sites'):
            number(row[key], key, 0, 1e8)
        for key in ('vehicle_source', 'site_source'):
            text(row[key], key)
    defaults = default_profile()
    for group in ('ev', 'industry'):
        if not isinstance(p[group], dict) or set(p[group]) != set(defaults[group]):
            raise ValueError('차량·설비 단가 항목을 확인해 주세요.')
        for key, value in p[group].items():
            if isinstance(defaults[group][key], str):
                text(value, key)
            else:
                number(value, key, 0, 1e8)
    if p['ev']['vehicles_per_charger'] <= 0 or p['industry']['capacity_per_unit'] <= 0:
        raise ValueError('충전기당 차량 수와 설비 용량은 0보다 커야 합니다.')


def _ceil(value):
    return math.ceil(max(0., value) - 1e-10)


def _package(draft, policies, profile):
    """Per-year physical activity and cashflows for the selected region only."""
    start, end = map(date.fromisoformat, evaluation_window(draft))
    years = list(range(start.year, end.year + 1))
    flows = {y: dict(investment=0., operating=0., savings=0., disruption=0.) for y in years}
    items, missing, seen = [], [], set()
    stock = profile['regions'].get(draft['region'])
    for i, raw in enumerate(policies):
        if draft['region'] not in raw['targets'] or not raw['reduction_pct'] or not raw.get('eligible_fraction', 1.):
            continue
        p = PolicyScenario(**raw)
        if p.effective_start().date() > end:
            continue
        executable = (raw.get('input_basis') == 'policy_action_v1' or
                      (raw.get('input_basis', 'detailed') == 'detailed' and p.policy_type == 'ev_transition'))
        if (not executable or p.effect_mode != 'persistent'
                or p.policy_type not in ('ev_transition', 'industrial_control')):
            missing.append('정책 실행 비율이 확인되지 않는 항목은 직접 비용을 입력하거나 비용 산정 방식을 변경하세요.')
            continue
        if p.policy_type in seen:
            missing.append('같은 부문의 여러 정책은 차량·설비 대상이 중복되는지 확인할 수 없습니다. 하나로 합치거나 직접 비용을 입력하세요.')
            continue
        seen.add(p.policy_type)
        if stock is None:
            missing.append('선택 지역의 비용 대상 차량·사업장 수가 없습니다.')
            continue
        is_ev = p.policy_type == 'ev_transition'
        subsidy = is_ev and uses_subsidy(profile)
        total = stock['vehicles' if is_ev else 'sites'] * p.reduction_pct / 100 * p.eligible_fraction
        v = profile['ev' if is_ev else 'industry']
        factor = 1. if is_ev else v['units_per_site']
        quantity = total * factor
        unit_capital = v['incremental_price'] if is_ev else v['capacity_per_unit'] * v['price_per_capacity'] * (1 + v['installation_pct']/100)
        if subsidy:
            unit_capital = profile['ev_subsidy']['national'] + profile['ev_subsidy']['local']
        # Match deployment_fraction using cached dates instead of constructing
        # pandas timestamps for every day of every cashflow calculation.
        effective = p.effective_start().date()
        finish = date.fromisoformat(p.end_date)
        ramp_days = ((pd.Timestamp(effective) + pd.DateOffset(months=p.ramp_months)).date() - effective).days
        def installed(day):
            if day < effective:
                return 0.
            share = min(1., ((min(day, finish)-effective).days+1)/ramp_days) if ramp_days else 1.
            return quantity * share
        def capital(count):
            return count * unit_capital + (_ceil(count / v['vehicles_per_charger']) * v['charger_price'] if is_ev and not subsidy else 0.)
        previous = installed(start - timedelta(days=1))
        initial = previous
        annual_rows = []
        for year in years:
            first, last = date(year, 1, 1), date(year, 12, 31)
            count = installed(last)
            # Average deployed stock makes lag/ramp and leap years explicit.
            day, stock_days = first, 0.
            while day <= last:
                stock_days += installed(day)
                day += timedelta(days=1)
            average = stock_days / (366 if isleap(year) else 365)
            investment = max(0., capital(count) - capital(previous))
            operating = average * (v['annual_operating'] if is_ev else unit_capital * v['annual_om_pct']/100)
            savings = average * v['annual_savings' if is_ev else 'annual_savings_per_unit']
            if subsidy:
                operating = savings = 0.  # Private running costs are not subsidy spending.
            flows[year]['investment'] += investment
            flows[year]['operating'] += operating
            flows[year]['savings'] += savings
            annual_rows.append(dict(year=year, installed=count, added=max(0., count-previous),
                                    investment=investment, operating=operating, savings=savings))
            previous = count
        items.append(dict(policy_index=i+1, policy_type=p.policy_type, label='전기차 전환' if is_ev else v['equipment'],
                          region=draft['region'], quantity=previous, added=previous-initial,
                          unit='대', capacity=None if is_ev else previous*v['capacity_per_unit'],
                          capacity_unit='' if is_ev else v['capacity_unit'],
                          chargers=_ceil(previous/v['vehicles_per_charger']) if is_ev and not subsidy else None,
                          stock_source=stock['vehicle_source' if is_ev else 'site_source'],
                          unit_source=profile['ev_subsidy']['source'] if subsidy else v['source'], annual=annual_rows))
    return flows, items, missing


def compare_activity_costs(draft, config):
    """Same public cost contract as compare_costs, plus auditable annual detail."""
    p = config['activity']
    validate_profile(p)
    if draft.get('project_kind') != 'long_term':
        return [dict(plan=plan, complete=False, missing=['investment', 'operating', 'savings', 'disruption'],
                     reasons=['실행량 비용은 장기 전기차·설비 투자 계획에서 사용하세요.'])
                for plan in ('A', 'B') if plan == 'A' or draft['b_enabled']]
    reference, ref_items, ref_missing = _package(draft, draft['plans']['reference'] if draft['reference_mode'] == 'planned' else [], p)
    results = []
    for plan in ('A', 'B') if draft['b_enabled'] else ('A',):
        flows, items, missing = _package(draft, draft['plans'][plan], p)
        manual = config['plans'][plan]
        if (missing or ref_missing) and any(v is None for v in manual.values()):
            results.append(dict(plan=plan, complete=False, missing=[k for k,v in manual.items() if v is None],
                                reasons=list(dict.fromkeys(missing + ref_missing))))
            continue
        cashflows = []
        totals = dict(investment=0., operating=0., savings=0., disruption=0.)
        gross_pv = savings_pv = 0.
        for offset, (year, amounts) in enumerate(flows.items()):
            amounts = {key: value-reference[year][key] for key,value in amounts.items()}
            for field, value in manual.items():
                if value is not None:
                    amounts[field] = value if field != 'investment' or offset == 0 else 0.
            rate = 1 + config['discount_pct']/100
            gross = amounts['investment']/rate**offset + (amounts['operating']+amounts['disruption'])/rate**(offset+1)
            savings = amounts['savings']/rate**(offset+1)
            gross_pv += gross
            savings_pv += savings
            for field, value in amounts.items():
                totals[field] += value
            cashflows.append(dict(period=str(year), **amounts,
                net_cost=amounts['investment']+amounts['operating']+amounts['disruption']-amounts['savings'],
                present_cost=gross-savings))
        total_cost = totals['investment']+totals['operating']+totals['disruption']
        results.append(dict(plan=plan, complete=True, total_cost=total_cost, total_savings=totals['savings'],
            net_cost=total_cost-totals['savings'], present_cost=gross_pv-savings_pv,
            gross_cost_pv=gross_pv, savings_pv=savings_pv, cashflows=cashflows, unit='백만원',
            basis='incremental_to_reference', activity=True, items=items, reference_items=ref_items,
            overrides=[k for k,v in manual.items() if v is not None]))
        if uses_subsidy(p):
            kinds = {item['policy_type'] for item in items + ref_items}
            results[-1]['cost_perspective'] = ('mixed' if len(kinds) > 1 else 'fiscal') if 'ev_transition' in kinds else 'resource'
    return results
