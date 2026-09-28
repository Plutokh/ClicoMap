"""Independent arithmetic, scope guards and reproducibility of Korean evidence."""
from copy import deepcopy
import json
import math

import pytest

from scripts.research.build_korea_impact_inputs import (
    DEFAULT_DIR, artifacts, avoided_deaths, build, log_beta, rebase,
)


@pytest.fixture
def catalog():
    return json.loads((DEFAULT_DIR/'catalog.json').read_text(encoding='utf-8'))


def test_published_facts_and_independent_arithmetic(catalog):
    result = build(catalog)
    row = next(r for r in result['benchmarks'] if r['scope']=='per_100000_age65_plus' and r['scenario']=='central')
    # Independent power expression using published HR, not the implementation helper.
    deaths = 211.5 * (1 - 1.023 ** (-1/10))
    vsl = 700 * 114.18 / 94.861
    assert row['avoided_deaths_per_year'] == pytest.approx(deaths)
    assert deaths == pytest.approx(0.48039374703379834)
    assert row['health_benefit_million_krw_per_year'] == pytest.approx(deaths*vsl)
    assert vsl == pytest.approx(842.5591128071599)
    assert row['price_year'] == 2024
    assert result['status'] == 'conditional_research_benchmark_not_policy_result'


def test_sign_zero_and_logarithm_units():
    assert log_beta(math.e, 10) == pytest.approx(.1)
    assert avoided_deaths(100000,100,.1,0) == 0
    assert avoided_deaths(0,100,.1,-1) == 0
    assert avoided_deaths(100000,100,.1,1) < 0
    assert rebase(100,100,125) == 125


@pytest.mark.parametrize('hr,increment', [(0,10),(-1,10),(1,0),(1,-1),(float('nan'),10),(True,10)])
def test_invalid_hr_or_increment_rejected(hr,increment):
    with pytest.raises(ValueError):
        log_beta(hr,increment)


@pytest.mark.parametrize('population,rate,beta,delta', [(-1,1,.1,-1),(1,-1,.1,-1),
    (1,1,-.1,-1),(1,1,.1,float('inf')),(1,1,1,51)])
def test_invalid_health_calculations_rejected(population,rate,beta,delta):
    with pytest.raises(ValueError):
        avoided_deaths(population,rate,beta,delta)


@pytest.mark.parametrize('section,key,value', [
    ('baseline','endpoint','all_cause'), ('baseline','icd10','I20-I51'),
    ('baseline','age_min',30), ('baseline','year',2023),
    ('baseline','geography','Seoul'), ('population','kind','resident_register'),
    ('epidemiology','exposure','36_month_moving_average_pm25'),
    ('valuation','unit','KRW_per_statistical_death'),
    ('cpi','series','monthly_December'), ('benchmark','timing','immediate'),
    ('benchmark','delta_pm25_ug_m3',1),
])
def test_mismatched_sources_rejected(catalog,section,key,value):
    catalog[section][key] = value
    with pytest.raises(ValueError):
        build(catalog)


def test_negative_published_beta_is_retained_but_excluded(catalog):
    result = build(catalog)
    lung = next(r for r in result['coefficients'] if r['endpoint']=='lung_cancer')
    assert lung['beta_central_per_ug_m3'] < 0
    assert lung['status'] == 'excluded_from_nonnegative_beta_assessment'
    assert {r['endpoint'] for r in result['benchmarks']} == {'stroke'}


def test_sensitivity_axes_and_no_population_double_count(catalog):
    out = build(catalog)
    rows = {r['scenario']:r for r in out['benchmarks'] if r['scope']=='per_100000_age65_plus'}
    assert rows['vsl_lower_only']['avoided_deaths_per_year'] == rows['central']['avoided_deaths_per_year']
    assert rows['hr_lower_only']['avoided_deaths_per_year'] < rows['central']['avoided_deaths_per_year'] < rows['hr_upper_only']['avoided_deaths_per_year']
    national = next(r for r in out['benchmarks'] if r['scope']=='national_projection_illustration' and r['scenario']=='central')
    assert national['population'] == 9938235
    assert national['avoided_deaths_per_year'] == pytest.approx(rows['central']['avoided_deaths_per_year']*99.38235)
    assert national['uncertainty'] == 'input_sensitivity_not_joint_confidence_interval'
    # Rounded provincial rows are not added to the national population.
    changed = deepcopy(catalog)
    changed['population']['provincial'][0]['population'] *= 2
    assert build(changed)['benchmarks'] == out['benchmarks']


def test_catalog_has_traceable_sources_and_correct_reference_scope(catalog):
    ids = {source['id'] for source in catalog['sources']}
    for section in ('epidemiology','baseline','population','valuation','cpi','concentration'):
        assert catalog[section]['source_id'] in ids
    for source in catalog['sources']:
        assert source['url'].startswith('https://') and source['location']
        if 'sha256' in source:
            assert len(source['sha256']) == 64
    assert len(catalog['population']['provincial']) == 34
    assert len(catalog['concentration']['rows']) == 13
    assert catalog['concentration']['status'] == 'literature_reference_only'
    assert catalog['concentration']['method'] == 'national_sector_100_percent_zero_out'


def test_artifacts_reproduce_exactly(catalog):
    for name,text in artifacts(catalog).items():
        assert (DEFAULT_DIR/name).read_text(encoding='utf-8') == text


def test_existing_health_engine_matches_source_benchmark(catalog):
    # Test the existing engine on one explicitly hypothetical receptor/population.
    # No response hash or real policy is fabricated by the research exporter.
    from clicomap.planning.impact import _health
    result = build(catalog)
    beta = next(r for r in result['coefficients'] if r['endpoint']=='stroke')['beta_central_per_ug_m3']
    pop = dict(age_min=65,age_max=130,population=100000)
    config = {'health':dict(age_min=65,age_max=130,endpoint='stroke',beta_per_ug_m3={'central':beta},
        baseline_rates=[dict(period='2024',region='hypothetical',group='65+',per_100000_year=211.5)])}
    exposure = [dict(case='central',plan='A',period='2024',region='hypothetical',group='65+',
        population=100000,delta_pm25=-1)]
    _, totals = _health(config,{'central':[]},{('2024','hypothetical','65+'):pop},exposure)
    expected = next(r for r in result['benchmarks'] if r['scope']=='per_100000_age65_plus' and r['scenario']=='central')
    assert totals[0]['avoided_cases'] == pytest.approx(expected['avoided_deaths_per_year'])
