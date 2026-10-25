from copy import deepcopy
from datetime import date,timedelta
from pathlib import Path
import csv,hashlib,io,json,shutil
import pandas as pd
import pytest
from clicomap.data_access.traffic_clock import FOLDER,BASE,PANEL,DEPENDENCIES,HOUR_DEFINITION,TIMEZONE_BASIS,load_clock,verified_archive,parse_workbook
from clicomap.planning.traffic_clock import compare,checked_context
from clicomap.planning.traffic_history import compare as compare_daily
from clicomap.planning.question_history import assess,checked
from clicomap.planning.documents import fingerprint
from clicomap.reporting.question_history import html_report,csv_report
from planning_support import observations_only_history

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def actual():
    from clicomap.data_access.question_history import load_history
    material=load_history('11680',event_id='airkorea_1026')
    request=dict(question='서울 강남구 공고시간 관측·비용·건강·투자',region='11680',region_name='서울 강남구',
        start='2025-01-15',days=15,event_id='airkorea_1026',requested_targets=['observations','health','public_cost','investment'])
    return material,request,assess(material,request)


def test_actual_reused_hour_cells_grain_profile_and_unchanged_daily_reconciliation(actual):
    material,_,doc=actual;manifest,validation=verified_archive(ROOT)
    assert manifest['download_performed_for_this_archive'] is False
    assert manifest['sources']==json.loads((ROOT/BASE/'source_manifest.json').read_text('utf-8'))['sources']
    assert validation['panel']['rows']==17236 and validation['duplicate_station_dates']==0
    assert validation['daily_reconciliation']==dict(rows=17236,all_existing_columns_equal=True)
    assert sum(r['expected_hour_cells'] for r in validation['statistics'])==413664
    assert sum(r['observed_hour_cells'] for r in validation['statistics'])==326321
    assert sum(r['missing_hour_cells'] for r in validation['statistics'])==87343
    assert sum(r['published_zero_hour_cells'] for r in validation['statistics'])==0
    assert {(r['hour_definition_row'],r['hour_label_column'],r['hour_interval_column'],r['quantity_row']) for r in validation['legend_cells']}=={(9,3,4,10)}
    context=doc['traffic_clock_context'];assert checked(doc)==doc
    assert context['fixed_station_keys']==[r['station_key'] for r in doc['traffic_context']['stations']]
    assert len(context['source_rows'])==360 and context['matched_sites']==12
    assert context['clock_start_hours']==list(range(6,21)) and context['outside_start_hours']==list(range(6))+list(range(21,24))
    assert context['timezone_basis']==TIMEZONE_BASIS
    assert material['traffic_clock_data']['source_version']['hour_definition']==HOUR_DEFINITION


def test_actual_clock_endpoints_counts_missingness_and_no_policy_inference(actual):
    _,_,doc=actual;c=doc['traffic_clock_context'];by_day={(r['window'],r['date']):r for r in c['daily']}
    event=by_day['requested','2025-01-22']
    assert (event['clock_total'],event['outside_total'],event['full_day_total'])==(499656,135352,635008)
    assert (event['clock_observed_hour_cells'],event['clock_expected_hour_cells'])==(180,180)
    assert (event['outside_observed_hour_cells'],event['outside_expected_hour_cells'])==(108,108)
    assert [(w['clock_valid_days'],w['outside_valid_days'],w['full_day_valid_days']) for w in c['windows']]==[(13,11,11),(7,6,6),(0,0,0),(0,0,0)]
    assert all(w['clock_full_mean'] is None for w in c['windows'])
    for stamp in ('2025-01-17','2025-01-26'):
        row=by_day['requested',stamp]
        assert row['clock_total'] is not None and row['full_day_total'] is None and row['outside_total'] is None
    assert by_day['requested','2025-01-25']['clock_total'] is None
    assert c['case_comparison']['clock_after_minus_before'] is None
    assert c['case_comparison']['clock_event_minus_prior_week']==22784
    assert c['case_comparison']['rows'][0]['clock_full_mean']==pytest.approx(464736.6666666667)
    assert c['case_comparison']['rows'][2]['clock_valid_days']==2
    for r in c['daily']:
        if all(r[k] is not None for k in ('clock_total','outside_total','full_day_total')):
            assert r['clock_total']+r['outside_total']==r['full_day_total']
    assert c['automatic_numeric_policy_input'] is False and c['policy_effect_validated'] is False
    assert c['causal_policy_effect'] is None and c['actual_implementation_intensity'] is None
    assert [r['status'] for r in doc['answer_scope']['items']]==['available','missing','missing','missing']


