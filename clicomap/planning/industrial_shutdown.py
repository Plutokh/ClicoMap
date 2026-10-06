"""Saved inputs and result-card views for the first source-based policy method."""
from dataclasses import asdict
import json

from clicomap.scenarios.regional import PolicyScenario, POLLUTANTS
from clicomap.scenarios.industrial_shutdown import BASIS, SECTORS, is_shutdown, inventory_fraction
from .economics import compare_costs


def active_shutdowns(draft, plan=None):
    keys = ['reference'] if draft.get('reference_mode') == 'planned' else []
    keys += [plan] if plan else (['A', 'B'] if draft.get('b_enabled') else ['A'])
    return [(key, spec) for key in keys for spec in draft['plans'][key] if is_shutdown(spec)]


def make_shutdown(region, start, end, pollutant, amount, year, source):
    return asdict(PolicyScenario('industrial_control', (region,), start, end, 100.,
        effect_mode='temporary', pollutants=(pollutant,), input_basis=BASIS,
        shutdown_baseline_tpy=amount, shutdown_baseline_year=year, shutdown_source=source.strip()))


def check_inventory(record, capss, base_year):
    policy = PolicyScenario(**record)
    policy.validate(list(capss.sgg_code.unique()))
    column = POLLUTANTS[policy.pollutants[0]]
    selected = capss.loc[capss.year.eq(base_year) & capss.sgg_code.isin(policy.targets)
                         & capss.sector.isin(SECTORS)]
    if column not in selected or selected.duplicated(['sgg_code', 'sector']).any():
        raise ValueError('대상 지역·물질의 배출자료가 없거나 중복되었습니다.')
    return inventory_fraction(policy, selected[column].to_numpy(), base_year)


def result_cards(calculation):
    """Use the saved paired result, not today's data or a new policy calculation."""
    draft = calculation['input']
    if draft.get('project_kind') != 'short_term':
        return []
    costs = {item['plan']: item for item in compare_costs(draft, calculation)}
    cards = []
    for plan in ('A', 'B') if draft['b_enabled'] else ('A',):
        sources = [(key, spec) for key, spec in active_shutdowns(draft, plan)
                   if draft['region'] in spec['targets'] and draft['pollutant'] in spec['pollutants']]
        if not sources:
            continue
        row = next(r for r in calculation['records'] if r['plan'] == plan and r['region'] == draft['region'])
        cost = costs.get(plan, {})
        cards.append(dict(plan=plan, reduction_tonnes=row['reduction_tonnes'],
                          net_cost=cost.get('net_cost') if cost.get('complete') else None,
                          sources=sources, pollutant=draft['pollutant'], example=draft.get('example', False)))
    return cards


def sources_json(draft, plan):
    return json.dumps([{'plan': key, 'region': spec['targets'][0], 'pollutant': spec['pollutants'][0],
                       'year': spec['shutdown_baseline_year'], 'tonnes_per_year': spec['shutdown_baseline_tpy'],
                       'source': spec['shutdown_source'], 'method': spec['input_basis'],
                       'start': spec['start_date'], 'end': spec['end_date']}
                      for key, spec in active_shutdowns(draft, plan)], ensure_ascii=False, sort_keys=True)
