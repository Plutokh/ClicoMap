"""Separate fiscal outlay, resource costs and transfers from explicit evidence.

This optional research ledger never overwrites representative app cost defaults.
All entries state incremental or whole-program totals for one exact scope.
Annual budget and contract totals cannot silently become emergency daily costs.
"""
from math import isfinite

CATEGORIES = {'public_resource', 'public_transfer', 'public_unclassified', 'private_resource', 'time_loss',
              'production_opportunity', 'resource_saving', 'health_benefit'}
STAGES = {'settlement', 'paid_to_date', 'contract', 'budget', 'research_rate', 'scenario'}


def evaluate_cost_ledger(entries, *, region, period, price_year, required_categories, basis='incremental_total'):
    if basis not in ('incremental_total', 'program_total'):
        raise ValueError('Explicit incremental or whole-program basis required')
    if not required_categories or not set(required_categories) <= CATEGORIES:
        raise ValueError('Explicit nonempty required cost coverage is needed')
    ids, groups, totals, missing = set(), set(), {c: 0. for c in CATEGORIES}, []
    public_stages = set()
    for row in entries:
        if row['id'] in ids or row['overlap_group'] in groups:
            raise ValueError('Duplicate entry or overlapping totals/components')
        ids.add(row['id']); groups.add(row['overlap_group'])
        category = row['category']
        if category not in CATEGORIES or row['stage'] not in STAGES:
            raise ValueError('Unknown category or evidence stage')
        if row['region'] != region or row['period'] != period or row['price_year'] != price_year:
            raise ValueError('Region, exact period and price year must match; explicit conversion required')
        if row.get('basis') != basis or not row.get('source'):
            raise ValueError('Matching scope and source required; no implicit allocation')
        # Private resource totals are gross of subsidies; transfers are excluded below.
        if category == 'private_resource' and row.get('subsidy_basis') != 'gross_resource':
            raise ValueError('Private resources must state gross cost before subsidy; do not count transfers twice')
        value = row.get('amount_krw')
        if value is None:
            missing.append(row['id']); continue
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not isfinite(value) or value < 0:
            raise ValueError('Finite nonnegative KRW amount required; savings use their own category')
        if value == 0 and not row.get('zero_reason'):
            raise ValueError('Zero requires an explicit exclusion/no-cost reason')
        totals[category] += value
        if category.startswith('public_'):
            public_stages.add(row['stage'])
    covered = {row['category'] for row in entries if row.get('amount_krw') is not None}
    missing.extend(sorted(set(required_categories) - covered))
    public_required = {c for c in required_categories if c.startswith('public_')}
    fiscal_ready = bool(public_required) and public_required <= covered and not any(
        row.get('amount_krw') is None and row['category'].startswith('public_') for row in entries)
    fiscal = sum(totals[c] for c in ('public_resource','public_transfer','public_unclassified')) if fiscal_ready else None
    if totals['public_unclassified'] > 0:
        missing.append('public_resource_vs_transfer_classification')
    complete = not missing
    resources = (totals['public_resource'] + totals['private_resource'] + totals['time_loss']
        + totals['production_opportunity'] - totals['resource_saving']) if complete else None
    disclosed_totals = {c: totals[c] if c in covered and not any(
        row['category'] == c and row.get('amount_krw') is None for row in entries) else None for c in CATEGORIES}
    return dict(basis=basis, fiscal_outlay_krw=fiscal, covered_resource_cost_krw=resources,
        health_benefit_krw=totals['health_benefit'] if 'health_benefit' in covered else None,
        social_welfare_total_krw=None, missing=missing, categories_krw=disclosed_totals,
        complete_declared_scope=complete, actual_public_payment_only=bool(public_stages) and public_stages <= {'settlement', 'paid_to_date'},
        scope='declared resource ledger, not full general-equilibrium social welfare',
        transfers_excluded_from_resource_cost=True)


def quantity_cost(quantity, rate_krw, *, quantity_unit, rate_unit):
    if quantity_unit != rate_unit:
        raise ValueError('Quantity and rate units must agree (person-hour is not vehicle-hour)')
    if quantity is None or rate_krw is None:
        return None
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not isfinite(v) or v < 0 for v in (quantity, rate_krw)):
        raise ValueError('Finite nonnegative quantity and rate required')
    return quantity * rate_krw
