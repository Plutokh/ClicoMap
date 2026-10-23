"""Source grains, nonlinear scaling, missing coverage and physical endpoint boundaries."""
from copy import deepcopy
from hashlib import sha256
import csv
import io
import json

import pytest

from clicomap.data_access.road_dust import ROOT,BUNDLE,load_road_dust
from clicomap.planning.road_dust import assess,example_request
from clicomap.reporting.road_dust import html_report,csv_report,summary
from clicomap.assistant.road_dust import is_candidate


@pytest.fixture
def data():return load_road_dust()


def dry_request():
    r=example_request();r.update(mode='dry_ef',route_id=None,segments=[dict(label='가상 건조 구간',vkt=10000.,
        base_silt_g_m2=.2,policy_silt_g_m2=.1,mean_weight_mg=2.5,mean_speed_kph=30.,dry_paved=True,
        evidence='가정',note='설명용 수치·건조·노면·일반교통·평균중량 가정. 현장 관측 없음.')],
        context_note='설명용 건조 포장도로의 미국 경험식 전용 가정. 국내 현장 검증 없음.')
    return r


def test_source_units_counts_and_untouched_raw(data):
    assert len(data['records']['trips'])==15
    context=data['records']['collection_context']
    assert context['reported_design_visits_per_road']==8
    assert context['tabulated_visits_by_road']=={'nambu':7,'sillim':8}
    assert context['reported_collection_kg']==310 and context['reported_silt_kg']==139
    assert '부피' in context['particle_analysis']
    assert '별표' in data['records']['trips'][0]['note']
    assert len(data['records']['exclusions'])==3
    assert data['records']['dry_paved_ef']['source_quality_ratings']['PM25'].startswith('D')
    for s in data['manifest']['sources']:
        p=ROOT/s['path']
        if p.exists():assert sha256(p.read_bytes()).hexdigest()==s['sha256']


def test_collection_is_not_observed_pm_mass_or_traffic_vkt(data):
    d=assess(data,example_request());x=d['result']
    assert x['visits']==15 and x['observed_cleaning_vehicle_km']==667
    assert x['observed_collected_silt_kg']==139
    assert x['collected_silt_g_per_cleaning_km']==pytest.approx(208.39580209895)
    assert x['study_design_coverage_verified'] is False
    for key in ('proxy_geometric_pm10_kg','proxy_geometric_pm25_kg','actual_observed_pm10_capture_kg',
                'actual_observed_pm25_capture_kg','causal_pm10_reduction_kg','conditional_resuspended_pm10_change_kg'):
        assert x[key] is None
    assert all(row['proxy_geometric_pm10_kg'] is None for row in d['rows'])


def test_explicit_density_proxy_and_different_aggregation_estimands(data):
    r=example_request();r['uniform_density_confirmed']=True
    x=assess(data,r)['result']
    assert x['proxy_geometric_pm10_kg']==pytest.approx(32.872)
    assert x['proxy_geometric_pm25_kg']==pytest.approx(9.321)
    assert x['proxy_pm10_g_per_total_cleaning_km']==pytest.approx(49.28335832083958)
    assert x['published_row_mean_estimated_pm10_g_km']==pytest.approx(51.35333333333334)
    assert x['reported_all_roads_mean_pm10_g_km']==51.4
    assert x['proxy_pm25_g_per_total_cleaning_km']==pytest.approx(13.974512743628186)
    assert x['published_row_mean_estimated_pm25_g_km']==pytest.approx(14.533333333333333)
    assert x['reported_all_roads_mean_pm25_g_km']==14.5
    assert x['actual_observed_pm25_capture_kg'] is None and x['causal_pm25_reduction_kg'] is None
    r['route_id']='nambu';x=assess(data,r)['result']
    assert (x['visits'],x['observed_cleaning_vehicle_km'],x['observed_collected_silt_kg'])==(7,297,63)
    r['route_id']='sillim';x=assess(data,r)['result']
    assert (x['visits'],x['observed_cleaning_vehicle_km'],x['observed_collected_silt_kg'])==(8,370,76)


def test_nonlinear_silt_scaling_and_exact_mass_unit_conversion(data):
    r=dry_request();d=assess(data,r);x=d['result'];row=d['rows'][0]
    assert row['mean_weight_short_ton']==pytest.approx(2500/907.18474)
    assert x['conditional_policy_pm10_kg']/x['conditional_base_pm10_kg']==pytest.approx(.5**.91)
    assert x['conditional_policy_pm10_kg']/x['conditional_base_pm10_kg']!=pytest.approx(.5)
    assert x['conditional_resuspended_pm25_change_kg']/x['conditional_resuspended_pm10_change_kg']==pytest.approx(.15/.62)
    assert d['korea_emission_model_validated'] is False
    s=r['segments'][0];s.update(vkt=1000.,base_silt_g_m2=1.,policy_silt_g_m2=1.,mean_weight_mg=1.81436948)
    d=assess(data,r)
    assert d['rows'][0]['mean_weight_short_ton']==2
    assert d['result']['conditional_base_pm10_kg']==pytest.approx(.62*2**1.02)
    assert d['result']['conditional_resuspended_pm10_change_kg']==0


def test_weight_response_and_no_invented_speed_function(data):
    r=dry_request();a=assess(data,r)['result']
    r['segments'][0]['mean_weight_mg']=5.;r['segments'][0]['mean_speed_kph']=80.
    b=assess(data,r)['result']
    assert b['conditional_base_pm10_kg']/a['conditional_base_pm10_kg']==pytest.approx(2**1.02)
    r['segments'][0]['mean_speed_kph']=10.
    assert assess(data,r)['result']['conditional_base_pm10_kg']==b['conditional_base_pm10_kg']


