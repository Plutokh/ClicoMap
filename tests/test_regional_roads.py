from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

import pytest

from clicomap.data_access.regional_roads import load_regional_roads, for_region, categories
from clicomap.data_access.road_activity import load_bundle, province_proxy
from clicomap.planning.road_observations import road_reference
from clicomap.planning.vehicle_cohorts import evaluate_cohorts
from clicomap.reporting import vehicle_cohort_report as report

ROOT=Path(__file__).resolve().parents[1]
BUNDLE=ROOT/'data/regional_roads/2026-10-22'


@pytest.fixture(scope='module')
def roads():
    return load_regional_roads()


def selection(roads):
    v,s,_=roads
    return next(r for r in v if r['id']=='BS-14-14'),next(r for r in s if r['id']=='BS-S42-1-6')


def reference(v,s,**overrides):
    args=dict(region='26110',vehicle_type='passenger_small',category='passenger',distance_km=1.5,
              fleet_fraction=.2,repetitions=2,transfer_note='합성 시나리오: 서로 다른 지점·기간과 차량군의 대표성 전용 가정',confirmed=True)
    args.update(overrides)
    return road_reference(v,s,**args)


def test_source_hashes_scope_and_no_fleet_join(roads):
    audit=json.loads((BUNDLE/'audit.json').read_text(encoding='utf-8'))
    for name,digest in audit['outputs'].items():
        assert sha256((BUNDLE/name).read_bytes()).hexdigest()==digest
    volumes,speeds,_=roads
    assert len(volumes)==18855 and len(speeds)==5676
    assert len({v['id'] for v in volumes})==len(volumes)
    assert audit['class_total_mismatches']==[]
    assert {r['region_code'] for r in volumes}=={'26','27','28'}
    assert all(not r['fuel_matched'] and not r['model_month_matched'] for r in audit['regions'])
    assert len(for_region(volumes,'11110'))==0
    # Same road number/direction has distinct sections in the official payload.
    sections=[r for r in speeds if r['id'].startswith('DG-S128-1-') and r['window']=='06시']
    assert len(sections)==2 and sections[0]['location']!=sections[1]['location']


def test_observed_counts_independent_distance_math_and_immutability(roads):
    v,s=selection(roads); before=deepcopy((v,s))
    assert v['passenger']==141 and s['speed_kmh']==30.9
    r=reference(v,s)
    assert r['reference_total_vkt_km']==pytest.approx(84.6)  # 141 passes × 1.5 km × .2 × 2 windows.
    assert r['reference_speed_bins']==[dict(speed_kmh=30.9,vkt_share=1.)]
    assert r['provenance']['fleet_vkt_observed'] is False
    assert r['provenance']['fuel_model_month_join_verified'] is False
    assert r['provenance']['point_link_time_join_verified'] is False
    assert (v,s)==before
    r['provenance']['volume_observation']['passenger']=999
    assert v['passenger']==141


def test_survey_hours_zero_is_not_observed_zero(roads):
    volumes,speeds,_=roads
    outside=next(r for r in volumes if r.get('observation_status')=='outside_or_unverified_survey_hours' and r['total']==0)
    _,s=selection(roads)
    with pytest.raises(ValueError,match='조사시간'):
        reference(outside,s,category='total')
    observed=next(r for r in volumes if r.get('observation_status')=='within_verified_hours' and r['total']==0)
    assert reference(observed,s,category='total')['reference_total_vkt_km']==0


@pytest.mark.parametrize('override',[
    {'region':'27110'}, {'distance_km':None}, {'distance_km':float('nan')},
    {'fleet_fraction':1.01}, {'repetitions':1.5}, {'confirmed':False}, {'transfer_note':''},
    {'category':'bus_large'},
])
def test_refuses_unproven_or_incompatible_inputs(roads,override):
    v,s=selection(roads)
    with pytest.raises(ValueError): reference(v,s,**override)


