"""Scientific boundaries, signed unit conversion and incomplete-period guards."""
from copy import deepcopy
import csv
from hashlib import sha256
import io
import json
import math
from pathlib import Path

import pytest

from clicomap.data_access.farm_flux import load_farm_flux
from clicomap.planning.farm_flux import assess, example_request, flux
from clicomap.planning.documents import dumps
from clicomap.reporting.farm_flux import html_report, csv_report
from clicomap.assistant.farm_flux import is_candidate


def public_request(**changes):
    r = dict(mode='public', question='장성 돈사 암모니아 배출속도를 알려줘',
             observation_id='piglet-2020-05-21', pollutant='NH3', temperature_basis='indoor',
             hours=None, period_note='', confirmed=True)
    return dict(r, **changes)


def test_frozen_sources_grain_missingness_and_quality_flags():
    d = load_farm_flux(); obs = d['records']['observations']
    assert len(obs) == len({o['id'] for o in obs}) == 39
    assert sum(o['group']=='piglet' for o in obs) == 20
    assert all(o['exact_measurement_hours'] is None for o in obs)
    assert d['audit']['missing_outlet_counts'] == {'NH3':0,'TSP':4,'PM10':3,'PM2.5':4}
    assert d['audit']['pm_fraction_inversions'] == 2
    assert obs[0]['raw_cells'][22] == '123.81'
    assert obs[0]['concentrations']['NH3']['reported_annualized_ef_kg_head_year'] == .91
    assert d['records']['intervention_references'][0]['nh3_mass_reduction_kg'] is None
    assert d['records']['intervention_references'][0]['reported_overall_reduction_pct'] != pytest.approx(
        d['records']['intervention_references'][0]['arithmetic_mean_phase_reduction_pct'])
    assert d['records']['intervention_references'][1]['reported_p_value'] == .55
    root = Path(__file__).resolve().parents[1]
    for s in d['manifest']['sources']:
        p = root/s['path']
        if p.exists():
            assert sha256(p.read_bytes()).hexdigest() == s['sha256']


def test_gas_and_particle_units_temperature_pressure_sign_and_missing():
    assert flux('NH3',1.,0.,1.,0.,101.325)['kg_h'] == pytest.approx(17.031/22.414*1e-6)
    assert flux('PM2.5',1000.,0.,1000.)['kg_h'] == pytest.approx(.001)
    cold = flux('NH3',100.,1.,2.,0.,101.325)['kg_h']
    assert flux('NH3',100.,1.,2.,0.,50.6625)['kg_h'] == pytest.approx(cold/2)
    assert flux('NH3',100.,1.,2.,40.,101.325)['kg_h'] == pytest.approx(cold*273.15/313.15)
    assert flux('PM10',1000.,12.,2.)['kg_h'] < 0
    assert flux('NH3',0.,None,2.,25.,101.325)['kg_h'] is None
    assert flux('NH3',100.,0.,2.,None,101.325)['missing'] == ['temperature']


@pytest.mark.parametrize('args', [('NH3',True,0,1,25,101), ('PM2.5',-1,0,1,None,None),
    ('NH3',1,0,float('nan'),25,101), ('NH3',1,0,1,-273.15,101), ('NH3',1,0,1,25,0),
    ('NH3',1,0,1,25,float('inf')), ('NOx',1,0,1,None,None)])
def test_reject_invalid_physical_inputs(args):
    with pytest.raises(ValueError):
        flux(*args)


def test_public_visit_preserves_original_ef_and_discloses_temperature_choice():
    data = load_farm_flux(); before = deepcopy(data)
    indoor = assess(data, public_request())
    outdoor = assess(data, public_request(temperature_basis='outdoor'))
    assert indoor['result']['kg_h'] == pytest.approx(flux('NH3',3394.,0.,13.87,27.9,100.4436)['kg_h'])
    assert outdoor['result']['kg_h'] > indoor['result']['kg_h']
    assert indoor['result']['published_annualized_ef_kg_head_year'] == .91
    assert indoor['result']['diagnostic_annualized_ef_kg_head_year'] != .91
    assert indoor['result']['period_mass_kg'] is None
    assert indoor['result']['actual_installation_paid_krw'] is None
    assert indoor['result']['causal_policy_reduction_kg'] is None
    assert data == before
    with pytest.raises(ValueError, match='온도 기준'):
        assess(data, public_request(temperature_basis=None))
    with pytest.raises(ValueError, match='전용 가정'):
        assess(data, public_request(hours=6.))
    d = assess(data, public_request(hours=6., period_note='관측시간 아님: 회차평균을6h 유지한다고 가정'))
    assert d['result']['period_mass_kg'] == pytest.approx(d['result']['kg_h']*6)