def test_parent_observations_models_readiness_and_existing_context_are_unchanged(actual):
    material,request,doc=actual;plain=deepcopy(material);plain.pop('traffic_clock_data')
    plain['source'].pop('traffic_clock');plain['source'].pop('traffic_clock_status')
    before=assess(plain,request)
    for key in ('windows','daily','availability','limitations','traffic_context','policy_case_comparison','comparability_context','answer_scope'):
        assert before[key]==doc[key],key
    assert 'traffic_clock_context' not in before


def synthetic(changes=None):
    """Explicit synthetic cell values and lineage; no actual counts are rewritten."""
    region='11680';sha='a'*64;rows=[]
    source=dict(id='synthetic',path='synthetic.xlsx',sha256=sha,bytes=1,url='https://example.test/synthetic',observation_month='2025-01')
    for offset in range(3):
        day=date(2025,1,21)+timedelta(days=offset);cells=[10]*24
        if day.isoformat()=='2025-01-22' and changes:
            for h,n in changes.items():cells[h]=n
        values=[n for n in cells if n is not None];zero=len(values)==24 and sum(values)==0
        identity=['SYN','합성지점','상행','합성A->B',region,37.5,127.0]
        rows.append(dict(date=day.isoformat(),region=region,district='강남구',station_id='SYN',station_name='합성지점',direction='상행',
            movement='합성A->B',latitude=37.5,longitude=127.0,address='합성 서울 강남구',
            station_key=hashlib.sha256(json.dumps(identity,ensure_ascii=False).encode()).hexdigest(),reported_day_label='월화수목금토일'[day.weekday()],
            calendar_weekday=day.weekday(),valid_hours=len(values),expected_hours=24,published_zero_hours=sum(n==0 for n in values),all_zero_suspect=zero,
            partial_hour_sum=sum(values) if values else None,complete_day_count=sum(values) if len(values)==24 and not zero else None,
            source_id='synthetic',source_sha256=sha,source_file='synthetic.xlsx',source_sheet='합성',source_row=2+offset,hourly_counts=cells))
    old_source=dict(evidence_stage='published_detector_counts_not_policy_effect',verified_sources=[source],
                    manifest_sha256='b'*64,validation_sha256='c'*64,panel_sha256='d'*64)
    windows=[dict(id='requested',start='2025-01-21',end='2025-01-23',expected_days=3)]
    parent=compare_daily(dict(version=1,region=region,rows=[{k:v for k,v in r.items() if k!='hourly_counts'} for r in rows],source_version=old_source),windows,region,'2025-01-22')
    version=dict(version=1,evidence_stage='published_detector_hour_cells_not_policy_effect',hour_definition=deepcopy(HOUR_DEFINITION),
        timezone_basis=TIMEZONE_BASIS,verified_sources=[source],verified_dependencies=[dict(id=k,sha256=n*64) for k,n in
            [('base_manifest','b'),('base_validation','c'),('base_daily_panel','d'),('geography','e')]],download_performed_for_this_archive=False)
    material=dict(version=1,region=region,rows=rows,source_version=version)
    event=dict(id='synthetic',date='2025-01-22',start_hour=6,end_hour=21)
    return material,parent,windows,event


@pytest.mark.parametrize('hour,in_clock',[(5,False),(6,True),(20,True),(21,False)])
def test_start_inclusive_end_exclusive_missing_cells_do_not_scale_to_full_day(hour,in_clock):
    args=synthetic({hour:None});out=compare(*args);r=out['daily'][1]
    assert r['full_day_total'] is None
    assert r['clock_total']==(None if in_clock else 150)
    assert r['outside_total']==(90 if in_clock else None)
    assert r['clock_observed_hour_cells']==(14 if in_clock else 15)


