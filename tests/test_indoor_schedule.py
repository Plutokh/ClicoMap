"""Independent time integration, conservation and evidence-boundary acceptance."""
from copy import deepcopy
from hashlib import sha256
import csv
import io
import json
import math

import pytest

from clicomap.data_access.indoor_schedule import ROOT,BUNDLE,load_indoor_schedule
from clicomap.planning.indoor_schedule import assess,example_request
from clicomap.reporting.indoor_schedule import html_report,csv_report
from clicomap.assistant.indoor import is_candidate


@pytest.fixture
def data():return load_indoor_schedule()


@pytest.fixture
def request_data():
    r=example_request();r['confirmed']=True
    return r


def test_domestic_grain_metric_boundaries_and_frozen_sources(data):
    x=data['records']
    assert [h['experimental_volume_m3'] for h in x['houses']]==[86,84.5,79]
    assert [h['reported_table_ach50_h'] for h in x['houses']]==[4.8,2.3,1.7]
    assert [h['alternate_reported_ach50_h'] for h in x['houses']]==[4.8,2.1,1.8]
    assert all(h['natural_ach_h'] is None for h in x['houses'])
    assert [h['cadr_m3_h'] for h in x['chamber_cadr']]==pytest.approx([100.8,262.2,361.2,636])
    assert all(h['device_model'] is None and h['power_w'] is None for h in x['chamber_cadr'])
    costs=x['historical_costs']
    assert len(costs)==8 and sum(c['discontinued_as_reported_2023'] for c in costs)==7
    assert all(c['exact_power_w'] is None and c['actual_field_om_paid_krw'] is None for c in costs)
    assert costs[4]['historical_quality_flags'] and costs[1]['historical_quality_flags']
    assert data['audit']['quality']['matched_field_cost_and_performance']==0
    for s in data['manifest']['sources']:
        p=ROOT/s['path']
        if p.exists():assert sha256(p.read_bytes()).hexdigest()==s['sha256']


def test_continuous_state_semigroup_and_no_missing_to_zero(data,request_data):
    r=request_data;r['segments']=[r['segments'][0]];r['segments'][0]['hours']=8.
    d=assess(data,r)
    split=deepcopy(r);split['segments']=[deepcopy(r['segments'][0]) for _ in range(4)]
    for s in split['segments']:s['hours']=2.
    out=assess(data,split)
    for p in ('base','policy'):
        assert out['result'][p+'_mean_ug_m3']==pytest.approx(d['result'][p+'_mean_ug_m3'])
        assert out['result'][p+'_end_ug_m3']==pytest.approx(d['result'][p+'_end_ug_m3'])
        for a,b in zip(out['rows'],out['rows'][1:]):assert a[p+'_end_ug_m3']==b[p+'_initial_ug_m3']
    assert d['result']['base_kwh'] is None
    assert d['result']['energy_cost_saving_krw'] is None
    assert d['result']['health_benefit_krw'] is None
    assert d['result']['regional_pm25_reduction_kg'] is None
    assert d['actual_policy_effect_verified'] is False


def test_zero_loss_linear_accumulation_and_near_zero_limit(data,request_data):
    r=request_data;r['volume_m3']=100.;r['initial_ug_m3']=10.
    s=r['segments'][0];r['segments']=[s]
    s.update(hours=4.,outside_ug_m3=0.,source_ug_h=200.,deposition_h=0.,
             base_air_h=0.,policy_air_h=0.,base_cadr_m3h=0.,policy_cadr_m3h=0.)
    d=assess(data,r)['result']
    assert d['base_end_ug_m3']==pytest.approx(18.)
    assert d['base_mean_ug_m3']==pytest.approx(14.)
    s['deposition_h']=1e-12
    near=assess(data,r)['result']
    assert near['base_end_ug_m3']==pytest.approx(18.)
    assert near['base_mean_ug_m3']==pytest.approx(14.)


def test_variable_conditions_match_independent_rk4_and_conservation(data,request_data):
    r=request_data
    for i,s in enumerate(r['segments']):
        s.update(outside_ug_m3=[20.,75.,60.,15.][i],source_ug_h=[0.,250.,0.,600.][i],
                 base_air_h=[.1,.3,.8,.2][i],policy_air_h=[.5,.1,.4,1.][i],
                 base_penetration=.9,policy_penetration=.7)
    d=assess(data,r)
    v=r['volume_m3']
    for p in ('base','policy'):
        c=r['initial_ug_m3'];area=0.;occ_area=0.
        for s in r['segments']:
            a=s[p+'_air_h'];loss=a+s['deposition_h']+s[p+'_cadr_m3h']/v
            forcing=a*s[p+'_penetration']*s['outside_ug_m3']+s['source_ug_h']/v
            step=s['hours']/2000
            for _ in range(2000):
                f=lambda z:forcing-loss*z
                k1=f(c);k2=f(c+step*k1/2);k3=f(c+step*k2/2);k4=f(c+step*k3)
                new=c+step*(k1+2*k2+2*k3+k4)/6
                # Independent trapezoidal integral converges to the analytic integral.
                increment=(c+new)*step/2
                area+=increment
                if s['occupied']:occ_area+=increment
                c=new
        assert d['result'][p+'_end_ug_m3']==pytest.approx(c,abs=1e-8)
        assert d['result'][p+'_mean_ug_m3']==pytest.approx(area/8,abs=1e-5)
        assert d['result'][p+'_occupied_mean_ug_m3']==pytest.approx(occ_area/4,abs=1e-5)
        assert max(abs(row[p+'_balance_residual_ug']) for row in d['rows'])<1e-6


