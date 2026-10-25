from copy import deepcopy
import json
from pathlib import Path
import pytest
from clicomap.planning.vehicle_activity import reference,validate_reference
from clicomap.planning.vehicle_cohorts import evaluate_cohorts
from clicomap.planning.documents import fingerprint


def material():
    row=dict(year=2025,region='SEOUL',region_name='서울',use='사업용',dimension='fuel',vehicle_type='승합차',category='경유',size='',
        unit='km/vehicle/day',value=144.2,aggregate_row=False,source_zero=False,source_value_present=True,
        source_id='synthetic',source_file='synthetic.json',source_row=1,source_sha256='a'*64)
    source=dict(evidence_stage='2025_published_measurement_summary',method_break_year=2025,annual_total_available=False,
        joint_age_fuel_size_vkt_available=False,district_road_vkt_observed=False,sample_counts_available=False,
        verified_sources=[dict(id='synthetic',path='synthetic.json',sha256='a'*64)])
    return dict(version=1,region='11680',province='SEOUL',rows=[row],source_version=source)


def inputs():return dict(region='11680',vehicle_type='bus_large',fuel='diesel',use='사업용',count=10,evaluation_start='2025-01-21',evaluation_days=2,confirmed=True)


def cohort(ref):
    return dict(id='합성 경유버스',vehicle_type='bus_large',fuel='diesel',model_month='2015-01',ambient_temperature_c=None,
        reference_total_vkt_km=ref['reference_total_vkt_km'],policy_total_vkt_km=2000.,
        reference_speed_bins=[dict(speed_kmh=30.,vkt_share=1.)],policy_speed_bins=[dict(speed_kmh=35.,vkt_share=1.)],
        device_reduction_fraction={'NOx':0.,'PM2.5':0.},device_basis='합성 시험: 장치 없음',
        activity_basis=ref['basis'],assumption_note='합성 시험: 대수·연식·정책VKT·속도 가정',activity_reference_provenance=ref['provenance'])


def factors():return json.loads(Path('data/road_expansion/2026-10-22/reviewed_factors.json').read_text('utf-8'))['factors']


def test_explicit_measured_summary_transfer_not_population_or_annual_total():
    m=material();before=deepcopy(m);ref=reference(m,**inputs())
    assert m==before and ref['reference_total_vkt_km']==2884
    p=ref['provenance'];assert p['population_vkt_observed'] is False and p['road_fleet_join_verified'] is False
    assert p['annual_total_from_source'] is False and '2024년까지' in ref['basis']
    result=evaluate_cohorts([cohort(ref)],factors(),inventory_year=2025,assumptions_confirmed=True)
    assert result['totals']['NOx']['reference_kg']==pytest.approx(2884*112.1229*30**-1.6393*1.14/1000)
    assert result['health_benefit'] is None


@pytest.mark.parametrize('bad',[0,None,-1,float('nan'),True])
def test_zero_missing_invalid_not_a_positive_proxy(bad):
    m=material();m['rows'][0]['value']=bad
    with pytest.raises(ValueError):reference(m,**inputs())


@pytest.mark.parametrize('change',['confirmation','province','joint','annual','sample_count','fuel','size_join','age','unit','sha','duplicate','count','period','year_cross'])
def test_unproven_joins_scope_and_input_rejected(change):
    m=material();p=inputs();r=m['rows'][0]
    if change=='confirmation':p['confirmed']=False
    elif change=='province':m['province']='BUSAN';r['region']='BUSAN'
    elif change=='joint':m['source_version']['joint_age_fuel_size_vkt_available']=True
    elif change=='annual':m['source_version']['annual_total_available']=True
    elif change=='sample_count':m['source_version']['sample_counts_available']=True
    elif change=='fuel':p['fuel']='cng';r['category']='기타연료'
    elif change=='size_join':r.update(dimension='type_size',size='대형',category='일반형')
    elif change=='age':r['year']=2024
    elif change=='unit':r['unit']='thousand_km/year'
    elif change=='sha':r['source_sha256']='b'*64
    elif change=='duplicate':m['rows'].append(deepcopy(r))
    elif change=='count':p['count']=True
    elif change=='period':p['evaluation_days']=0
    else:p['evaluation_start']='2025-12-31'
    with pytest.raises(ValueError):reference(m,**p)


