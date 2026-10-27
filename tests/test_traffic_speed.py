from copy import deepcopy
from datetime import date, timedelta
import hashlib
import json
import math
from pathlib import Path
import pytest

from clicomap.planning.traffic_speed import compare, speed_reference, aggregation_sensitivity
from clicomap.planning.documents import fingerprint


def material():
    sources=[dict(id=str(y),observation_month=f'{y}-01',path=f'synthetic{y}.xlsx',sha256='a'*64) for y in (2024,2025)]
    rows=[]
    identity=['1220016200','합성 도로','시작','종료','하행',100,1,'주간선','외곽','강남구']
    for year in (2024,2025):
        for offset in range(15):
            day=date(year,1,15)+timedelta(days=offset)
            values=[10.,50.]*12
            rows.append(dict(date=day.isoformat(),calendar_weekday=day.weekday(),reported_day_label='합성 요일',
                region='11680',district_raw='강남구',road=identity[1],link_id=identity[0],start_node_name='시작',
                end_node_name='종료',direction='하행',distance_raw=100,lanes_raw=1,road_function='주간선',area_class='외곽',
                hourly_speeds=values,valid_hours=24,ef_supported_hours=24,zero_hours=0,negative_hours=0,
                complete_arithmetic_mean_kmh=30.,link_key=hashlib.sha256(json.dumps(identity,ensure_ascii=False).encode()).hexdigest(),
                source_id=str(year),source_file=f'synthetic{year}.xlsx',source_sheet='합성',source_row=offset+2,source_sha256='a'*64))
    return dict(version=1,region='11680',link_id=identity[0],rows=rows,source_version=dict(
        evidence_stage='published_link_hourly_aggregates_not_fleet_speeds',verified_sources=sources,
        hour_labels={f'{y}-01':[('~' if y==2025 else '')+f'{h:02}시' for h in range(1,25)] for y in (2024,2025)},
        hourly_alignment_verified=False,point_detector_link_join_verified=False,fleet_vkt_distribution_observed=False,distance_unit_verified=False))


def windows():
    return [dict(id='requested',start='2025-01-15',end='2025-01-29',expected_days=15),
            dict(id='prior-2024',start='2024-01-15',end='2024-01-29',expected_days=15),
            dict(id='prior-2023',start='2023-01-15',end='2023-01-29',expected_days=15)]


def parameters():
    return dict(region='11680',link_id='1220016200',source_start='2025-01-21',source_days=2,
        evaluation_start='2025-01-21',evaluation_days=2,weight_basis='uniform_assumption',weights_confirmed=True,
        transfer_note='합성 시험: 공개 집계 속도를 경유버스에 전용하고 시간 열별 VKT가 동일하다는 가정',policy_speed_delta=5.)


def cohort(bridge):
    return dict(id='합성 경유버스',vehicle_type='bus_large',fuel='diesel',model_month='2015-01',ambient_temperature_c=None,
        reference_total_vkt_km=1000.,policy_total_vkt_km=800.,
        reference_speed_bins=bridge['reference_speed_bins'],policy_speed_bins=bridge['policy_speed_bins'],
        speed_profile_provenance=bridge['provenance'],device_reduction_fraction={'NOx':0.,'PM2.5':0.},
        device_basis='합성 시험: 장치 없음',activity_basis='합성 주행거리 가정',assumption_note=bridge['assumption_note'])


def factors():
    return json.loads(Path('data/road_expansion/2026-10-22/reviewed_factors.json').read_text('utf-8'))['factors']


def test_complete_calendar_and_literal_hours_not_count_join():
    m=material();before=deepcopy(m);out=compare(m,windows(),'11680',m['link_id'],'2025-01-22')
    assert out['windows'][0]['full_mean_kmh']==30 and out['windows'][1]['requested_minus_prior_full_mean_kmh']==0
    assert out['windows'][2]['source_days']==0 and out['windows'][2]['full_mean_kmh'] is None
    assert out['case_comparison']['after_minus_before']==0 and out['case_comparison']['event_minus_prior_week']==0
    assert out['automatic_numeric_policy_input'] is False and out['causal_policy_effect'] is None
    assert m==before
    from clicomap.reporting.traffic_speed import chart_svg,hourly_rows
    assert '공고일=0' in chart_svg(out) and len(hourly_rows(out))==30*24
    assert {r['원문시간'] for r in hourly_rows(out)} >= {'01시','~01시','24시','~24시'}


