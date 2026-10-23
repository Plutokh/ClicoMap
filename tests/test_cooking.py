"""Concentration/mass distinctions, source preservation and conservative pathway accounting."""
from copy import deepcopy
import csv
from hashlib import sha256
import io
import json

import pytest

from clicomap.data_access.cooking import load_cooking,BUNDLE
from clicomap.planning.cooking import assess,example_request
from clicomap.planning.documents import dumps,fingerprint
from clicomap.reporting.cooking import summary,html_report,csv_report


@pytest.fixture
def data():return load_cooking()


def balance(**changes):
    r=example_request();r.update(mode='capture_balance',site_id=None,
        context_note='설명용 동일 구간의 PM2.5 가정. 실제 외부배출·국내 관측값으로 해석하지 않음.')
    s=dict(label='한 구간',evidence='가정',note='같은 조리구간의 조건별 물질수지 설명. 실측 자료 없음.')
    for prefix,capture in [('base',50.),('policy',80.)]:
        s.update({prefix+'_'+k:v for k,v in dict(generated_kg=1.,capture_pct=capture,duct_delivery_pct=100.,
            device_efficiency_pct=90.,efficiency_record_id=None).items()})
    s.update(changes);r['segments']=[s];return r


def test_source_coverage_conflicts_and_separate_costs(data):
    d=data['records']
    assert len(d['sites'])==5 and len(d['episodes'])==10 and len(d['pairs'])==30
    assert {(p['site_id'],p['campaign'],p['pollutant']) for p in d['pairs']}=={
        (s,c,p) for s in 'ABCDE' for c in (1,2) for p in ('PM25','PM10','TMP')}
    assert all(e['calendar_year'] is None and not e['gas_reference_basis_verified'] for e in d['episodes'])
    e=next(e for e in d['episodes'] if e['id']=='E-2')
    assert (e['sampling_month_day'],e['cleaning_month_day'],e['duct_flow_m3_s'],e['sampling_minutes'])==('11-21','10-03',2.1,30)
    a=next(s for s in d['sites'] if s['id']=='A')
    assert (a['tables'],a['connected_tables'],a['table1_device_capacity_m3_h'])==(39,8,5400)
    assert len(d['conflicts'])==5
    costs={r['id']:r for r in d['cost_references']}
    assert len(costs)==5 and costs['esp-catalyst']['installation_reference_krw']==20000000
    assert costs['esp-catalyst-autoclean']['installation_reference_krw']==40000000
    assert costs['esp-catalyst-autoclean']['annual_maintenance_reference_krw'] is None
    assert all(not c['paid_invoice_available'] and c['matched_field_site'] is None and c['price_basis_year'] is None for c in costs.values())


def test_observation_aggregates_are_different_estimands(data):
    doc=assess(data,example_request());x=doc['result']
    assert x['selected_pairs']==10 and x['selected_sites']==5
    assert x['mean_published_device_concentration_reduction_pct']==pytest.approx(75.09)
    assert x['selected_inlet_concentration_sum_mg_m3']==pytest.approx(221.2)
    assert x['selected_outlet_concentration_sum_mg_m3']==pytest.approx(24.92)
    assert x['rounded_concentration_ratio_of_sums_pct']==pytest.approx(88.73417721518987)
    assert x['reported_all_sites_conclusion_pct']==88.7
    assert x['actual_observed_mass_removed_kg'] is None and x['causal_outdoor_pm_reduction_kg'] is None
    assert x['actual_installation_paid_krw'] is None and x['health_benefit_krw'] is None
    assert not doc['actual_policy_effect_verified'] and not doc['mass_efficiency_from_source_verified']


def test_table_reported_values_not_overwritten_by_rounded_ratios(data):
    req=example_request();req['site_id']='D'
    doc=assess(data,req);a,b=doc['rows']
    assert a['reported_device_concentration_reduction_pct']==39.6
    assert a['recalculated_rounded_concentration_reduction_pct']==50
    assert a['reported_minus_recalculated_pp']==pytest.approx(-10.4)
    assert b['reported_device_concentration_reduction_pct']==94.4
    req['site_id']='E';doc=assess(data,req)
    assert doc['rows'][1]['reported_device_concentration_reduction_pct']==24.4
    assert doc['result']['reported_all_sites_conclusion_pct']==88.7


