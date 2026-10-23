"""Unit boundaries, extrapolation refusal and reproducible scenario evidence."""
from copy import deepcopy
import csv
from hashlib import sha256
from io import StringIO
import json

import pytest

from clicomap.data_access.matched_cases import load_cases
from clicomap.data_access.power_boundary import BUNDLE,ROOT,load_power_boundary
from clicomap.planning.documents import dumps
from clicomap.planning.energy_profiles import (compare_power,consumption_factor,
    integrate_fuel,interpolate_sfoc,nara_curve_coverage)
from clicomap.reporting.energy_profiles import html_report,csv_report


@pytest.fixture(scope='module')
def data():return load_power_boundary()


@pytest.fixture(scope='module')
def cases():return {c['id']:c for c in load_cases()['cases']}


def test_source_boundaries_and_all_frozen_raw_hashes(data):
    assert data['audit']['new_documents']==7
    assert len(data['power']['factors'])==21
    assert data['power']['national_grid_factor'] is None
    assert data['power']['marginal_grid_factor'] is None
    assert data['engine']['edition']=='2nd Edit. Dec. 2022'
    assert data['engine']['operating_domain']==[.25,1.]
    assert len(data['engine']['points'])==6
    assert data['inventory']['records']==46709
    assert data['inventory']['duplicate_keys']==0
    assert not data['inventory']['usable_as_grid_factor']
    assert data['inventory']['null_counts_by_column']['13']==6755
    assert any(p['pollutants']['PM2.5']['blank_records']>0 for p in data['inventory']['energy_industry'])
    assert sum(p['pollutants']['NOx']['known_sum_kg_yr'] for p in data['inventory']['energy_industry'])==pytest.approx(49632738.75114)
    for s in data['sources'].values():
        path=ROOT/s['path']
        if path.exists():assert sha256(path.read_bytes()).hexdigest()==s['sha256']


def test_corrupt_evidence_refused(tmp_path):
    for p in BUNDLE.iterdir():
        if p.is_file():(tmp_path/p.name).write_bytes(p.read_bytes())
    (tmp_path/'power_factors.json').write_text('{}',encoding='utf-8')
    with pytest.raises(ValueError,match='해시'):load_power_boundary(tmp_path)


def test_consumption_boundary_thousand_and_supply_loss_once(data):
    p=data['power']['factors'][0]
    assert consumption_factor(p,'NOx',1)==.462/1000
    assert consumption_factor(p,'PM2.5',.8)==pytest.approx(.011/1000/.8)
    assert consumption_factor(p,'NOx',.5)==2*consumption_factor(p,'NOx',1)


def test_heat_grid_comparison_requires_service_and_returns_break_even(data,cases):
    c=cases['gangneung_2017'];original=deepcopy(c);ids=['kei21_coal_0','kei21_lng_cc_6']
    with pytest.raises(ValueError):compare_power(c,data,ids,delivery_ratio=.94)
    with pytest.raises(ValueError,match='서비스'):compare_power(c,data,ids,delivery_ratio=.94,confirmed=True)
    d=compare_power(c,data,ids,delivery_ratio=.94,confirmed=True,service_equivalent=True)
    nox,_,pm,_=d['rows']
    assert nox['onsite_replaced_kg']==pytest.approx(4782.9/1000*5.46)
    assert pm['upstream_kg']==pytest.approx(5852*.011/1000/.94)
    assert pm['net_replaced_kg']==pytest.approx(4782.9/1000*.072-5852*.011/1000/.94)
    assert pm['break_even_consumption_kg_kwh']==pytest.approx(.3443688/5852)
    assert c==original and c['parameters']!=[]
    assert all(d[k] is None for k in ('npv_krw','cost_per_kg_krw','health_benefit_krw'))
    assert not d['causal_effect_verified']
    # A more polluting electricity scenario must preserve a signed increase.
    altered=deepcopy(data);altered['power']['factors'][0]['pm25_kg_mwh']=100
    negative=compare_power(c,altered,[ids[0]],delivery_ratio=1,confirmed=True,service_equivalent=True)
    assert negative['rows'][1]['net_replaced_kg']<0


def test_shore_year_and_electric_shaft_conversion_not_double_counted(data,cases):
    c=cases['nara_2019_2023']
    d=compare_power(c,data,['kei21_lng_cc_6'],delivery_ratio=.94,confirmed=True,year=2023,generator_efficiency=.9)
    r=d['rows'][0]
    assert r['electricity_kwh']==462204
    assert r['onsite_replaced_kg']==pytest.approx(462204/.9*.00814)
    assert r['upstream_kg']==pytest.approx(462204*.131/1000/.94)
    assert r['net_replaced_kg']==pytest.approx(462204/.9*.00814-462204*.131/1000/.94)
    assert d['missing'] and len(d['rows'])==1
    assert d['case']==c and d['case'] is not c
    with pytest.raises(ValueError):compare_power(c,data,['kei21_lng_cc_6'],delivery_ratio=1,confirmed=True,year=2024)
    with pytest.raises(ValueError,match='열병합'):compare_power(c,data,['kei22_lng_chp'],delivery_ratio=1,confirmed=True)