@pytest.mark.parametrize('bad',[None,0.,2.])
def test_gaps_zeros_and_unsupported_speed_never_filled_or_clipped(bad):
    m=material();r=next(r for r in m['rows'] if r['date']=='2025-01-22');r['hourly_speeds'][0]=bad
    r.update(valid_hours=23 if bad is None or bad==0 else 24,ef_supported_hours=23,
        zero_hours=int(bad==0),complete_arithmetic_mean_kmh=None if bad is None or bad==0 else sum(r['hourly_speeds'])/24)
    out=compare(m,windows(),'11680',m['link_id'],'2025-01-22')
    if bad is None or bad==0:
        assert out['windows'][0]['valid_days']==14 and out['windows'][0]['full_mean_kmh'] is None
        assert out['case_comparison']['event_mean_kmh'] is None
    else:assert out['windows'][0]['valid_days']==15
    with pytest.raises(ValueError,match='미확보·미지원'):speed_reference(m,**parameters())
    weights=[1/47]*48;weights[24]=0
    p=parameters();p.update(weight_basis='user_supplied',weights=weights,weights_confirmed=False)
    b=speed_reference(m,**p)
    assert len(b['reference_speed_bins'])==47 and b['provenance']['slots'][24]['speed_kmh']==bad


def test_changed_link_geometry_not_comparable_despite_same_id():
    m=material()
    for r in m['rows']:
        if r['date'].startswith('2024'):
            r['distance_raw']=200
            identity=[r[k] for k in ('link_id','road','start_node_name','end_node_name','direction','distance_raw','lanes_raw','road_function','area_class','district_raw')]
            r['link_key']=hashlib.sha256(json.dumps(identity,ensure_ascii=False).encode()).hexdigest()
    out=compare(m,windows(),'11680',m['link_id'])
    assert out['windows'][0]['valid_days']==15 and out['windows'][1]['identity_mismatch_days']==15
    assert out['windows'][1]['full_mean_kmh'] is None


@pytest.mark.parametrize('change',['duplicate','region','date','weekday','identity','missing_count','nonfinite','sha','flags','hours'])
def test_invalid_grain_quality_and_boundaries_rejected(change):
    m=material();r=m['rows'][0]
    if change=='duplicate':m['rows'].append(deepcopy(r))
    elif change=='region':r['region']='11350'
    elif change=='date':r['date']='2024-01-15T00:00:00'
    elif change=='weekday':r['calendar_weekday']=99
    elif change=='identity':r['start_node_name']='다른 곳'
    elif change=='missing_count':r['valid_hours']=23
    elif change=='nonfinite':r['hourly_speeds'][0]=float('nan')
    elif change=='sha':r['source_sha256']='b'*64
    elif change=='flags':m['source_version']['fleet_vkt_distribution_observed']=True
    else:m['source_version']['hour_labels']['2024-01']=['00시']*24
    with pytest.raises(ValueError):compare(m,windows(),'11680',m['link_id'])


@pytest.mark.parametrize('change',['uniform_unconfirmed','no_basis','wrong_count','bad_sum','nan_weight','future','days_transfer','no_note','too_many','missing_day','delta_range','year_cross'])
def test_unproven_weight_period_and_speed_transfers_stop(change):
    p=parameters();m=material()
    if change=='uniform_unconfirmed':p['weights_confirmed']=False
    elif change=='no_basis':p['weight_basis']=None
    elif change=='wrong_count':p.update(weight_basis='user_supplied',weights=[1.])
    elif change=='bad_sum':p.update(weight_basis='user_supplied',weights=[.01]*48)
    elif change=='nan_weight':p.update(weight_basis='user_supplied',weights=[float('nan')]*48)
    elif change=='future':p['evaluation_start']='2026-01-21'
    elif change=='days_transfer':p['evaluation_days']=3
    elif change=='no_note':p['transfer_note']=''
    elif change=='too_many':p['source_days']=5
    elif change=='missing_day':p['source_start']='2025-01-30'
    elif change=='delta_range':p['policy_speed_delta']=-6.
    else:p.update(evaluation_start='2025-12-31',transfer_confirmed=True)
    with pytest.raises(ValueError):speed_reference(m,**p)


