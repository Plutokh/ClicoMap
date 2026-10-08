"""Public execution costs for the bounded compound pilot, independent of CAPSS."""
from datetime import date, timedelta
import math

from clicomap.scenarios.regional import PolicyScenario
from clicomap.scenarios.policy_schedule import is_operating
from .drafts import evaluation_window


def compare_compound_costs(draft):
    from .compound_comparison import validate_compound_comparison
    validate_compound_comparison(draft)
    start, end = map(date.fromisoformat, evaluation_window(draft))
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    results = []
    for plan in ('A', 'B'):
        schedules = {}
        for record in draft['plans'][plan]:
            key = 'vehicle' if record['policy_type'] == 'vehicle_restriction' else 'industry'
            policy = PolicyScenario(**record)
            schedules[key] = {day for day in days if is_operating(policy, day)}
        schedules['shared'] = schedules['vehicle'] | schedules['industry']
        costs = draft['compound_comparison']['costs'][plan]
        missing = [f'{key}.{field}' for key, entry in costs.items()
                   for field in ('fixed', 'daily') if entry[field] is None]
        row = dict(plan=plan, complete=not missing, missing=missing,
                   cost_perspective='fiscal', basis='compound_public_execution', unit='백만원',
                   price_year=draft['compound_comparison']['price_year'])
        if not missing:
            fixed = math.fsum(entry['fixed'] for entry in costs.values())
            operating = math.fsum(entry['daily'] * len(schedules[key]) for key, entry in costs.items())
            total = fixed + operating
            row.update(total_cost=total, total_savings=0., net_cost=total, present_cost=total,
                       gross_cost_pv=total, savings_pv=0.,
                       amounts=dict(investment=fixed, operating=operating, savings=0., disruption=0.),
                       cashflows=[dict(period=f'{start} ~ {end}', net_cost=total, present_cost=total)])
        results.append(row)
    return results