def test_public_missing_particle_measurement_remains_missing():
    d = assess(load_farm_flux(), public_request(observation_id='piglet-2020-06-05', pollutant='PM10', temperature_basis=None))
    assert d['result']['kg_h'] is None
    assert d['result']['published_annualized_ef_kg_head_year'] is None
    assert d['result']['diagnostic_annualized_ef_kg_head_year'] is None
    assert d['reference_snapshot']['concentrations']['PM10']['outlet'] is None


def test_same_period_pairing_averaging_bias_and_interval_split_invariance():
    data = load_farm_flux(); r = example_request(); before = deepcopy(r); d = assess(data,r)
    assert d['result']['base_mass_kg'] == pytest.approx(flux('NH3',16000.,0.,1.,25.,101.325)['kg_h'])
    assert d['result']['difference_kg'] < 0
    assert r == before
    averaged = deepcopy(r)
    for s in averaged['rows']:
        s['base_flow']=2000.;s['base_outlet']=6.
    assert assess(data,averaged)['result']['base_mass_kg'] == pytest.approx(d['result']['base_mass_kg']*1.5)
    split = deepcopy(r)
    split['rows'] = [dict(s,hours=s['hours']/2) for s in r['rows'] for _ in range(2)]
    assert assess(data,split)['result']['difference_kg'] == pytest.approx(d['result']['difference_kg'])


def test_missing_interval_cannot_be_compared_as_full_total_and_cost_is_independent():
    r = example_request();r['rows'][1]['policy_flow']=None
    r.update(base_cost_krw=50.,policy_cost_krw=100.,cost_note='동일2h 사료·전력의 설명용 가정')
    z = assess(load_farm_flux(),r)['result']
    assert z['hours'] == 2. and z['policy_covered_hours'] == 1.
    assert z['policy_known_subtotal_kg'] > 0
    assert z['policy_mass_kg'] is None and z['difference_kg'] is None
    assert z['base_mass_kg'] is not None
    assert z['scenario_cost_saving_krw'] == -50.
    assert z['actual_incremental_om_paid_krw'] is None and z['health_benefit_krw'] is None
    r['rows'][0]['policy_flow']=None
    z = assess(load_farm_flux(),r)['result']
    assert z['policy_known_subtotal_kg'] is None and z['policy_covered_hours'] == 0


@pytest.mark.parametrize('change', [{'confirmed':False}, {'extra':1}, {'rows':[]}, {'base_cost_krw':True},
    {'base_cost_krw':0.,'policy_cost_krw':0.,'cost_note':''}])
def test_invalid_comparison_request(change):
    with pytest.raises(ValueError):
        assess(load_farm_flux(),dict(example_request(),**change))


def test_escaped_portable_documents_preserve_full_input_and_signed_results():
    r = example_request();r['question']='=1+1 <script>alert(1)</script>'
    r['rows'][0]['label']='<img src=x onerror=1>'
    d = assess(load_farm_flux(),r)
    html = html_report(d)
    assert '<script>alert(1)</script>' not in html
    assert '&lt;script&gt;alert(1)&lt;/script&gt;' in html
    assert '<img src=x onerror=1>' not in html
    rows = list(csv.reader(io.StringIO(csv_report(d).removeprefix('\ufeff'))))
    assert json.loads(rows[1][2]) == d
    assert all(not row[2].startswith(('=','+','-','@')) for row in rows[1:])
    saved = json.loads(Path('data/farm_flux/2026-10-24/farm-flux-review.json').read_text(encoding='utf-8'))
    assert assess(load_farm_flux(), saved['request']) == saved


@pytest.mark.parametrize('scenario', [public_request(), example_request()])
def test_report_order_survives_sorted_json_roundtrip(scenario):
    d = assess(load_farm_flux(), scenario)
    restored = json.loads(dumps(d))
    assert html_report(d).encode('utf-8') == html_report(restored).encode('utf-8')
    assert csv_report(d).encode('utf-8') == csv_report(restored).encode('utf-8')


def test_conservative_question_route():
    assert is_candidate('양돈장의 환기 개선과 암모니아 배출을 비교해줘')
    assert is_candidate('저단백사료로 암모니아가 줄어들까')
    assert not is_candidate('교실 환기와 공기청정기')
    assert not is_candidate('암모니아 연료 선박 투자')