def test_average_cadr_is_not_the_schedule_and_worsening_is_preserved(data,request_data):
    for s in request_data['segments']:s['base_cadr_m3h']=150.
    d=assess(data,request_data)['result']
    assert d['base_mean_ug_m3']==pytest.approx(12.817377622571092)
    assert d['policy_mean_ug_m3']==pytest.approx(13.554865298115562)
    assert d['mean_reduction_ug_m3']<0
    assert d['policy_end_ug_m3']>2*d['base_end_ug_m3']


def test_no_occupants_has_no_occupied_average_but_keeps_concentration_state(data,request_data):
    for s in request_data['segments']:s['occupied']=False
    d=assess(data,request_data)
    assert d['result']['occupied_hours']==0
    assert d['result']['base_occupied_mean_ug_m3'] is None
    assert d['result']['occupied_exposure_reduction_ug_h_m3'] is None
    assert d['rows'][1]['policy_initial_ug_m3']==d['rows'][0]['policy_end_ug_m3']


def test_only_complete_power_and_explicit_tariff_produce_signed_cost(data,request_data):
    for s in request_data['segments']:s.update(base_power_w=10.,policy_power_w=20.)
    request_data.update(price_krw_kwh=200.,price_note='설명용 가정·세금포함정액·설비전체 W')
    d=assess(data,request_data)['result']
    assert d['base_kwh']==pytest.approx(.08) and d['policy_kwh']==pytest.approx(.16)
    assert d['energy_cost_saving_krw']==pytest.approx(-16.)
    request_data['segments'][0]['policy_power_w']=None
    assert assess(data,request_data)['result']['energy_cost_saving_krw'] is None
    request_data['price_note']=''
    with pytest.raises(ValueError):assess(data,request_data)


def test_house_volume_is_explicit_proxy_with_independent_initial_evidence(data,request_data):
    r=request_data
    r.update(reference_house_id='House A',volume_m3=86.,volume_evidence='대용값',initial_evidence='가정')
    before=deepcopy(r);prior=deepcopy(data)
    d=assess(data,r)
    assert d['selected_house_snapshot']['experimental_volume_m3']==86
    assert d['selected_house_snapshot']['natural_ach_h'] is None
    assert d['request']['segments'][0]['base_air_h']==.5
    assert r==before and data==prior
    r['volume_m3']=87.
    with pytest.raises(ValueError):assess(data,r)


@pytest.mark.parametrize('key,value',[('volume_m3',0.),('initial_ug_m3',True),
    ('volume_evidence','실측 검증완료'),('confirmed',False),('price_krw_kwh',float('nan'))])
def test_invalid_top_level_is_rejected(data,request_data,key,value):
    request_data[key]=value
    with pytest.raises(ValueError):assess(data,request_data)


@pytest.mark.parametrize('key,value',[('hours',0.),('hours',8761.),('base_air_h',True),
    ('policy_penetration',1.01),('occupied',1),('policy_cadr_m3h',float('inf')),('note','')])
def test_invalid_segment_is_rejected(data,request_data,key,value):
    request_data['segments'][0][key]=value
    with pytest.raises(ValueError):assess(data,request_data)


def test_report_replays_full_record_and_escapes_user_text(data,request_data):
    request_data['question']='<script>alert(1)</script>'
    request_data['segments'][0]['label']='=SUM(A1:A3)'
    d=assess(data,request_data)
    html=html_report(d)
    assert '<script>alert(1)</script>' not in html and '&lt;script&gt;' in html
    assert 'SHA256' in html and '2023' in html and 'actual_policy_effect_verified' in html
    rows=list(csv.reader(io.StringIO(csv_report(d).lstrip('\ufeff'))))
    assert json.loads(rows[1][2])==d
    assert all(not cell.startswith(('=','+','-','@')) for row in rows for cell in row)


@pytest.mark.parametrize('text,expected',[('교실 공기 청정기 운전',True),('실내 환기와 여과 비교',True),
    ('경로당 실내 정화',True),('산업용 보일러 가동',False),('미세먼지 줄이기',False)])
def test_explicit_indoor_routing(text,expected):
    assert is_candidate(text) is expected