def test_observed_zero_missing_and_all_zero_suspect_have_distinct_meanings():
    single=compare(*synthetic({6:0}))['daily'][1]
    assert single['clock_total']==140 and single['clock_zero_suspect_sites']==0
    missing=compare(*synthetic({6:None}))['daily'][1]
    assert missing['clock_total'] is None and missing['clock_observed_hour_cells']==14
    out=compare(*synthetic({h:0 for h in range(6,21)}));zero=out['daily'][1]
    assert (zero['clock_total'],zero['clock_complete_sites'],zero['clock_usable_sites'],zero['clock_zero_suspect_sites'])==(None,1,0,1)
    assert zero['clock_observed_hour_cells']==15 and zero['outside_total']==90 and zero['full_day_total']==90
    assert all(out['source_rows'][1]['hourly_counts'][h]==0 for h in range(6,21))
    allzero=compare(*synthetic({h:0 for h in range(24)}))['daily'][1]
    assert allzero['clock_total'] is allzero['outside_total'] is allzero['full_day_total'] is None


def test_whole_day_clock_reproduces_parent_and_empty_complement_is_not_zero(actual):
    material,_,doc=actual;event=dict(doc['policy_case_comparison']['announcement'],id='synthetic-whole-day',start_hour=0,end_hour=24)
    out=compare(material['traffic_clock_data'],doc['traffic_context'],doc['windows'],event)
    assert [r['clock_total'] for r in out['daily']]==[r['fixed_panel_count'] for r in doc['traffic_context']['daily']]
    assert out['outside_applicable'] is False and all(r['outside_total'] is None and r['outside_complete_sites']==0 for r in out['daily'])
    assert [r['clock_full_mean'] for r in out['case_comparison']['rows']]==[r['fixed_panel_full_mean'] for r in doc['traffic_context']['case_comparison']['rows']]


@pytest.mark.parametrize('first,last',[(21,6),(6.5,21),(True,21),(6,25),(-1,21),(21,21)])
def test_unsupported_clock_bounds_are_rejected_not_shifted_or_rounded(first,last):
    material,parent,windows,event=synthetic();event.update(start_hour=first,end_hour=last)
    with pytest.raises(ValueError):compare(material,parent,windows,event)


@pytest.mark.parametrize('change',['missing_row','duplicate','source_row','end_label','dependency'])
def test_broken_day_join_or_source_semantics_are_rejected(change):
    material,parent,windows,event=synthetic()
    if change=='missing_row':material['rows'].pop(1)
    elif change=='duplicate':material['rows'].append(deepcopy(material['rows'][0]))
    elif change=='source_row':material['rows'][1]['source_row']+=1
    elif change=='end_label':material['source_version']['hour_definition']['start_hours']=list(range(1,25))
    else:material['source_version']['verified_dependencies'][0]['sha256']='0'*64
    with pytest.raises(ValueError):compare(material,parent,windows,event)


@pytest.mark.parametrize('change',['total','bounds','cohort','effect','remove','source'])
def test_rehashed_derived_clock_claims_or_missing_source_are_rejected(actual,change):
    doc=deepcopy(actual[2]);c=doc['traffic_clock_context']
    if change=='total':c['daily'][7]['clock_total']=0
    elif change=='bounds':c['clock_start_hours'].append(21)
    elif change=='cohort':c['fixed_station_keys'].pop()
    elif change=='effect':c['case_comparison']['causal_policy_effect']=0
    elif change=='remove':doc.pop('traffic_clock_context')
    else:doc['source_snapshot'].pop('traffic_clock')
    doc['content_hash']=fingerprint({k:v for k,v in doc.items() if k!='content_hash'})
    with pytest.raises(ValueError):checked(doc)


