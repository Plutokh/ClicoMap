from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

import pytest

from clicomap.data_access.policy_research import load_research, attach_lengths, link_candidates, BUNDLE
from clicomap.data_access.regional_roads import load_regional_roads
from clicomap.planning.road_observations import road_reference
from clicomap.planning.policy_discovery import discover, research_plan
from clicomap.assistant.language import interpret


@pytest.fixture(scope='module')
def material():
    return load_research()


def test_frozen_artifacts_and_reused_sources(material):
    for name,digest in material['audit']['outputs'].items():
        payload=(BUNDLE/name).read_bytes()
        assert b'\r\n' not in payload  # Must survive Git's LF normalization on Windows.
        assert sha256(payload).hexdigest()==digest
    manifest=json.loads((BUNDLE/'source_manifest.json').read_text(encoding='utf-8'))
    assert sum(bool(s.get('reused')) for s in manifest['sources'])==4
    root=Path(__file__).resolve().parents[1]
    for row in manifest['sources']:
        path=root/row['local_path']
        if path.exists(): assert sha256(path.read_bytes()).hexdigest()==row['sha256']


def test_corridor_match_grain_not_volume_join(material):
    assert len(material['segments'])==262
    assert len({s['id'] for s in material['segments']})==262
    assert len({s['speed_id'] for s in material['matches']})==5676
    v,s,_=load_regional_roads()
    enriched=attach_lengths(s,material)
    assert sum('road_length_reference' in r for r in enriched)==material['audit']['speed_length_matched']
    ga=next(r for r in enriched if r['location'].startswith('가정로 · '))
    assert ga['source_length_km']==4.2
    assert ga['road_length_reference']['start']=='가현사거리'
    assert ga['road_length_reference']['source_page']=='250'
    # Same road name with conflicting boundaries stays unmatched (summary versus appendix).
    assert all('road_length_reference' not in r for r in enriched if r['location'].startswith('검단로 · '))
    assert 'road_length_reference' not in next(r for r in s if r['id']==ga['id'])
    # The repeated Daegu road number is deliberately not assigned a whole-corridor length.
    assert all('road_length_reference' not in r for r in enriched if r['id'].startswith('DG-S128-'))
    assert material['audit']['verified_point_link_time_joins']==0


def test_fleet_marginals_remain_separate_and_include_zero(material):
    rows=material['fleet']
    assert len(rows)==745 and sum(int(r['count'])==0 for r in rows)==212
    assert {r['year'] for r in rows if r['dimension']=='fuel'}=={'2025'}
    assert {r['year_basis'] for r in rows if r['dimension']=='fuel'}=={'portal_reference_date_only'}
    assert {r['year'] for r in rows if r['dimension']=='age_band'}=={'2022','2024'}
    assert all(r['role']=='inspection_sample_proxy' for r in rows)
    assert all(r['joint_fuel_age_available']=='False' for r in rows)
    assert all(r['unit']=='inspection_count' for r in rows)


def selected_link(material):
    v,s,_=load_regional_roads()
    volume=next(r for r in v if r['id']=='DG-VDS7-1-7')
    speed=next(r for r in s if r['id']=='DG-S1-1-R1-7')
    candidates=link_candidates(volume,material)
    return volume,speed,next(r for r in candidates if r['direction_candidate'])


def test_source_link_length_keeps_lane_time_and_representativeness_assumptions(material):
    v,s,d=selected_link(material)
    before=deepcopy(d)
    d={**d,'spatial_transfer_confirmed':True}
    result=road_reference(v,s,region='27260',vehicle_type='passenger_small',category='total',distance_km=d['length_km'],
        fleet_fraction=.2,repetitions=2,transfer_note='2024 교통량에 현재 도로 형상 적용, 타 가로축 속도 전용 가정',
        confirmed=True,distance_reference=d)
    assert d['link_id']=='1550018101' and d['length_km']==.14711
    assert d['distance_to_geometry_m']<10
    # A single lane/hour remains a single lane/hour; never multiply by map lane count.
    assert result['reference_total_vkt_km']==pytest.approx(v['total']*.14711*.2*2)
    p=result['provenance']
    assert p['point_link_time_join_verified'] is False and p['fleet_vkt_observed'] is False
    assert p['distance_reference']['topology_2024_verified'] is False
    assert '차로수로 추가 곱하지 않음' in p['distance_assumption']
    assert 'live_map_speed_kmh' not in result['reference_speed_bins'][0]
    assert before.get('spatial_transfer_confirmed') is None


