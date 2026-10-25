from copy import deepcopy
from datetime import date,timedelta
from pathlib import Path
import csv,hashlib,io,json,shutil
import pytest
from clicomap.data_access.pm_clock import FOLDER,PANEL,DEPENDENCIES,DATASETS,HTTP_SOURCES,GUIDELINE_SHA,verified_archive,load_pm_clock,cell,parse_workbook
from clicomap.planning.pm_clock import compare,checked_context
from clicomap.planning.question_history import assess,checked
from clicomap.planning.documents import fingerprint
from clicomap.reporting.question_history import html_report,csv_report
from clicomap.reporting import pm_clock as report
from pm_clock_support import synthetic,row,refresh,actual_inputs

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def actual():return actual_inputs()


def test_actual_source_profiles_daily_reconciliation_and_original_acquisition_unknown(actual):
    manifest,validation=verified_archive(ROOT)
    assert manifest['hourly_data_new_download'] is False and len(manifest['sources'])==5
    reused=[s for s in manifest['sources'] if s['id'] in DATASETS]
    assert all(s['acquisition']=='preexisting_local_archive' and s['request'] is None and s['retrieved_at'] is None for s in reused)
    assert next(s for s in manifest['sources'] if s['id']=='guideline_2024')['sha256']==GUIDELINE_SHA
    assert validation['hour_evidence']['pdf_page']==177 and validation['hour_evidence']['printed_page']==169
    assert validation['hour_evidence']['standard_daily_minimum_hours']==18
    assert validation['panel']['rows']==32705 and validation['daily_reconciliation']['all_months_equal'] is True
    assert [r['monthly_rows'] for r in validation['daily_reconciliation']['rows']]==[7750,7750]
    assert all(r['exact_numeric_values_equal'] for r in validation['daily_reconciliation']['rows'])
    assert sum(p['urban_rows'] for p in validation['profiles'])==784920
    assert sum(p['missing_value_hours'] for p in validation['profiles'])==35292
    assert sum(p['published_zero_hours'] for p in validation['profiles'])==1703
    assert all(p['row_check']['sequential_excel_rows'] for p in validation['profiles'])
    assert checked(actual[2])==actual[2]


def test_actual_endtime_clock_and_joint_support_are_not_the_daily_mean(actual):
    material,request,doc=actual;c=doc['pm_clock_context'];rows={(r['window'],r['date']):r for r in c['daily']}
    assert c['matched_sites']==1 and c['fixed_stations'][0]['station_code']=='111261'
    assert c['selected_published_end_hours']==list(range(7,22)) and c['clock_start_hours']==list(range(6,21))
    event=rows['requested','2025-01-22']
    assert event['clock_mean']==63.4 and event['full_day_mean']==pytest.approx(69.33333333333333)
    assert (event['clock_observed_hour_cells'],event['clock_expected_hour_cells'])==(15,15)
    assert event['traffic_clock_total']==499656 and event['same_clock_both_observed'] is True
    assert [(w['clock_valid_days'],w['same_clock_both_days']) for w in c['windows']]==[(14,12),(13,7),(0,0),(0,0)]
    assert c['case_comparison']['rows'][0]['clock_valid_days']==2
    assert c['case_comparison']['clock_after_minus_before'] is None and c['case_comparison']['causal_policy_effect'] is None
    assert rows['requested','2025-01-20']['clock_mean'] is None
    assert rows['requested','2025-01-20']['existing_regional_day18_mean']==pytest.approx(70.95454545454545)
    assert c['automatic_numeric_policy_input'] is False and c['policy_effect_validated'] is False
    assert [r['status'] for r in doc['answer_scope']['items']]==['available','missing','missing']
    legacy=deepcopy(material);legacy.pop('pm_clock_data');legacy['source'].pop('pm_clock');legacy['source'].pop('pm_clock_status')
    before=assess(legacy,request)
    for key in ('request','windows','daily','availability','limitations','policy_case_comparison','traffic_context','traffic_clock_context','comparability_context','answer_scope'):
        assert before[key]==doc[key],key