def test_frozen_report_recalculates_vkt_and_handles_activity_without_speed_profile():
    from clicomap.reporting import vehicle_cohort_report as report
    r=evaluate_cohorts([cohort(reference(material(),**inputs()))],factors(),inventory_year=2025,assumptions_confirmed=True)
    doc=report.freeze(r,{'label':'합성2025대용'}, {}, factors())
    portable=json.loads(json.dumps(doc,sort_keys=True));report.checked(portable)
    assert report.report_html(portable)==report.report_html(doc)
    assert '2025년 주행거리 측정치 요약의 조건부 전용' in report.report_html(portable)
    assert '통계방법 단절연도' in report.results_csv(portable).decode('utf-8-sig')
    assert '원문 연간 총량·연식별 현장 관측이 아닙니다' in report.summary(portable)
    bad=deepcopy(r['cohorts'][0]);bad['reference_total_vkt_km']=1000
    with pytest.raises(ValueError,match='기준 VKT'):validate_reference(bad,2025)
    altered=deepcopy(doc);altered['result']['totals']['NOx']['reference_kg']=999
    altered['content_hash']=fingerprint({k:altered[k] for k in ('result','context','versions','factors')})
    with pytest.raises(ValueError,match='재계산'):report.checked(altered)


def test_actual_sources_method_break_omitted_cells_and_separate_marginals():
    from clicomap.data_access.vehicle_activity import load_activity
    from clicomap.data_access.road_activity import load_bundle,province_proxy,PROVINCES
    from clicomap.planning.vehicle_activity import PROVINCES as pure_codes
    assert pure_codes==PROVINCES
    audit=json.loads(Path('data/vehicle_activity/2026-10-25/audit.json').read_text('utf-8'))
    assert audit['rows']==3186 and sum(p['missing_cells'] for p in audit['profiles'])==72
    assert all(p['zero_cells']==0 for p in audit['profiles'])
    m=load_activity('11680');r=reference(m,**inputs());assert r['daily_km']==144.2
    row=next(r for r in m['rows'] if r['dimension']=='type_size' and r['vehicle_type']=='승합차' and r['use']=='사업용' and r['category']=='일반형' and r['size']=='대형')
    assert row['value']==195 and r['daily_km']!=row['value']
    _,old,_=load_bundle();assert province_proxy(old,'11680',2024,'bus_large','diesel','사업용')['daily_km']==148.7
    busan=load_activity('26110');p=inputs();p['region']='26110';assert reference(busan,**p)['daily_km']==101.8
    selected=next(s for s in m['source_version']['verified_sources'] if s['id']=='fuel_daily_2025_business')
    raw=json.loads(Path(selected['path']).read_text('utf-8'))
    assert next(v for v in raw if v['SEQ']==r['source_row'])['SEOUL']==r['daily_km']


@pytest.mark.parametrize('target',['current_raw','reused_panel','output','schema','audit_flag','reaudited_value'])
def test_data_source_tamper_and_revision_invalidation(tmp_path,target):
    import shutil
    from clicomap.data_access.vehicle_activity import load_activity,revisions,FOLDER
    files=[FOLDER/name for name in ('source_manifest.json','reused_sources.json','audit.json','reviewed_activity.json')]
    for name in ('source_manifest.json','reused_sources.json'):
        files += [Path(s['path']) for s in json.loads((FOLDER/name).read_text('utf-8'))['sources']]
    files += [Path(f'clicomap/{part}/vehicle_activity.py') for part in ('data_access','planning','reporting')]
    for path in files:
        dest=tmp_path/path;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,dest)
    before=revisions(tmp_path)
    if target=='reaudited_value':
        import hashlib
        p=tmp_path/FOLDER/'reviewed_activity.json';panel=json.loads(p.read_text('utf-8'))
        row=next(r for r in panel['rows'] if r['region']=='SEOUL');row['value']=99999.
        p.write_text(json.dumps(panel),'utf-8')
        a=tmp_path/FOLDER/'audit.json';audit=json.loads(a.read_text('utf-8'));audit['output_sha256']=hashlib.sha256(p.read_bytes()).hexdigest();a.write_text(json.dumps(audit),'utf-8')
    elif target=='audit_flag':
        p=tmp_path/FOLDER/'audit.json';a=json.loads(p.read_text('utf-8'));a['sample_counts_available']=True;p.write_text(json.dumps(a),'utf-8')
    else:
        path={'current_raw':FOLDER/'raw/fuel_daily_2025_business.json','reused_panel':Path('data/road_expansion/2026-10-22/regional_activity.csv'),
            'output':FOLDER/'reviewed_activity.json','schema':FOLDER/'raw/fuel_layout.xml'}[target]
        with (tmp_path/path).open('ab') as stream:stream.write(b'changed')
    assert revisions(tmp_path)!=before
    with pytest.raises(ValueError):load_activity('11680',tmp_path)