@pytest.mark.parametrize('change',[
    {'spatial_transfer_confirmed':False},{'length_km':1.},{'volume_prefix':'OTHER'},
    {'region_code':'26'},{'direction_candidate':False},{'status':'verified'},
])
def test_link_length_cannot_be_silently_substituted(material,change):
    v,s,d=selected_link(material)
    with pytest.raises(ValueError):
        road_reference(v,s,region='27260',vehicle_type='passenger_small',category='total',distance_km=.14711,
            fleet_fraction=.2,repetitions=1,transfer_note='확인한 가정',confirmed=True,
            distance_reference={**d,'spatial_transfer_confirmed':True,**change})


def test_multi_policy_search_and_no_invented_effects(material):
    c=material['catalog']
    assert len(c['entries'])==47
    assert len({r['id'] for r in c['entries']})==47
    found=discover('항만에 AMP를 설치하고 분뇨 처리와 공기청정기를 비교',c)
    assert {'shore_power','manure_management','indoor_filtration'}<={r['id'] for r in found}
    plan=research_plan('여러 정책을 비교',found,c)
    assert plan['quantitative_effect_available'] is False
    assert {r['endpoint'] for r in found}=={'emissions','exposure'}
    assert not discover('새로운 아직 분류되지 않은 수단',c)
    assert not discover('',c)
    with pytest.raises(ValueError):research_plan('미지원',[],c)
    bad=deepcopy(found);bad[0]['quantitative_effect_available']=True
    with pytest.raises(ValueError):research_plan('변조',bad,c)


def test_compound_mechanism_never_becomes_vehicle_restriction():
    for text in ['차량 규제와 공사장 세륜', '차량 규제 대신 축사 암모니아 관리', '차량 규제와 실내 공기청정',
                 '차량 규제와 AMP 투자', '차량 규제와 태양광', '차량 규제와 공동배송']:
        assert interpret(text,[])['policy_kind']=='proposal'


def test_research_plan_ui_with_real_catalog():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string('''
from clicomap.dashboard.policy_discovery import render
render('축사 분뇨 처리와 실내 공기청정 비교')
''').run(timeout=30)
    assert not app.exception
    assert any('질문에서 찾은 후보' in x.value for x in app.markdown)
    assert any('노출·공간 농도' in x.value for x in app.markdown)
    assert 'policy_research_download' in {r.key for r in app.get('download_button')}


def test_link_candidate_ui_requires_extra_confirmation_and_invalidates_result():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string('''
import pandas as pd
from clicomap.dashboard.vehicle_cohorts import render
geo=pd.DataFrame({'sgg_code':['27260'],'sido_name':['대구광역시'],'sgg_short_name':['수성구']})
render({'fields':{'region':'27260','start':'2026-11-02','days':2},'text':'대구 차량 규제'},geo)
''',default_timeout=30).run()
    app.radio(key='vc_activity_mode').set_value('도로 관측자료로 조건부 환산').run()
    app.selectbox(key='vcr_volume_source').set_value('daegu_vds7_20241024.json').run()
    app.selectbox(key='vcr_volume').set_value('DG-VDS7-1-7').run()
    app.radio(key='vcr_distance_basis').set_value('공식 도로 링크의 공간 후보').run()
    assert not app.exception
    assert app.metric[0].value=='0.14711'
    app.number_input(key='vcr_fraction').set_value(20.)
    app.text_area(key='vcr_note').set_value('현재 형상과 2024 통과량 및 다른 가로축 속도 전용 가정')
    app.checkbox(key='vcr_confirmed').check()
    app.text_input(key='vc_model').set_value('2010-01')
    app.number_input(key='vc_temperature').set_value(15.)
    app.number_input(key='vc_policy_total').set_value(3.)
    app.number_input(key='vc_pol_speed1').set_value(40.)
    app.number_input(key='vc_pol_share').set_value(100.)
    app.text_input(key='vc_device_note').set_value('추가 장치 없음')
    app.text_area(key='vc_note').set_value('차량군과 정책 조건 가정')
    app.checkbox(key='vc_confirmed').check()
    next(b for b in app.button if b.label=='차량군 주행·배출계수로 계산').click().run()
    assert any('공식 링크' in x.value for x in app.error)
    assert 'vc_html' not in {b.key for b in app.get('download_button')}
    app.checkbox(key='vcr_link_confirmed').check()
    next(b for b in app.button if b.label=='차량군 주행·배출계수로 계산').click().run()
    assert not app.exception and not app.error
    result=app.session_state['vc_record']['result']
    assert result['cohorts'][0]['reference_total_vkt_km']==pytest.approx(112*.14711*.2*2)
    assert 'vc_html' in {b.key for b in app.get('download_button')}
    app.checkbox(key='vcr_link_confirmed').uncheck().run()
    assert 'vc_html' not in {b.key for b in app.get('download_button')}