def test_speed_missing_zero_and_wrong_vehicle_are_not_clipped(roads):
    v,s=selection(roads)
    for value in (None,0,121):
        bad={**s,'speed_kmh':value}
        with pytest.raises(ValueError): reference(v,bad)
    with pytest.raises(ValueError,match='불명확'):
        reference(v,{**s,'quality_note':'원문 41.2. 표기 미확인'})
    with pytest.raises(ValueError,match='버스'):
        reference(v,s,vehicle_type='bus_large',category='total')
    bus=next(r for r in roads[1] if r['speed_vehicle_scope']=='bus')
    with pytest.raises(ValueError,match='승용차'):
        reference(v,bus)


def test_broad_classes_and_ts_average_remain_separate(roads):
    volumes,_,_=roads
    dg=next(r for r in volumes if r['class_scheme']=='daegu_combined_taxi')
    assert categories(dg,'passenger_small')['passenger']=='승용차·택시 합산'
    assert 'bus_large' not in categories(dg,'passenger_small')
    _,activity,_=load_bundle()
    proxy=province_proxy(activity,'26110',2024,'passenger_small','diesel')
    assert proxy['status']=='survey_proxy'
    assessment=json.loads((BUNDLE/'join_assessment.json').read_text(encoding='utf-8'))
    assert assessment['no_independence_join'] is True
    assert assessment['model_connection']['public_fleet_age_fuel_join_available'] is False


def test_actual_source_bridge_cohort_report_and_replay(roads):
    v,s=selection(roads); ref=reference(v,s,transfer_note='<script>source note</script>')
    source,_,versions=load_bundle()
    cohort=dict(id='가정 차량군',vehicle_type='passenger_small',fuel='diesel',model_month='2010-01',ambient_temperature_c=15.,
                reference_total_vkt_km=ref['reference_total_vkt_km'],reference_speed_bins=ref['reference_speed_bins'],
                policy_total_vkt_km=60.,policy_speed_bins=[dict(speed_kmh=40.,vkt_share=1.)],
                activity_basis=ref['activity_basis'],assumption_note=ref['assumption_note'],device_basis='추가 장치 미적용 가정',
                device_reduction_fraction={'NOx':0.,'PM2.5':0.},road_observation_provenance=ref['provenance'])
    result=evaluate_cohorts([cohort],source['factors'],inventory_year=2026,assumptions_confirmed=True)
    assert result['ambient_pm25_change'] is None and result['health_benefit'] is None
    assert result['policy_effect_validated'] is False
    used={x for r in result['rows'] for x in r['factor_ids']}
    record=report.freeze(result,dict(label='부산 중구 · 조건부 관측 패턴'),{**versions,'regional_roads':roads[2]},
                         [r for r in source['factors'] if r['id'] in used])
    assert evaluate_cohorts(record['result']['cohorts'],record['factors'],inventory_year=2026,assumptions_confirmed=True)==result
    html=report.report_html(record)
    assert '관측값·대용값·가정 구분' in html and '84.6' in html
    assert '<script>source note</script>' not in html and '&lt;script&gt;' in html
    assert 'conditional_road_transfer' in report.results_csv(record).decode('utf-8-sig')
    # Provenance fields in downloadable CSV obey the same formula-escape rule as cohort names.
    result['cohorts'][0]['road_observation_provenance']['volume_observation']['id']='=1+2'
    escaped=report.freeze(result,dict(label='test'),versions,record['factors'])
    assert "'=1+2" in report.results_csv(escaped).decode('utf-8-sig')


def test_changed_bundle_is_rejected(tmp_path):
    import shutil
    for name in ('audit.json','volume_records.csv','speed_records.csv','source_manifest.json','join_assessment.json'):
        shutil.copyfile(BUNDLE/name,tmp_path/name)
    with (tmp_path/'volume_records.csv').open('a',encoding='utf-8') as f: f.write('\n')
    with pytest.raises(ValueError,match='해시'):load_regional_roads(tmp_path)
