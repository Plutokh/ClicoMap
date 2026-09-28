"""Reproduce the Korean literature parameter catalog and conditional benchmark.

This does not create a policy response, request hash, or production assessment.
Run from any directory; all calculations use the checked-in source facts offline.
"""
import argparse
import csv
import io
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIR = ROOT / 'data' / 'korea_impact'


def finite(value, label, *, positive=False, nonnegative=False):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f'{label}: finite number required')
    if (positive and value <= 0) or (nonnegative and value < 0):
        raise ValueError(f'{label}: invalid sign')
    return value


def log_beta(hr, increment):
    """Retain negative published associations instead of silently clipping them."""
    return math.log(finite(hr, 'HR', positive=True)) / finite(increment, 'increment', positive=True)


def rebase(amount, cpi_from, cpi_to):
    return (finite(amount, 'amount', nonnegative=True)
            * finite(cpi_to, 'target CPI', positive=True)
            / finite(cpi_from, 'source CPI', positive=True))


def avoided_deaths(population, baseline_rate, beta, delta):
    """Delta = alternative minus reference; annual baseline rate per 100,000."""
    finite(population, 'population', nonnegative=True)
    finite(baseline_rate, 'baseline rate', nonnegative=True)
    finite(beta, 'beta', nonnegative=True)
    exponent = beta * finite(delta, 'delta')
    if abs(exponent) > 50:
        raise ValueError('exponent exceeds the assessment numerical range')
    return population * baseline_rate / 100000 * -math.expm1(exponent)


def build(catalog):
    if catalog['schema_version'] != 1:
        raise ValueError('unsupported catalog version')
    epi, baseline, bench = (catalog[k] for k in ('epidemiology', 'baseline', 'benchmark'))
    population, valuation, cpi = (catalog[k] for k in ('population', 'valuation', 'cpi'))
    if any((item['age_min'], item['age_max']) != (65, None)
           for item in (epi, baseline, bench, population)):
        raise ValueError('this benchmark requires matching age 65+ definitions')
    if (baseline['endpoint'] != bench['endpoint'] or baseline['year'] != bench['year']
            or baseline['geography'] != 'South Korea'
            or baseline['denominator'] != 'resident_registration_midyear_population_65_plus'):
        raise ValueError('benchmark endpoint, geography, year or denominator mismatch')
    if epi['exposure'] != '12_month_moving_average_pm25':
        raise ValueError('benchmark requires the selected 12-month exposure model')
    if (valuation['unit'] != 'million_KRW_per_statistical_death' or valuation['method'] != 'VSL'
            or cpi['series'] != 'South_Korea_all_items_annual_average'):
        raise ValueError('valuation unit or CPI series mismatch')
    if (bench['timing'] != 'steady_state_annual_no_lag'
            or bench['delta_source'] != 'analyst_defined_hypothetical_sustained_reduction'
            or bench['delta_pm25_ug_m3'] != -1 or bench['standardized_population'] != 100000):
        raise ValueError('this reference benchmark requires its documented sustained -1 ug/m3 scenario')
    coefficients = []
    for row in epi['rows']:
        values = [finite(row[k], k, positive=True) for k in ('lower', 'hr', 'upper')]
        if values != sorted(values):
            raise ValueError('unordered HR interval')
        coefficients.append(dict(endpoint=row['endpoint'], icd10=row['icd10'], age_min=65,
            age_max=None, source_id=epi['source_id'], exposure=epi['exposure'],
            status=row['status'], **{f'beta_{key}_per_ug_m3': log_beta(row[raw], epi['increment_ug_m3'])
                for key, raw in [('central', 'hr'), ('lower', 'lower'), ('upper', 'upper')]}))
    selected = [row for row in coefficients if row['endpoint'] == bench['endpoint']]
    if len(selected) != 1 or selected[0]['icd10'] != baseline['icd10']:
        raise ValueError('exactly one matching epidemiology endpoint is required')
    coefficient = selected[0]
    if coefficient['status'] != 'candidate_requires_matching_baseline':
        raise ValueError('excluded endpoint cannot enter the benchmark')
    source_cpi = cpi['values'][str(valuation['price_year'])]
    target_cpi = cpi['values'][str(bench['price_year'])]
    vsl = {key: rebase(valuation[key], source_cpi, target_cpi) for key in ('central','lower','upper')}
    if not vsl['lower'] <= vsl['central'] <= vsl['upper']:
        raise ValueError('unordered VSL interval')
    national = [row for row in population['national'] if row['year'] == bench['year']]
    if len(national) != 1 or population['kind'] != 'population_projection':
        raise ValueError('exactly one national projection is required; never add provincial rows')
    scenarios = [('central','central','central'), ('hr_lower_only','lower','central'),
        ('hr_upper_only','upper','central'), ('vsl_lower_only','central','lower'),
        ('vsl_upper_only','central','upper'), ('joint_lower_corner','lower','lower'),
        ('joint_upper_corner','upper','upper')]
    results = []
    for scope, count in [('per_100000_age65_plus',bench['standardized_population']),
                         ('national_projection_illustration',national[0]['population'])]:
        for name, hr_key, vsl_key in scenarios:
            deaths = avoided_deaths(count, baseline['per_100000_year'],
                coefficient[f'beta_{hr_key}_per_ug_m3'], bench['delta_pm25_ug_m3'])
            results.append(dict(scope=scope, scenario=name, population=count, age_min=65,
                year=bench['year'], endpoint=bench['endpoint'], delta_pm25_ug_m3=bench['delta_pm25_ug_m3'],
                delta_source=bench['delta_source'], timing=bench['timing'], avoided_deaths_per_year=deaths,
                health_benefit_million_krw_per_year=deaths*vsl[vsl_key], price_year=bench['price_year'],
                uncertainty='input_sensitivity_not_joint_confidence_interval',
                population_assumption='standardized_population' if scope.startswith('per_') else bench['national_projection_extrapolation_assumption']))
    return dict(schema_version=1, catalog_date=catalog['retrieved_at'],
        status='conditional_research_benchmark_not_policy_result',
        formulas=dict(beta='ln(HR) / increment_ug_m3', vsl='VSL_base * CPI_target / CPI_base',
            avoided='population * baseline_per_100000_year / 100000 * (1 - exp(beta * delta_pm25))'),
        coefficients=coefficients,
        valuation=dict(million_krw_per_statistical_death=vsl, price_year=bench['price_year'],
            cpi_ratio=target_cpi/source_cpi, source_id=valuation['source_id'], cpi_source_id=cpi['source_id']),
        benchmarks=results,
        limitations=[epi['transfer_assumption'], valuation['note'],
            'Input bounds are separate published intervals; joint corners are not a 95% benefit confidence interval.',
            'One mortality endpoint only; undiscounted annual benefit before policy costs, not net welfare or B/C.',
            'Uniform hypothetical concentration reduction; literature national zero-out concentrations are not used as local policy responses.',
            bench['national_projection_extrapolation_assumption']])