def test_nonlinear_bins_independently_calculated_and_report_replayed():
    from clicomap.planning.vehicle_cohorts import evaluate_cohorts
    from clicomap.reporting import vehicle_cohort_report as report
    m=material();b=speed_reference(m,**parameters());c=cohort(b);f=factors()
    r=evaluate_cohorts([c],f,inventory_year=2025,assumptions_confirmed=True)
    expected=1000*112.1229*(10**-1.6393+50**-1.6393)/2*1.14/1000
    assert r['totals']['NOx']['reference_kg']==pytest.approx(expected)
    r['speed_aggregation_sensitivity']=aggregation_sensitivity(r,f)
    nox=r['speed_aggregation_sensitivity'][0]
    assert nox['reference_mean_speed_kg']==pytest.approx(112.1229*30**-1.6393*1.14)
    assert nox['reference_bins_kg']>nox['reference_mean_speed_kg']
    record=report.freeze(r,{'label':'합성 조건'}, {}, f)
    portable=json.loads(json.dumps(record,ensure_ascii=False));report.checked(portable)
    assert report.report_html(json.loads(json.dumps(record,sort_keys=True)))==report.report_html(record)
    assert '공개 시간대 속도와 VKT 가중치 가정' in report.report_html(portable)
    assert 'uniform_assumption' in report.results_csv(portable).decode('utf-8-sig')
    assert '실제 차량군 속도·VKT 분포가 아니며' in report.summary(portable)
    bad=deepcopy(c);bad['reference_speed_bins'][0]['speed_kmh']=20
    with pytest.raises(ValueError,match='속도 구간'):evaluate_cohorts([bad],f,inventory_year=2025,assumptions_confirmed=True)
    with pytest.raises(ValueError,match='평가연도'):evaluate_cohorts([c],f,inventory_year=2026,assumptions_confirmed=True)
    portable['result']['speed_aggregation_sensitivity'][0]['reference_mean_speed_kg']=99
    body={k:portable[k] for k in ('result','context','versions','factors')};portable['content_hash']=fingerprint(body)
    with pytest.raises(ValueError,match='민감도'):report.checked(portable)
    altered=deepcopy(record);altered['result']['totals']['NOx']['reference_kg']=999.
    altered['content_hash']=fingerprint({k:altered[k] for k in ('result','context','versions','factors')})
    with pytest.raises(ValueError,match='재계산'):report.checked(altered)


def test_history_extension_compatible_portable_and_rehashed_counterexample():
    from planning_support import observations_only_history
    from clicomap.planning.question_history import assess,checked
    from clicomap.reporting.question_history import html_report,csv_report,review_answer
    data,request=observations_only_history();old=assess(data,request)
    data['speed_data']=material();data['source']['traffic_speed']=deepcopy(data['speed_data']['source_version'])
    request['speed_link_id']='1220016200';new=assess(data,request);checked(new)
    assert html_report(json.loads(json.dumps(new,sort_keys=True)))==html_report(new)
    assert all(new[k]==old[k] for k in ('windows','daily','availability','limitations'))
    assert '선택 도로의 과거 속도' in html_report(new) and '선택 링크122' not in review_answer(new)
    assert '선택 링크 1220016200' in review_answer(new) and 'speed_context' in csv_report(new)
    assert '선택 도로의 과거 속도' not in html_report(old)
    for field,value in [('automatic_numeric_policy_input',True),('causal_policy_effect',1),('anchor_link_key','b'*64)]:
        bad=deepcopy(new);bad['speed_context'][field]=value
        bad['content_hash']=fingerprint({k:v for k,v in bad.items() if k!='content_hash'})
        with pytest.raises(ValueError,match='속도 비교'):checked(bad)