def test_other_particulates_remain_separate(data):
    req=example_request();req.update(site_id='E',pollutant='PM10')
    rows=assess(data,req)['rows']
    assert [(r['inlet_mg_m3'],r['outlet_mg_m3']) for r in rows]==[(13.3,1.3),(15.6,11.9)]
    req['pollutant']='TMP';doc=assess(data,req)
    assert doc['result']['selected_pairs']==2 and doc['result']['reported_all_sites_conclusion_pct'] is None


def test_independent_hood_gain_with_same_device_efficiency(data):
    doc=assess(data,balance());a=doc['rows'][0]['base'];b=doc['rows'][0]['policy']
    # Of1kg, baseline leaves500g bypass+50g remainder; improved hood200g+80g.
    assert a['uncaptured_kg']==pytest.approx(.5) and a['device_outlet_kg']==pytest.approx(.05)
    assert b['uncaptured_kg']==pytest.approx(.2) and b['device_outlet_kg']==pytest.approx(.08)
    assert doc['result']['conditional_untreated_pathway_change_kg']==pytest.approx(.27)
    assert doc['result']['outdoor_released_mass_kg'] is None


def test_four_path_partition_conserves_mass_and_generation_can_change(data):
    r=balance(base_generated_kg=10.,base_capture_pct=60.,base_duct_delivery_pct=75.,base_device_efficiency_pct=80.,
        policy_generated_kg=8.,policy_capture_pct=50.,policy_duct_delivery_pct=50.,policy_device_efficiency_pct=50.)
    doc=assess(data,r);a=doc['rows'][0]['base'];b=doc['rows'][0]['policy']
    assert [a[k] for k in ('uncaptured_kg','duct_retained_kg','device_collected_kg','device_outlet_kg')]==pytest.approx([4,1.5,3.6,.9])
    assert [b[k] for k in ('uncaptured_kg','duct_retained_kg','device_collected_kg','device_outlet_kg')]==pytest.approx([4,2,1,1])
    for x in (a,b):assert x['retained_total_kg']+x['untreated_pathway_kg']==pytest.approx(x['generated_kg'])
    assert doc['result']['conditional_untreated_pathway_change_kg']==pytest.approx(-.1)


def test_deterioration_negative_and_conditional_cost_not_roi(data):
    r=balance(policy_capture_pct=20.);r.update(incremental_cost_krw=10000,cost_note='범위1구간·2026년·세금포함 가정. 실측 아님.')
    x=assess(data,r)['result']
    assert x['conditional_untreated_pathway_change_kg']==pytest.approx(-.27) and x['conditional_cost_per_positive_kg'] is None
    r=balance();r.update(incremental_cost_krw=2700,cost_note='범위1구간·가격시점2026년 가정 비용')
    x=assess(data,r)['result']
    assert x['conditional_cost_per_positive_kg']==pytest.approx(10000) and x['full_net_benefit_krw'] is None


def test_efficiency_transfer_requires_separate_ack_and_matching_particle(data):
    r=balance(policy_device_efficiency_pct=None,policy_efficiency_record_id='E-2-PM25')
    with pytest.raises(ValueError,match='별도로'):assess(data,r)
    r['efficiency_transfer_confirmed']=True;doc=assess(data,r);side=doc['rows'][0]['policy']
    assert side['input_resolved']['device_efficiency_pct']==24.4
    assert side['efficiency_reference']['id']=='E-2-PM25'
    assert doc['request']['segments'][0]['policy_device_efficiency_pct'] is None
    assert doc['result']['conditional_untreated_pathway_change_kg']==pytest.approx(-.2548)
    r['pollutant']='PM10'
    with pytest.raises(ValueError,match='입도'):assess(data,r)


def test_missing_inputs_do_not_become_zero_effects(data):
    r=balance(policy_capture_pct=None);doc=assess(data,r);x=doc['result']
    assert not x['complete'] and x['known_supported_segments']==0
    assert x['conditional_untreated_pathway_change_kg'] is None and x['known_untreated_change_subtotal_kg'] is None
    assert '효과0' in summary(doc)
    r['segments'].append(balance()['segments'][0]);doc=assess(data,r);x=doc['result']
    assert x['known_supported_segments']==1 and x['known_untreated_change_subtotal_kg']==pytest.approx(.27)
    assert x['conditional_untreated_pathway_change_kg'] is None and x['conditional_policy_device_collected_kg'] is None


