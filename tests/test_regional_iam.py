"""Evidence fidelity, independent arithmetic and dangerous integration failures."""
from copy import deepcopy
import json
from pathlib import Path

import pandas as pd
import pytest

from clicomap.data_access.paths import REPOSITORY, DataPaths
from clicomap.data_access.regional_iam import load_regional_iam
from clicomap.planning.regional_iam import annual_health, performance_check, published_assessment
from clicomap.reporting.regional_iam import export
from scripts.research.build_regional_iam_observations import summarize


@pytest.fixture
def public():
    return load_regional_iam()


@pytest.fixture
def health_request(public):
    return published_assessment(public[0])['request']


def test_published_figures_and_independent_health_arithmetic(public):
    evidence, observed = public
    result = published_assessment(evidence)
    assert {r['id']:r['delta_pm25_pwc_ug_m3'] for r in evidence['regions']} == dict(SMA=-2.,KW=-1.2,CC=-2.3,HN=-1.8,YN=-1.8)
    expected = sum(r['population_65_plus'] * 211.5 / 100000 * (1 - 1.023 ** (r['delta_pm25_pwc_ug_m3']/10)) for r in evidence['regions'])
    assert expected == pytest.approx(90.68948607928628)
    assert result['cases'][0]['avoided_deaths']['central'] == pytest.approx(expected)
    assert result['cases'][0]['benefit_pv_million_krw']['central'] == pytest.approx(expected*700*114.18/94.861)
    assert sum(r['sites'] for r in evidence['published_performance'][:-1]) == 462
    assert sum(r['station_count'] for r in observed['coverage']) == 213
    assert len(observed['sources']) == 48
    assert len(observed['monthly']) == 240
    assert all(r['observed_pm25_ug_m3'] is not None for r in observed['monthly'])
    assert result['health_outcome_validation'] is False
    assert result['policy_causal_validation'] is False
    assert result['uncertainty'] != '95% CI'


def test_primary_source_build_reproduces_without_network(public):
    from scripts.research.build_regional_iam_evidence import build, DEST
    if not (DEST/'jeong2026.html').exists():
        pytest.skip('Archived primary HTML is local research input; the product uses normalized evidence')
    assert build() == public[0]


@pytest.mark.parametrize('kind', ['zero','increase','negative_rr','zero_population'])
def test_signs_and_zero_are_not_clipped(health_request,kind):
    if kind=='zero':
        for r in health_request['exposures']['central']:r['delta_pm25_ug_m3']=0
    elif kind=='increase':
        for r in health_request['exposures']['central']:r['delta_pm25_ug_m3'] *= -1
    elif kind=='negative_rr':health_request['risk'].update(low=.94,central=.96,high=.98)
    else:
        for r in health_request['population']:r['population']=0
    result=annual_health(health_request)
    values=result['cases'][0]['avoided_deaths']
    assert all(v==0 for v in values.values()) if kind in ('zero','zero_population') else all(v<0 for v in values.values())
    for row in result['rows']:
        assert row['minimum_avoided_deaths']<=row['avoided_deaths']['central']<=row['maximum_avoided_deaths']
        v=row['benefit_pv_million_krw'];assert v['low']<=v['central']<=v['high']


@pytest.mark.parametrize('change', [
    lambda r:r.update(period_kind='representative_four_months'),
    lambda r:r['population'][0].update(age_min=30),
    lambda r:r['population'][0].update(year=2023),
    lambda r:r['population'].append(deepcopy(r['population'][0])),
    lambda r:r['exposures']['central'].__setitem__(1,deepcopy(r['exposures']['central'][0])),
    lambda r:r['exposures']['central'][0].update(year=True),
    lambda r:r['exposures']['central'][0].update(delta_pm25_ug_m3=float('nan')),
    lambda r:r['population'][0].update(population=True),
    lambda r:r['risk'].update(low=1.2),
    lambda r:r['risk'].update(increment_ug_m3=0),
    lambda r:r['risk'].update(low=5.,central=6.,high=8.,increment_ug_m3=.01),
    lambda r:r['valuation'].update(price_year=2025),
    lambda r:r['valuation'].update(unit='KRW'),
    lambda r:r.update(discount_rate=-.1),
    lambda r:r.update(sources=[]),
])
def test_incompatible_or_incomplete_inputs_are_rejected(health_request,change):
    change(health_request)
    with pytest.raises(ValueError):annual_health(health_request)


