"""Exercise the current shutdown engine against each eligible historical cohort.

This is a mass-conservation/arithmetic replay, NOT observed avoided emissions.
The isolated source key is deliberately not a fabricated real regional CAPSS ID.
"""
import calendar
import math
import pandas as pd

from clicomap.scenarios.assessment import simulate_paired
from clicomap.scenarios.regional import PolicyScenario, POLLUTANTS
from clicomap.scenarios.industrial_shutdown import BASIS


def replay_engine(panel: pd.DataFrame, metrics: pd.DataFrame) -> pd.DataFrame:
    rows = []
    if metrics.empty:
        return pd.DataFrame()
    candidates = metrics[(metrics.model == 'annual_uniform') & (metrics.cohort == 'emissions_only')]
    edges = pd.DataFrame({k: pd.Series(dtype=t) for k, t in {
        'source_sgg': str, 'receptor_sgg': str, 'distance_km': float,
        'bearing_deg': float, 'adjacent': bool}.items()})
    lookup = {key: part for key, part in panel.groupby(['dataset_id', 'plant_id', 'unit_id', 'pollutant'])}
    for record in candidates.to_dict('records'):
        year, species = record['year'], record['pollutant']
        key = tuple(record[k] for k in ['dataset_id', 'plant_id', 'unit_id', 'pollutant'])
        history = lookup[key]
        annual = float(history[history.month.str.startswith(str(year-1))].emissions_t.sum())
        source = 'isolated_reported_source_cohort'
        # This source key denotes only the reported power-plant cohort. Other
        # sectors are outside that cohort, not missing regional CAPSS estimates.
        inventory = pd.DataFrame([{'sgg_code': source, 'year': year-1, 'sector': s,
                                   POLLUTANTS[species]: annual if s == '에너지산업 연소' else 0.}
                                  for s in ('에너지산업 연소', '제조업 연소', '생산공정')])
        policy = PolicyScenario('industrial_control', (source,), f'{year}-01-01', f'{year}-01-30',
            100., pollutants=(species,), effect_mode='temporary', input_basis=BASIS,
            shutdown_baseline_tpy=annual, shutdown_baseline_year=year-1,
            shutdown_source=f"{record['dataset_id']} / {record['plant_id']} / {record['unit_id']}")
        answer = simulate_paired(inventory, edges, [source], [policy], f'{year}-01-15', year-1, species).iloc[0]
        valid = (math.isclose(float(answer.reference_emission_tpy), annual, rel_tol=1e-10)
                 and math.isclose(float(answer.delta_emission_tpy), -annual, rel_tol=1e-10)
                 and pd.isna(answer.delta_pm25) and not bool(answer.policy_effect_validated))
        if not valid:
            raise AssertionError('Current policy engine no longer matches the source-cohort benchmark contract')
        days = 366 if calendar.isleap(year) else 365
        rows.append({k: record[k] for k in ['dataset_id', 'plant_id', 'unit_id', 'pollutant', 'year']} | {
            'annual_source_t': annual, 'scenario_tpy': float(answer.scenario_emission_tpy),
            'seven_day_conditional_avoided_t': -float(answer.delta_emission_tpy) * 7 / days,
            'thirty_day_conditional_avoided_t': -float(answer.delta_emission_tpy) * 30 / days,
            'engine_contract_passed': valid, 'policy_effect_validated': False,
            'role': 'hypothetical_full_shutdown_arithmetic_not_observed_policy_effect'})
    return pd.DataFrame(rows)