def test_explicit_zero_is_valid_without_filling_missing(data):
    r=balance(base_generated_kg=0.,policy_generated_kg=0.)
    x=assess(data,r)['result'];assert x['complete'] and x['conditional_untreated_pathway_change_kg']==0
    r=balance(base_capture_pct=0.,policy_capture_pct=0.)
    x=assess(data,r)['result'];assert x['conditional_base_device_collected_kg']==0 and x['conditional_base_uncaptured_kg']==1


@pytest.mark.parametrize('key,value',[
    ('base_capture_pct',True),('policy_device_efficiency_pct',101),('policy_duct_delivery_pct',-1),
    ('base_generated_kg',float('nan')),('policy_generated_kg',float('inf')),('base_capture_pct','50'),('policy_efficiency_record_id','bad')])
def test_invalid_physical_inputs_rejected(data,key,value):
    with pytest.raises(ValueError):assess(data,balance(**{key:value}))


@pytest.mark.parametrize('key,value',[
    ('confirmed',False),('confirmed',1),('efficiency_transfer_confirmed',1),('mode','unsupported'),
    ('pollutant','PM25+PM10'),('site_id',[]),('segments',{}),('incremental_cost_krw',float('nan'))])
def test_invalid_request_or_unconfirmed(data,key,value):
    r=example_request();r[key]=value
    with pytest.raises(ValueError):assess(data,r)


def test_no_mixed_mode_or_ambiguous_manual_reference(data):
    r=balance();r['site_id']='A'
    with pytest.raises(ValueError):assess(data,r)
    r=balance(policy_efficiency_record_id='A-1-PM25');r['efficiency_transfer_confirmed']=True
    with pytest.raises(ValueError,match='동시에'):assess(data,r)
    r=example_request();r['segments']=[balance()['segments'][0]]
    with pytest.raises(ValueError):assess(data,r)
    r=balance();r['incremental_cost_krw']=0
    with pytest.raises(ValueError):assess(data,r)


def test_sources_requests_and_reports_are_isolated(data):
    original=deepcopy(data);req=balance();before=deepcopy(req);doc=assess(data,req)
    assert data==original and req==before
    doc['reference_snapshot']['sites'][0]['connected_tables']=999;doc['rows'][0]['input_snapshot']['note']='changed'
    assert data==original and req==before


def test_safe_reports_include_exact_replay_and_separate_costs(data):
    r=example_request();r['question']='<script>alert(1)</script> =SUM(1)'
    doc=assess(data,r);doc['source_snapshot']['sources'][0]['url']='javascript:alert(1)'
    h=html_report(doc)
    assert '<script>' not in h and 'href="javascript:' not in h and '&lt;script&gt;' in h
    assert '자동세척' in h and '실제지급' in h
    rows=list(csv.DictReader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
    assert json.loads(rows[0]['value_json'])==doc
    assert len([r for r in rows if r['section']=='separate_cost_reference'])==5
    assert all(r['value_json'].startswith('{') for r in rows)
    replay=assess(data,json.loads(dumps(doc))['request'])
    assert replay['result']==doc['result'] and replay['rows']==doc['rows']
    assert fingerprint(replay)==fingerprint(assess(data,r))


def test_frozen_hash_failure_and_default_export_replay(data,tmp_path):
    for name in ('records.json','source_manifest.json','audit.json'):(tmp_path/name).write_bytes((BUNDLE/name).read_bytes())
    with (tmp_path/'records.json').open('ab') as out:out.write(b' ')
    with pytest.raises(ValueError,match='해시'):load_cooking(tmp_path)
    doc=assess(data,example_request())
    assert (BUNDLE/'cooking-review.json').read_text('utf-8')==dumps(doc)+'\n'
    assert (BUNDLE/'cooking-review.html').read_text('utf-8')==html_report(doc)
    assert (BUNDLE/'cooking-review.csv').read_bytes()==csv_report(doc).encode('utf-8')
    for name,digest in data['audit']['outputs'].items():assert sha256((BUNDLE/name).read_bytes()).hexdigest()==digest


def test_conservative_question_routing():
    from clicomap.assistant.cooking import is_candidate
    assert is_candidate('음식점 조리매연과 후드 포집을 개선하면?')
    assert is_candidate('주방의 미세먼지를 집진기로 줄이고 싶다')
    assert not is_candidate('학교 교실 실내 청정기를 운전하고 싶다')
    assert not is_candidate('강남구에서 이틀 차량 통행을 규제해줘')