def test_chart_keeps_missing_day_gaps_and_unscaled_phone_labels():
    import xml.etree.ElementTree as ET
    material,windows,event,_,source=synthetic()
    missing=next(i for i,r in enumerate(material['rows']) if r['date']=='2025-01-20')
    material['rows'][missing]=row('2025-01-20',values=[None]*24)
    context=compare(material,windows,event,refresh(material,windows),source)
    markup=report.chart_svg(context);svg=ET.fromstring(markup.partition('</svg>')[0]+'</svg>')
    assert 'viewBox' not in svg.attrib and svg.attrib['width']=='100%'
    lines=[e for e in svg.iter() if e.attrib.get('class')=='pm-clock-series']
    assert len(lines)==12
    assert all(float(e.attrib['x2'][:-1])-float(e.attrib['x1'][:-1])==pytest.approx(80/14,abs=.0001) for e in lines)
    assert all(e.attrib['font-size']=='12' for e in svg.iter() if e.tag.endswith('text'))
    assert '2025-01-15' in markup and '2025-01-29' in markup and 'µg/m³' in markup


def test_synthetic_endpoints_and_full_day24_label_stays_on_printed_date():
    args=synthetic();c=compare(*args);event=next(r for r in c['daily'] if r['window']=='requested' and r['date']=='2025-01-22')
    assert event['clock_mean']==14 # values of end-hour07..21, never06..20
    assert event['full_day_mean']==12.5 and event['outside_mean']==10
    full=compare(*synthetic(start=0,end=24))
    event=next(r for r in full['daily'] if r['window']=='requested' and r['date']=='2025-01-22')
    assert event['clock_mean']==12.5 and full['selected_published_end_hours']==list(range(1,25))
    assert event['outside_mean'] is None and event['outside_expected_hour_cells']==0
    source=next(r for r in full['source_rows'] if r['date']=='2025-01-22')
    assert source['hourly_pm25'][23]==24 and source['date']=='2025-01-22'
    assert '해당 시간 없음' in str(report.case_rows(full))


@pytest.mark.parametrize('bad',[None,-999,'bad',float('inf'),True])
def test_missing_or_invalid_selected_hour_does_not_become_zero_or_partial_average(bad):
    values=[10]*24;values[6]=bad;c=compare(*synthetic(values))
    event=next(r for r in c['daily'] if r['window']=='requested' and r['date']=='2025-01-22')
    assert event['clock_observed_hour_cells']==14 and event['clock_mean'] is None and event['full_day_mean'] is None
    assert event['outside_mean']==10 and event['existing_regional_day18_mean']==10


def test_published_zero_and_an_all_zero_pm_day_remain_valid_source_numbers():
    c=compare(*synthetic([0]*24));at=next(r for r in c['daily'] if r['date']=='2025-01-22')
    assert at['clock_mean']==0 and at['clock_complete_sites']==1 and at['clock_published_zero_hour_cells']==15
    assert c['windows'][0]['clock_valid_days']==15
    assert cell(0)==(0.0,'0','published_value') and cell(-999)==(None,'-999','negative_or_sentinel') and cell('')==(None,None,'blank')


@pytest.mark.parametrize('change',['new_station','changed_address'])
def test_fixed_station_composition_does_not_follow_available_samples(change):
    material,windows,event,parent,source=synthetic([10]*24)
    if change=='new_station':
        material['rows'] += [row((date(2025,1,15)+timedelta(days=n)).isoformat(),[20]*24,code='999002') for n in range(15)]
    else:
        material['rows']=[row(r['date'],[10]*24,address='다른 합성 주소') if r['date'].startswith('2025') else r for r in material['rows']]
    parent=refresh(material,windows);c=compare(material,windows,event,parent,source)
    if change=='new_station':
        assert c['matched_sites']==1 and c['candidate_stations']==2 and c['daily'][0]['clock_mean']==10
        assert c['daily'][0]['existing_regional_day18_mean']==15
    else:assert c['matched_sites']==0 and all(r['clock_mean'] is None for r in c['daily'])
    assert len(c['excluded_stations'])==1


@pytest.mark.parametrize('bounds',[(21,6),(-1,21),(6,25),(6.5,21),(True,21),(6,6)])
def test_unsupported_clock_bounds_rejected(bounds):
    with pytest.raises(ValueError):compare(*synthetic(start=bounds[0],end=bounds[1]))


