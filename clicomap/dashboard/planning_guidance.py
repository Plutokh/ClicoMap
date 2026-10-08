"""Plain-language summaries of the selected scope and recorded assumptions."""
import math

from clicomap.planning.drafts import evaluation_window
from clicomap.scenarios.regional import PolicyScenario


def scope_notices(draft, names):
    if draft['workflow'] == 'research':
        return []
    if 'multi_species' in draft:
        # The species evidence replaces legacy coverage and pollutant masks;
        # multi_species validation/result tables explain that scope directly.
        return []
    region = draft['region']
    region_name = names.get(region, region)
    start, end = evaluation_window(draft)
    plans = ['A', 'B'] if draft['b_enabled'] else ['A']
    if draft['reference_mode'] == 'planned':
        plans.insert(0, 'reference')
    notices = []
    for plan in plans:
        records = draft['plans'][plan]
        if not records:
            continue
        label = '기준 계획' if plan == 'reference' else plan + '안'
        local = [p for p in records if region in p['targets']]
        if not local:
            targets = sorted({names.get(code, code) for p in records for code in p['targets']})
            target_label = ', '.join(targets[:3]) + (f' 외 {len(targets) - 3}곳' if len(targets) > 3 else '')
            notices.append(f'{label}: 결과 지역인 {region_name}에 적용된 정책이 없습니다. 등록 정책은 {target_label} 대상입니다. 결과 지역을 바꾸거나 이 지역의 정책을 추가하세요.')
            continue
        relevant = [p for p in local if p.get('pollutants') is None or draft['pollutant'] in p['pollutants']]
        if not relevant:
            notices.append(f'{label}: {region_name}의 등록 정책에 {draft["pollutant"]}가 포함되지 않습니다. 세부 설정의 배출물질 또는 정책의 적용 물질을 확인하세요.')
            continue
        def overlaps(p):
            effective = str(PolicyScenario(**p).effective_start().date())
            if effective > end:
                return False
            if p.get('effect_mode', 'persistent') == 'persistent':
                return True
            if p['end_date'] < start:
                return False
            days = p.get('active_dates')
            return days is None or any(max(start, effective) <= day <= min(end, p['end_date']) for day in days)
        if not any(overlaps(p) for p in relevant):
            notices.append(f'{label}: {region_name}의 정책 시행일이 평가기간({start} ~ {end})과 겹치지 않습니다. 가동 지연과 시행일을 확인하세요.')
    return notices


def money_label(million, *, signed=False):
    if million is None or not math.isfinite(million):
        return '미산출'
    value = abs(million)
    sign = ('−' if million < 0 else '+' if signed and million > 0 else '')
    if value >= 100:
        return f'{sign}{value / 100:,.2f}억 원'
    if value >= .01:
        return f'{sign}{value * 100:,.0f}만 원'
    return f'{sign}{value * 1_000_000:,.0f}원'


def incremental_values(calculation):
    """Use only this snapshot, with B minus A and central health valuation."""
    d = calculation['input']
    if not d['b_enabled'] or d.get('project_kind') not in ('long_term', 'short_term'):
        return None
    rows = {r['plan']: r for r in calculation['records'] if r['region'] == d['region']}
    if not {'A', 'B'} <= rows.keys():
        return None
    a, b = (rows[p].get('reduction_tonnes') for p in ('A', 'B'))
    from clicomap.planning.economics import compare_costs
    costs = {r['plan']: r for r in compare_costs(d, calculation) if r['complete']}
    health = {r['plan']: r for r in calculation.get('impact', {}).get('welfare', []) if r['case'] == 'central'}
    acute = {r['plan']: r['benefit_million_krw']['central']
             for r in calculation.get('acute_health_result', {}).get('plans', []) if r['status'] == 'complete'}
    return dict(reduction=None if a is None or b is None else b - a,
                cost=costs['B']['present_cost'] - costs['A']['present_cost'] if {'A', 'B'} <= costs.keys() else None,
                health=(acute['B'] - acute['A'] if {'A', 'B'} <= acute.keys() else
                        health['B']['health_benefit_pv_million_krw'] - health['A']['health_benefit_pv_million_krw'] if {'A', 'B'} <= health.keys() else None))