def csv_text(rows):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def artifacts(catalog):
    derived = build(catalog)
    pop = catalog['population']
    populations = [dict(source_id=pop['source_id'], age_min=65, age_max=None, unit='persons', level='national', region='전국',
        kind=pop['kind'], vintage=pop['national_vintage'], rounding_persons=1, **row)
        for row in pop['national']]
    populations += [dict(source_id=pop['source_id'], age_min=65, age_max=None, unit='persons', level='province', kind=pop['kind'],
        vintage=pop['provincial_vintage'], **{k:v for k,v in row.items() if k!='source_value_thousand'})
        for row in pop['provincial']]
    con = catalog['concentration']
    concentration = [dict(source_id=con['source_id'], inventory_year=con['inventory_year'],
        meteorology_year=con['meteorology_year'], unit=con['unit'], method=con['method'],
        receptor=con['receptor'], period_kind=con['period_kind'], status=con['status'],
        applicability='do_not_sum_sectors_or_scale_as_local_marginal_effect', **row) for row in con['rows']]
    return {'derived.json': json.dumps(derived,ensure_ascii=False,indent=2,allow_nan=False)+'\n',
        'coefficients.csv': csv_text(derived['coefficients']),
        'benchmarks.csv': csv_text(derived['benchmarks']),
        'population.csv': csv_text(populations), 'concentration_reference.csv': csv_text(concentration)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, default=DEFAULT_DIR/'catalog.json')
    parser.add_argument('--output-dir', type=Path, default=DEFAULT_DIR)
    parser.add_argument('--check', action='store_true', help='Check generated files without writing')
    args = parser.parse_args()
    catalog = json.loads(args.catalog.read_text(encoding='utf-8'))
    generated = artifacts(catalog)
    if args.check:
        mismatches = [name for name,text in generated.items() if not (args.output_dir/name).exists()
                      or (args.output_dir/name).read_text(encoding='utf-8') != text]
        if mismatches:
            parser.exit(1, 'Generated artifact mismatch: '+', '.join(mismatches)+'\n')
    else:
        args.output_dir.mkdir(parents=True,exist_ok=True)
        for name,text in generated.items():
            (args.output_dir/name).write_text(text,encoding='utf-8',newline='\n')
    print(f'{len(generated)} Korean evidence artifacts verified' if args.check else f'Wrote {len(generated)} Korean evidence artifacts')


if __name__ == '__main__':
    main()