@pytest.mark.parametrize('change',['hour','parent','source_hash','remove_row','remove_day','duplicate_position','old_source_version'])
def test_broken_source_or_parent_joins_cannot_silently_supply_an_average(change):
    material,windows,event,parent,source=synthetic()
    if change=='hour':material['rows'][0]['hourly_pm25'][6]=100
    elif change=='parent':parent[0]['pm25']+=1
    elif change=='source_hash':material['rows'][0]['source_sha256']='0'*64
    elif change=='remove_row':material['rows'].pop(0)
    elif change=='remove_day':material['source_version']['region_day_sha256'].pop('2025-01-15')
    elif change=='duplicate_position':material['rows'][1]['source_rows'][0]=material['rows'][0]['source_rows'][0]
    else:source['sha256']='0'*64
    with pytest.raises(ValueError):compare(material,windows,event,parent,source)


@pytest.mark.parametrize('change',['mean','end_labels','cohort','both_days','effect','remove_context','remove_source','raw_row'])
def test_rehashed_derived_pm_claims_or_removed_source_are_rejected(actual,change):
    doc=deepcopy(actual[2]);c=doc['pm_clock_context']
    if change=='mean':c['daily'][7]['clock_mean']=0
    elif change=='end_labels':c['selected_published_end_hours'][0]=6
    elif change=='cohort':c['fixed_station_keys'].clear()
    elif change=='both_days':c['windows'][0]['same_clock_both_days']=15
    elif change=='effect':c['case_comparison']['causal_policy_effect']=0
    elif change=='remove_context':doc.pop('pm_clock_context')
    elif change=='remove_source':doc['source_snapshot'].pop('pm_clock')
    else:c['source_rows'].pop()
    doc['content_hash']=fingerprint({k:v for k,v in doc.items() if k!='content_hash'})
    with pytest.raises(ValueError):checked(doc)


def test_actual_nonseoul_pm_does_not_borrow_seoul_traffic_and_old_period_remains_available():
    from clicomap.data_access.question_history import load_history
    for code,event,stamp,name in [('41135','airkorea_1026','2025-01-15','성남시 분당구'),('26110','airkorea_755','2022-12-31','부산 중구')]:
        data=load_history(code,event_id=event);doc=assess(data,dict(question=name,region=code,region_name=name,start=stamp,days=15,event_id=event))
        assert doc['windows'][0]['valid_days']==15 and 'traffic_clock_context' not in doc
        assert all(r['traffic_clock_total'] is None for r in doc['pm_clock_context']['daily'])
        if code=='41135':assert doc['pm_clock_context']['matched_sites']==3 and doc['pm_clock_context']['windows'][0]['clock_valid_days']==12
        else:assert doc['pm_clock_context']['matched_sites']==0 and not doc['pm_clock_context']['windows'][0]['source_available']