def test_actual_sources_daily_means_and_conditional_48bins():
    from clicomap.data_access.traffic_speed import load_speed,load_links
    m=load_speed('11680','1220016200');out=compare(m,windows(),'11680',m['link_id'],'2025-01-22')
    r=next(r for r in m['rows'] if r['date']=='2025-01-22')
    daily=next(r for r in out['daily'] if r['date']=='2025-01-22')
    assert daily['arithmetic_mean_kmh']==pytest.approx(sum(r['hourly_speeds'])/24)
    assert len(load_links('11680'))==300 and load_links('26110')==[] and load_speed('26110','1220016200') is None
    bridge=speed_reference(m,**parameters());assert len(bridge['reference_speed_bins'])==48
    assert bridge['provenance']['slots'][0]['source_hour']=='~01시'
    # Read only the selected worksheet row; independent of the panel's stored mean.
    import openpyxl
    book=openpyxl.load_workbook(r['source_file'],read_only=True,data_only=True)
    values=next(book.active.iter_rows(min_row=r['source_row'],max_row=r['source_row'],values_only=True));book.close()
    assert list(values[12:36])==r['hourly_speeds']
    assert daily['arithmetic_mean_kmh']==pytest.approx(sum(values[12:36])/24)


@pytest.mark.parametrize('change',['raw','index','panel','method','manifest_url'])
def test_data_access_rejects_tampered_sources_and_revisions_include_producers(tmp_path,change):
    import shutil
    from clicomap.data_access.traffic_speed import load_speed,revisions,FOLDER,CODE
    folder=Path(FOLDER);manifest=json.loads((folder/'source_manifest.json').read_text('utf-8'))
    files=[folder/'source_manifest.json',folder/'validation-v2.json',folder/'links-v2.json',folder/'method_sources.json',folder/'raw/link_days-v2.parquet']
    files += [Path(s['path']) for s in manifest['sources']]
    methods=json.loads((folder/'method_sources.json').read_text('utf-8'));files += [Path(s['path']) for s in methods['sources']]
    files += [Path(f'clicomap/{part}/traffic_speed.py') for part in CODE]
    for path in files:
        target=tmp_path/path;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,target)
    before=revisions(tmp_path)
    if change=='manifest_url':
        manifest['sources'][0]['url']='https://example.test/wrong'
        (tmp_path/folder/'source_manifest.json').write_text(json.dumps(manifest),'utf-8')
    else:
        path={'raw':folder/'raw/topis_speed_202501.xlsx','index':folder/'links-v2.json','panel':folder/'raw/link_days-v2.parquet','method':Path(methods['sources'][0]['path'])}[change]
        with (tmp_path/path).open('ab') as stream:stream.write(b'changed')
    assert revisions(tmp_path)!=before
    with pytest.raises(ValueError):load_speed('11680','1220016200',tmp_path)


def test_history_speed_source_failure_keeps_pm(monkeypatch):
    from clicomap.data_access import question_history as module
    def broken(*a):raise ValueError('합성 속도 원문 불일치')
    monkeypatch.setattr(module,'load_speed',broken)
    data=module.load_history('11680',speed_link_id='1220016200')
    assert not data['observed'].empty and 'speed_data' not in data
    assert '미확보' in data['source']['traffic_speed_status']