def test_activity_and_observed_speed_transfer_can_coexist_without_joint_vkt_claim():
    from clicomap.data_access.vehicle_activity import load_activity
    from clicomap.data_access.traffic_speed import load_speed
    from clicomap.planning.traffic_speed import speed_reference,aggregation_sensitivity
    from clicomap.reporting import vehicle_cohort_report as report
    c=cohort(reference(load_activity('11680'),**inputs()))
    speed=speed_reference(load_speed('11680','1220016200'),region='11680',link_id='1220016200',source_start='2025-01-21',source_days=2,
        evaluation_start='2025-01-21',evaluation_days=2,weight_basis='uniform_assumption',weights_confirmed=True,
        transfer_note='합성 시험: 시도 연간 대표 주행거리·링크48개 집계 속도 전용 및 동일VKT 가중치 가정',policy_speed_delta=5.)
    c.update(reference_speed_bins=speed['reference_speed_bins'],policy_speed_bins=speed['policy_speed_bins'],speed_profile_provenance=speed['provenance'])
    result=evaluate_cohorts([c],factors(),inventory_year=2025,assumptions_confirmed=True)
    result['speed_aggregation_sensitivity']=aggregation_sensitivity(result,factors())
    doc=report.freeze(result,{'label':'합성 결합·가정 확인'}, {}, factors());report.checked(json.loads(json.dumps(doc)))
    assert c['reference_total_vkt_km']==2884 and len(c['reference_speed_bins'])==48
    assert c['activity_reference_provenance']['road_fleet_join_verified'] is False


def test_optional_2025_proxy_widget_confirmation_calculation_and_stale():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string('''import pandas as pd
from clicomap.dashboard.vehicle_cohorts import render
geo=pd.DataFrame({'sgg_code':['11680','26110'],'sido_name':['서울특별시','부산광역시'],'sgg_short_name':['강남구','중구']})
render({'fields':{'region':'11680','start':'2025-01-21','days':2},'text':'합성 차량규제'},geo)
''',default_timeout=40).run()
    app.selectbox(key='vc_profile').set_value(('bus_large','diesel')).run()
    app.radio(key='vc_activity_mode').set_value('공식 시도 평균 대용값').run()
    app.selectbox(key='vc_survey_year').set_value(2025).run()
    app.selectbox(key='vc_use').set_value('사업용').run()
    assert not app.exception and not app.checkbox(key='vc_activity_2025_confirmed').value
    assert any('산출방식' in w.value for w in app.warning)
    app.number_input(key='vc_count').set_value(10)
    app.text_input(key='vc_model').set_value('2015-01')
    app.number_input(key='vc_policy_km').set_value(100.)
    for key,value in [('ref_speed1',30.),('ref_share',100.),('pol_speed1',35.),('pol_share',100.)]:app.number_input(key='vc_'+key).set_value(value)
    app.text_input(key='vc_device_note').set_value('합성 장치 없음')
    app.text_area(key='vc_note').set_value('합성 대수·제작연월·정책 주행·속도 가정')
    app.checkbox(key='vc_confirmed').check()
    next(b for b in app.button if b.label=='차량군 주행·배출계수로 계산').click().run()
    assert any('명시적으로 확인' in e.value for e in app.error) and not app.get('download_button')
    app.checkbox(key='vc_activity_2025_confirmed').check().run()
    next(b for b in app.button if b.label=='차량군 주행·배출계수로 계산').click().run()
    assert not app.exception and not app.error
    record=app.session_state['vc_record'];assert record['result']['cohorts'][0]['reference_total_vkt_km']==2884
    assert record['context']['proxy']['status']=='measurement_summary_proxy'
    assert {'vc_html','vc_csv','vc_json'}<={b.key for b in app.get('download_button')}
    app.selectbox(key='vc_use').set_value('전체').run()
    assert not app.checkbox(key='vc_activity_2025_confirmed').value and not app.get('download_button')
    app.selectbox(key='vc_survey_year').set_value(2024).run()
    assert not app.exception and not app.get('download_button')


def test_all_province_panels_match_source_seq_and_schema():
    from clicomap.data_access.vehicle_activity import load_activity
    from clicomap.planning.vehicle_activity import PROVINCES
    checked={}
    for code,province in PROVINCES.items():
        if province in checked:continue
        panel=load_activity(code+'000');checked[province]=len(panel['rows'])
    assert len(checked)==17 and set(checked.values())=={177}


def test_missing_or_malformed_2025_source_leaves_manual_vehicle_flow_available(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import vehicle_activity_inputs as inputs_ui
    def broken():raise ValueError('합성 원문 목록 형식 오류')
    monkeypatch.setattr(inputs_ui,'revisions',broken)
    app=AppTest.from_string('''import pandas as pd
from clicomap.dashboard.vehicle_cohorts import render
geo=pd.DataFrame({'sgg_code':['11680'],'sido_name':['서울특별시'],'sgg_short_name':['강남구']})
render({'fields':{'region':'11680','start':'2025-01-21','days':2},'text':'합성 질문'},geo)
''',default_timeout=40).run()
    app.radio(key='vc_activity_mode').set_value('공식 시도 평균 대용값').run()
    app.selectbox(key='vc_survey_year').set_value(2025).run()
    assert not app.exception and any('합성 원문 목록' in w.value for w in app.warning)
    app.radio(key='vc_activity_mode').set_value('직접 입력').run()
    assert not app.exception and not app.number_input(key='vc_km').disabled