def test_reports_keep_whole_snapshot_with_default_csv_reader_and_bounded_fields(actual):
    doc=actual[2];html=html_report(doc)
    assert '공고 발령시간에 맞춘 교통 관측' in html and '499,656' in html and '시간 셀' in html
    rows=list(csv.DictReader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
    meta=json.loads(next(r['value_json'] for r in rows if r['section']=='document'))
    chunks=sorted((int(r['index']),json.loads(r['value_json'])) for r in rows if r['section']=='document_chunk')
    assert len(chunks)==meta['parts'] and json.loads(''.join(v for _,v in chunks))==doc
    assert all(len(v.encode('utf-16-le'))//2<=32767 for r in rows for v in r.values())
    assert sum(r['section']=='traffic_clock_source_row' for r in rows)==360


def test_old_no_clock_record_preserves_exact32_renderer_contract():
    # Digests independently obtained from trusted Git d6334e6 renderers; no new fixture overwrites.
    data,r=observations_only_history();r['requested_targets']=['observations','public_cost','investment'];doc=assess(data,r)
    assert doc['content_hash']=='b9aaa09a6139244574567361f96a40b0b87403f1f73b73b557af4acccdae7eab'
    assert hashlib.sha256(html_report(doc).encode()).hexdigest()=='b6f14a37f000a4c863579c54a54dc7948f31119d44c9663a3b5431378467d5a2'
    assert hashlib.sha256(csv_report(doc).encode()).hexdigest()=='635277ded524df1e7796baa634d38edbed37dc1422354d396ef329e5dbbbaab7'


def test_raw_and_normalized_archive_tampering_rejected(tmp_path):
    for relative in [FOLDER/'source_manifest.json',FOLDER/'validation.json',PANEL,*DEPENDENCIES.values()]:
        target=tmp_path/relative;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/relative,target)
    manifest=json.loads((ROOT/FOLDER/'source_manifest.json').read_text('utf-8'))
    for source in manifest['sources']:
        target=tmp_path/source['path'];target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/source['path'],target)
    raw=tmp_path/BASE/'raw/topis_volume_202501.xlsx';original=raw.read_bytes();raw.write_bytes(original+b'changed')
    with pytest.raises(ValueError,match='해시'):verified_archive(tmp_path)
    raw.write_bytes(original)
    panel=tmp_path/PANEL;panel.write_bytes(panel.read_bytes()+b'changed')
    with pytest.raises(ValueError,match='지문'):verified_archive(tmp_path)


def test_clock_source_failure_preserves_pm_and_daily_query(monkeypatch):
    from clicomap.data_access import question_history as source
    def unavailable(*a,**k):raise FileNotFoundError('synthetic missing archive')
    monkeypatch.setattr(source,'load_clock',unavailable)
    data=source.load_history('11680',event_id='airkorea_1026')
    assert 'traffic_clock_data' not in data and 'traffic_clock' not in data['source']
    assert data['source']['traffic_clock_error']=='FileNotFoundError' and '유지' in data['source']['traffic_clock_status']
    assert not data['observed'].empty and data['traffic_data']['rows']
    request=dict(question='원문 시간 셀을 확보하지 못한 관측 조회',region='11680',region_name='서울 강남구',
        start='2025-01-15',days=15,event_id='airkorea_1026',requested_targets=['observations'])
    doc=assess(data,request);assert 'traffic_clock_context' not in doc
    rows=list(csv.DictReader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
    meta=json.loads(next(r['value_json'] for r in rows if r['section']=='document'))
    chunks=sorted((int(r['index']),json.loads(r['value_json'])) for r in rows if r['section']=='document_chunk')
    assert meta['format']=='question_history_chunked_snapshot_v1' and len(chunks)==meta['parts']
    assert json.loads(''.join(v for _,v in chunks))==doc
    assert all(len(v.encode('utf-16-le'))//2<=32767 for row in rows for v in row.values())
    assert load_clock('26110') is None


@pytest.mark.parametrize('change',['hour_header','legend','fraction','negative','boolean'])
def test_original_workbook_clock_semantics_or_invalid_counts_fail_before_aggregation(tmp_path,change):
    import openpyxl
    book=openpyxl.Workbook();book.remove(book.active)
    guide=book.create_sheet('범례');guide.append(['시간대','1시간 단위를 표시','0시','0시~1시']);guide.append(['교통량','1시간 교통량',809,'809대/시'])
    sheet=book.create_sheet('합성2025년01월')
    sheet.append(['일자','요일','지점명','지점번호','방향','구간']+[f'{h}시' for h in range(24)])
    sheet.append([20250122,'수','합성지점','SYN','상행','합성A->B']+[10]*24)
    locations=book.create_sheet('수집지점 주소 및 좌표');locations.append(['id','name','unused','lat','lon','address'])
    locations.append(['SYN','합성지점','',37.5,127.0,'서울 강남구 합성'])
    if change=='hour_header':sheet.cell(1,7,'1시')
    elif change=='legend':guide.cell(1,4,'1시~2시')
    else:sheet.cell(2,13,{'fraction':1.5,'negative':-1,'boolean':True}[change])
    path=tmp_path/'synthetic.xlsx';book.save(path);book.close()
    source=dict(id='synthetic',path='synthetic.xlsx',sha256='a'*64,observation_month='2025-01')
    with pytest.raises(ValueError):parse_workbook(path,source,{'강남구':'11680'})