def test_source_cohort_actual_widget_flow_and_stale():
    from streamlit.testing.v1 import AppTest
    script="""import pandas as pd
from clicomap.dashboard.vehicle_cohorts import render
geo=pd.DataFrame({'sgg_code':['11680','26110'],'sido_name':['서울특별시','부산광역시'],'sgg_short_name':['강남구','중구']})
render({'fields':{'region':'11680','start':'2025-01-21','days':2},'text':'합성 조건의 강남구 경유차 규제'},geo)
"""
    app=AppTest.from_string(script,default_timeout=40).run()
    app.radio(key='vc_speed_basis').set_value('공개 링크 시간대 속도 + 명시적 VKT 가중치').run()
    app.selectbox(key='vc_source_link').set_value('1220016200').run()
    app.date_input(key='vc_source_start').set_value(date(2025,1,21)).run()
    app.selectbox(key='vc_source_weight_basis').set_value('uniform_assumption').run()
    assert not app.checkbox(key='vc_source_uniform_confirmed').value
    app.checkbox(key='vc_source_uniform_confirmed').check()
    app.text_area(key='vc_source_note').set_value('합성 시험: 공개 속도를 경유차 대표 속도로, 동일 시간대 VKT 비중 가정').run()
    app.radio(key='vc_source_policy_mode').set_value('선택한 시간대 속도에 변화량 가정').run()
    app.number_input(key='vc_count').set_value(100)
    app.number_input(key='vc_km').set_value(20.)
    app.number_input(key='vc_policy_km').set_value(16.)
    app.number_input(key='vc_temperature').set_value(15.)
    app.number_input(key='vc_source_delta').set_value(5.)
    app.text_input(key='vc_model').set_value('2015-01')
    app.text_input(key='vc_device_note').set_value('합성 시험: 추가 장치 없음')
    app.text_area(key='vc_note').set_value('합성 정책: 대수·제작연월·주행거리·정책 속도는 사용자 가정')
    app.checkbox(key='vc_confirmed').check()
    next(b for b in app.button if b.label=='차량군 주행·배출계수로 계산').click().run()
    assert not app.exception and not app.error
    record=app.session_state['vc_record'];assert len(record['result']['cohorts'][0]['reference_speed_bins'])==48
    assert record['result']['speed_aggregation_sensitivity']
    assert {'vc_html','vc_csv','vc_json'}<={b.key for b in app.get('download_button')}
    app.number_input(key='vc_source_days').set_value(3).run()
    assert not app.exception and not app.checkbox(key='vc_source_uniform_confirmed').value
    assert not app.get('download_button')
    app.selectbox(key='vc_region').set_value('26110').run()
    assert not app.exception and not app.get('download_button')
    assert app.date_input(key='vc_source_start').value is None


def test_history_link_selection_saved_and_switch_invalidates(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import question_history as ui
    from planning_support import observations_only_history
    m=material()
    def load(*args):
        data,_=observations_only_history()
        if args[5] is not None:
            data['speed_data']=m;data['source']['traffic_speed']=deepcopy(m['source_version'])
        return data
    monkeypatch.setattr(ui,'_load',load)
    script="""import streamlit as st
from clicomap.dashboard.question_history import render
st.session_state['tested_history']=render('강남구 과거 시계열',{'fields':{'region':'11680','start':'2025-01-15','days':15}},
    [{'code':'11680','name':'서울 강남구'},{'code':'26110','name':'부산 중구'}],review=True)
"""
    app=AppTest.from_string(script,default_timeout=40).run()
    app.selectbox(key='qh_speed_link').set_value('1220016200').run()
    app.button(key='qh_calculate').click().run()
    assert not app.exception and app.session_state['tested_history']['speed_context']['link_id']=='1220016200'
    assert {'qh_html','qh_csv','qh_json'}<={b.key for b in app.get('download_button')}
    app.selectbox(key='qh_speed_link').set_value(None).run()
    assert not app.exception and app.session_state['tested_history'] is None and not app.get('download_button')
    app.selectbox(key='qh_region').set_value('26110').run()
    assert not app.exception and ('qh_speed_link' not in app.session_state or app.session_state['qh_speed_link'] is None)


def test_explicit_period_transfer_is_preserved_and_does_not_change_observations():
    p=parameters();p.update(evaluation_start='2026-01-21',evaluation_days=10,transfer_confirmed=True)
    b=speed_reference(material(),**p)
    assert b['provenance']['period_transfer_assumed'] is True
    assert b['provenance']['material']['rows'][0]['date']=='2025-01-21'
    assert len(b['reference_speed_bins'])==48