def test_json_html_csv_carry_one_complete_snapshot_with_bounded_fields(actual):
    doc=actual[2];html=html_report(doc);assert '63.4' in html and '공고 시각에 맞춘 도시대기 PM' in html and '종료시각' in html
    rows=list(csv.DictReader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
    meta=json.loads(next(r['value_json'] for r in rows if r['section']=='document'))
    pieces=sorted((int(r['index']),json.loads(r['value_json'])) for r in rows if r['section']=='document_chunk')
    assert len(pieces)==meta['parts'] and json.loads(''.join(v for _,v in pieces))==doc
    assert all(len(v.encode('utf-16-le'))//2<=32767 for r in rows for v in r.values())
    assert sum(r['section']=='pm_clock_source_row' for r in rows)==30 and sum(r['section']=='pm_clock_daily' for r in rows)==60
    source=report.source_cell_rows(doc['pm_clock_context'],'2025-01-22')
    assert source[6]['원문종료시각']=='07시' and source[6]['시각구간']=='06:00–07:00' and source[23]['원문종료시각']=='24시'


def test_time_source_failure_leaves_existing_pm_and_traffic_query_intact(monkeypatch,actual):
    from clicomap.data_access import pm_clock as source
    from clicomap.data_access.question_history import load_history
    def unavailable(*a,**k):raise FileNotFoundError('synthetic source absence')
    monkeypatch.setattr(source,'load_pm_clock',unavailable)
    data=load_history('11680',event_id='airkorea_1026');doc=assess(data,actual[1])
    assert 'pm_clock_context' not in doc and doc['source_snapshot']['pm_clock_error']=='FileNotFoundError'
    assert doc['daily']==actual[2]['daily'] and doc['traffic_clock_context']==actual[2]['traffic_clock_context']
    assert '유지' in report.fragment(doc)


def test_frozen_archive_source_and_panel_tampering_rejected(tmp_path):
    manifest,_=verified_archive(ROOT)
    for relative in [FOLDER/'source_manifest.json',FOLDER/'validation.json',PANEL,*DEPENDENCIES.values(),*[Path(s['path']) for s in manifest['sources']]]:
        p=tmp_path/relative;p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/relative,p)
    target=tmp_path/DATASETS['airkorea_202501']['path'];raw=target.read_bytes();target.write_bytes(raw+b'changed')
    with pytest.raises(ValueError,match='해시'):verified_archive(tmp_path)
    target.write_bytes(raw);target=tmp_path/PANEL;panel=target.read_bytes();target.write_bytes(panel+b'changed')
    with pytest.raises(ValueError,match='지문'):verified_archive(tmp_path)
    target.write_bytes(panel)
    m=tmp_path/FOLDER/'source_manifest.json';v=tmp_path/FOLDER/'validation.json'
    manifest=json.loads(m.read_text('utf-8'));validation=json.loads(v.read_text('utf-8'))
    next(s for s in manifest['sources'] if s['id']=='airkorea_202501')['retrieved_at']='2026-10-26T00:00:00+00:00'
    validation['sources']=deepcopy(manifest['sources'])
    m.write_text(json.dumps(manifest,ensure_ascii=False),'utf-8');v.write_text(json.dumps(validation,ensure_ascii=False),'utf-8')
    with pytest.raises(ValueError,match='미확인 수집 이력'):verified_archive(tmp_path)


@pytest.mark.parametrize('change',['header','hour0','fraction_hour','other_month','duplicate','row_gap','network_scope','raw_NA'])
def test_workbook_parser_checks_row_provenance_hour_convention_and_network_scope(tmp_path,change):
    import openpyxl
    book=openpyxl.Workbook();sheet=book.active;sheet.title='Data'
    sheet.append(['지역','망','측정소코드','측정소명','측정일시','PM25','주소'])
    for h in range(1,25):sheet.append(['서울 강남구','도시대기',999001,'합성 측정소',int(f'20250122{h:02}'),h,'합성 주소'])
    if change=='header':sheet.cell(1,6,'PM2.5')
    elif change=='hour0':sheet.cell(2,5,2025012200)
    elif change=='fraction_hour':sheet.cell(2,5,2025012201.5)
    elif change=='other_month':sheet.cell(2,5,2025022201)
    elif change=='duplicate':sheet.append([sheet.cell(2,k).value for k in range(1,8)])
    elif change=='row_gap':sheet.cell(27,1,'unverified row offset')
    elif change=='network_scope':
        for h in range(1,25):sheet.append(['서울 강남구','도로변대기',999001,'합성 측정소',int(f'20250122{h:02}'),1000,'합성 주소'])
    elif change=='raw_NA':sheet.cell(8,6,'NA')
    path=tmp_path/'synthetic.xlsx';book.save(path);book.close()
    class Mapper:
        def resolve(self,*args):return '11680'
    source=dict(id='synthetic_202501',month='2025-01',sha256='a'*64,path='synthetic.xlsx')
    if change in ('network_scope','raw_NA'):
        rows,daily,profile=parse_workbook(path,source,Mapper());assert len(rows)==1 and profile['urban_rows']==24
        if change=='network_scope':assert rows[0]['hourly_pm25'][6]==7 and daily.pm25.iloc[0]==12.5
        else:assert rows[0]['hourly_pm25'][6] is None and rows[0]['hourly_raw_text'][6]=='NA' and rows[0]['hourly_status'][6]=='invalid_text'
    else:
        with pytest.raises(ValueError):parse_workbook(path,source,Mapper())


@pytest.mark.parametrize('change',['region','bounds','date','window'])
def test_mismatched_pm_and_traffic_clock_cannot_be_paired(actual,change):
    data,_,doc=actual;road=deepcopy(doc['traffic_clock_context'])
    if change=='region':road['region']='41135'
    elif change=='bounds':road['clock_start_hours'].append(21)
    elif change=='date':road['reference_announcement']['date']='2025-01-21'
    else:road['windows'][0]['end']='2025-01-30'
    with pytest.raises(ValueError):compare(data['pm_clock_data'],doc['windows'],doc['policy_case_comparison']['announcement'],doc['daily'],doc['source_snapshot']['observations'],road)