@pytest.mark.parametrize('changes',[
    {'base_silt_g_m2':None},{'policy_silt_g_m2':.02},{'base_silt_g_m2':401.},
    {'mean_weight_mg':1.},{'mean_weight_mg':40.},{'mean_speed_kph':89.},{'dry_paved':False},{'vkt':None},
])
def test_missing_or_outside_support_is_not_zero_summed(data,changes):
    r=dry_request();good=assess(data,r)['result']['conditional_resuspended_pm10_change_kg']
    r['segments'].append(deepcopy(r['segments'][0]));r['segments'][1].update(changes)
    d=assess(data,r);x=d['result']
    assert x['complete'] is False and x['conditional_resuspended_pm10_change_kg'] is None
    assert x['known_pm10_change_subtotal_kg']==good
    assert x['known_supported_traffic_vkt']==10000
    assert d['rows'][1]['issues'] and d['rows'][1]['pm10_change_kg'] is None


def test_signed_increase_cost_ratio_and_unsecured_paid_outputs(data):
    r=dry_request();r.update(incremental_cost_krw=10000.,cost_note='설명용 추가비용 가정·같은기간·세금포함')
    d=assess(data,r);x=d['result']
    assert x['conditional_cost_per_pm10_kg']==pytest.approx(10000/x['conditional_resuspended_pm10_change_kg'])
    r['segments'][0]['policy_silt_g_m2']=.3
    x=assess(data,r)['result']
    assert x['conditional_resuspended_pm10_change_kg']<0 and x['conditional_cost_per_pm10_kg'] is None
    for key in ('actual_installation_paid_krw','actual_incremental_om_paid_krw','causal_pm10_reduction_kg',
                'causal_pm25_reduction_kg','ambient_pm25_change_ug_m3','health_benefit_krw','full_net_benefit_krw'):
        assert x[key] is None


def test_no_supported_segments_does_not_report_zero_effect(data):
    r=dry_request();r['segments'][0]['dry_paved']=False
    d=assess(data,r);x=d['result']
    assert x['known_supported_segments']==0
    assert x['known_pm10_change_subtotal_kg'] is None and x['known_pm25_change_subtotal_kg'] is None
    assert '부분 소계 모두 미산출' in summary(d)


@pytest.mark.parametrize('changes',[
    {'confirmed':False},{'confirmed':1},{'uniform_density_confirmed':1},{'route_id':None},
    {'mode':'other'},{'question':''},{'context_note':''},{'context_note':'x'*4001},
    {'incremental_cost_krw':0},{'incremental_cost_krw':-1},{'segments':[{}]},
])
def test_request_validation(data,changes):
    r=example_request();r.update(changes)
    with pytest.raises(ValueError):assess(data,r)


@pytest.mark.parametrize('changes',[
    {'vkt':-1},{'vkt':True},{'vkt':float('nan')},{'mean_weight_mg':float('inf')},
    {'dry_paved':1},{'note':''},{'evidence':'실측확정'},
])
def test_segment_validation(data,changes):
    r=dry_request();r['segments'][0].update(changes)
    with pytest.raises(ValueError):assess(data,r)


def test_modes_cannot_silently_transfer_cleaning_facts_to_traffic(data):
    r=dry_request();r['route_id']='all'
    with pytest.raises(ValueError):assess(data,r)
    r['route_id']=None;r['uniform_density_confirmed']=True
    with pytest.raises(ValueError):assess(data,r)


def test_reports_roundtrip_isolated_escaped_and_hash_gated(data,tmp_path):
    d=assess(data,example_request())
    assert json.loads((BUNDLE/'road-dust-review.json').read_text('utf-8'))==d
    assert (BUNDLE/'road-dust-review.html').read_bytes()==html_report(d).encode()
    assert (BUNDLE/'road-dust-review.csv').read_bytes()==csv_report(d).encode()
    for doc in (d,assess(data,dry_request())):
        restored=json.loads(json.dumps(doc,sort_keys=True))
        assert html_report(restored)==html_report(doc) and csv_report(restored)==csv_report(doc)
        row=next(csv.DictReader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
        assert json.loads(row['value_json'])==doc
    r=dry_request();r['question']='<script>bad</script>';r['segments'][0]['label']='=SUM(A1)'
    html=html_report(assess(data,r));assert '<script>bad</script>' not in html and '&lt;script&gt;' in html
    assert all(not cell.startswith(('=','+','-','@')) for row in csv.reader(io.StringIO(csv_report(assess(data,r)).lstrip('\ufeff'))) for cell in row)
    data['records']['trips'].clear();r['segments'].clear()
    assert len(d['rows'])==15 and len(d['reference_snapshot']['trips'])==15
    for name in ('records.json','source_manifest.json','audit.json'):(tmp_path/name).write_bytes((BUNDLE/name).read_bytes())
    (tmp_path/'records.json').write_text('{}',encoding='utf-8')
    with pytest.raises(ValueError,match='해시'):load_road_dust(tmp_path)


@pytest.mark.parametrize('text,expected',[
    ('도로 청소를 늘리면?',True),('재비산먼지 관리',True),('노면청소',True),('분진흡입차 도입',True),
    ('차량 통행 제한',False),('산업용 집진기',False),('암모니아 선박',False),
])
def test_conservative_candidate_routing(text,expected):assert is_candidate(text) is expected