@pytest.mark.parametrize('ratio',[0,-1,1.01,float('nan'),True,None])
def test_supply_invalid(data,ratio):
    with pytest.raises(ValueError):consumption_factor(data['power']['factors'][0],'NOx',ratio)


def test_partial_load_interpolation_and_equal_energy_different_fuel(data):
    curve=data['engine']
    assert interpolate_sfoc(curve,.25)==236.4
    assert interpolate_sfoc(curve,.625)==pytest.approx((204.4+190.5)/2)
    kwargs=dict(rated_shaft_kw=805,efficiency=.94,fuel_density_kg_l=.8504,fuel_price_krw_l=1558,confirmed=True)
    half=integrate_fuel(curve,[dict(load_fraction=.5,hours=2)],**kwargs)
    full=integrate_fuel(curve,[dict(load_fraction=1,hours=1)],**kwargs)
    assert half['totals']['shaft_kwh']==full['totals']['shaft_kwh']==805
    assert half['totals']['fuel_kg']==pytest.approx(805*.2044)
    assert full['totals']['fuel_kg']==pytest.approx(805*.188)
    assert half['totals']['fuel_kg']>full['totals']['fuel_kg']
    assert half['totals']['electric_kwh']==pytest.approx(805*.94)
    split=integrate_fuel(curve,[dict(load_fraction=.5,hours=1)]*2,**kwargs)
    assert split['totals']==half['totals']
    assert half['nox_kg'] is None and half['pm25_kg'] is None


@pytest.mark.parametrize('load',[.17,.249,1.1,0,True,float('nan')])
def test_no_extrapolation_or_overload(data,load):
    with pytest.raises(ValueError):interpolate_sfoc(data['engine'],load)


def test_nara_berth_below_curve_and_engine_not_matched(data):
    d=nara_curve_coverage(data['engine'])
    assert d['load_fraction']==pytest.approx(130/.94/805)
    assert not d['in_domain'] and not d['matched_engine_verified']
    assert d['fuel_l_h'] is None


def test_report_escape_csv_round_trip_and_no_missing_as_zero(data,cases):
    d=compare_power(cases['gangneung_2017'],data,['kei21_coal_0'],delivery_ratio=.94,confirmed=True,service_equivalent=True)
    d['case_name']='<script>alert(1)</script>'
    html=html_report(d,data['sources'])
    assert '<script>' not in html and '&lt;script&gt;' in html and 'kg/kWh소비' in html
    rows=list(csv.DictReader(StringIO(csv_report(d).lstrip('\ufeff'))))
    restored={k:json.loads(next(r['value_json'] for r in rows if r['field']==k)) for k in d if k!='rows'}
    restored['rows']=[json.loads(r['value_json']) for r in rows if r['record_type']=='result']
    assert dumps(restored)==dumps(d)
    assert json.loads(dumps(d))['npv_krw'] is None


def test_dashboard_flow_gates_and_downloads(tmp_path,monkeypatch):
    from streamlit.testing.v1 import AppTest
    # Native widget state is tested without loading unrelated regional models.
    # This journey renders six research panels and their source tables per run.
    # Keep all flow assertions while bounding execution independently of a cold
    # full-suite host's three-second default.
    app=AppTest.from_string('from clicomap.dashboard.energy_profiles import render\nrender()',default_timeout=15).run()
    assert not app.exception
    app.selectbox(key='ep_case').select('gangneung_2017').run()
    assert not [b for b in app.get('download_button') if b.key=='ep_power_json']
    app.checkbox(key='ep_confirm_gangneung_2017').check().run()
    assert any('서비스' in x.value for x in app.info)
    app.checkbox(key='ep_service').check().run()
    assert not app.exception
    assert len([b for b in app.get('download_button') if b.key=='ep_power_json'])==1
    app.checkbox(key='ep_fuel_enabled').check().run()
    app.checkbox(key='ep_fuel_confirm').check().run()
    assert not app.exception
    assert len([b for b in app.get('download_button') if b.key=='ep_fuel_json'])==1


def test_exported_examples_replay_current_code_and_evidence(data,cases):
    for cid,name in [('gangneung_2017','gangneung-power'),('nara_2019_2023','nara-power')]:
        saved=json.loads((BUNDLE/(name+'.json')).read_text(encoding='utf-8'))
        current=compare_power(cases[cid],data,['kei21_coal_0','kei21_lng_cc_6'],delivery_ratio=.94,
                              confirmed=True,service_equivalent=cid=='gangneung_2017')
        current['case_source_versions']=load_cases()['versions']
        assert saved==current
        assert (BUNDLE/(name+'.html')).read_text(encoding='utf-8')==html_report(current,{**load_cases()['sources'],**data['sources']})
    saved=json.loads((BUNDLE/'part-load-example.json').read_text(encoding='utf-8'))
    current=integrate_fuel(data['engine'],saved['assumptions']['segments'],confirmed=True,
                           **{k:saved['assumptions'][k] for k in ['rated_shaft_kw','efficiency','fuel_density_kg_l','fuel_price_krw_l']})
    current['source_versions']=data['versions']
    assert saved==current