def test_cross_case_uncertainty_is_shared_across_regions(health_request):
    health_request['exposures']['contrast']=deepcopy(health_request['exposures']['central'])
    health_request['exposures']['contrast'][0]['delta_pm25_ug_m3']=3
    result=annual_health(health_request)
    for case in result['cases']:
        part=[r for r in result['rows'] if r['case']==case['case']]
        expected={k:sum(r['avoided_deaths'][k] for r in part) for k in ('low','central','high')}
        assert case['low']==min(expected.values())
        assert case['high']==max(expected.values())
    contrast=next(c for c in result['cases'] if c['case']=='contrast')
    assert contrast['low']>sum(r['minimum_avoided_deaths'] for r in result['rows'] if r['case']=='contrast')


def test_multiyear_discount_and_valuation_axes(health_request):
    one=annual_health(health_request)
    for key in ('population',):
        health_request[key] += [dict(r,year=2025) for r in health_request[key]]
    health_request['exposures']['central'] += [dict(r,year=2025) for r in health_request['exposures']['central']]
    health_request['discount_rate']=.05
    result=annual_health(health_request)
    assert result['cases'][0]['avoided_deaths']['central']==pytest.approx(2*one['cases'][0]['avoided_deaths']['central'])
    assert result['cases'][0]['benefit_pv_million_krw']['central']==pytest.approx(one['cases'][0]['benefit_pv_million_krw']['central']*(1+1/1.05))
    health_request['valuation']=None
    no_money=annual_health(health_request)
    assert 'benefit_pv_million_krw' not in no_money['cases'][0]


def test_published_performance_is_not_our_validation(public):
    result=published_assessment(public[0])
    assert all(r['criteria_passed'] for r in result['validation'])
    assert [r['region'] for r in result['validation'] if r['goal_passed']]==['CC','HN','YN']
    assert not any(r['independently_reproduced'] for r in result['validation'])
    assert not performance_check(dict(nmb_pct=-31,nme_pct=20,r=.8))['criteria_passed']
    assert not performance_check(dict(nmb_pct=10,nme_pct=20,r=.8))['goal_passed']


def test_exports_keep_context_and_escape(public):
    evidence,observations=deepcopy(public)
    evidence['title']='<script>alert(1)</script>'
    result=published_assessment(evidence)
    bundle=export(result,observations)
    assert '<script>' not in bundle['html']
    assert '신규 정책' in bundle['html'] and '인과효과' in bundle['html']
    assert '조건부연간회피사망' in bundle['csv']
    assert json.loads(bundle['json'])['result']==result


def test_data_roots_do_not_fallback_or_accept_changed_bytes(tmp_path):
    paths=DataPaths(tmp_path/'inputs',tmp_path/'outputs')
    with pytest.raises(FileNotFoundError):load_regional_iam(paths)
    directory=paths.processed/'regional_iam';directory.mkdir(parents=True)
    source=REPOSITORY/'data/regional_iam/2026-10-30'
    for name in ('data_manifest.json','evidence.json','observations.json'):
        (directory/name).write_bytes((source/name).read_bytes())
    assert load_regional_iam(paths)==load_regional_iam()
    with (directory/'evidence.json').open('ab') as stream:stream.write(b' ')
    with pytest.raises(ValueError):load_regional_iam(paths)


def test_observations_require_common_codes_and_preserve_missingness():
    days=pd.date_range('2021-01-01','2021-12-31')
    records=[dict(station_code='keep',sgg_code='11110',date=d,pm25=10.,valid_hours=24) for d in days]
    records += [dict(station_code='late',sgg_code='11110',date=d,pm25=100.,valid_hours=24) for d in days if d.month>=4]
    records += [dict(station_code='bad',sgg_code='11110',date=d,pm25=100.,valid_hours=12) for d in days]
    result=summarize(pd.DataFrame(records),2021,2021)
    assert next(r for r in result['coverage'] if r['region']=='SMA')['station_codes']==['keep']
    assert all(r['observed_pm25_ug_m3']==10 for r in result['monthly'] if r['region']=='SMA')
    assert all(r['observed_pm25_ug_m3'] is None for r in result['monthly'] if r['region']=='KW')
    with pytest.raises(ValueError):summarize(pd.DataFrame(records+[records[0]]),2021,2021)
