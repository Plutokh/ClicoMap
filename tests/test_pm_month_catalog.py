from copy import deepcopy
from pathlib import Path
import csv,io,json
import pytest
from clicomap.data_access import pm_clock_catalog as archive
from clicomap.planning.pm_clock import compare,checked_context
from clicomap.planning.question_history import checked
from clicomap.planning.documents import fingerprint
from clicomap.reporting.question_history import html_report,csv_report
from clicomap.reporting import pm_clock as report
from pm_month_catalog_support import actual_inputs,synthetic_boundary
from pm_clock_support import refresh

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def february():return actual_inputs()


def test_admitted_originals_reconcile_and_missing_calendar_is_not_zero():
    m,v=archive.verified_archive(ROOT)
    assert len(m['sources'])==12 and len(m['panels'])==10 and len(m['dependencies'])==27
    assert sum(p['station_days'] for p in v['profiles'])==140843
    assert sum(p['urban_rows'] for p in v['profiles'])==3380130
    assert sum(p['missing_value_hours'] for p in v['profiles'])==156612
    assert sum(p['published_zero_hours'] for p in v['profiles'])==4327
    assert sum(c['empty_calendar_rows'] for c in v['daily_reconciliation'])==684
    assert all(c['exact_numeric_values_equal'] for c in v['daily_reconciliation'])
    assert all(p['unmatched_urban_rows']==p['station_regional_move_rows']==0 and p['row_check']['sequential_excel_rows'] for p in v['profiles'])
    assert all(s['request'] is s['retrieved_at'] is None for s in m['sources'] if 'month' in s)
    proof=next(s for s in m['sources'] if s['id']=='guideline_2016_part1')
    assert proof['sha256']==archive.GUIDELINE_SHA and proof['method']=='GET' and proof['retrieved_at'].startswith('2026-10-25T22:12:')
    assert m['contract']['hour_evidence']['pdf_page']==150 and m['contract']['hour_evidence']['printed_page']==142


def test_real_february_question_uses_both_months_and_four_years(february):
    data,request,doc=february;c=doc['pm_clock_context'];checked(doc)
    assert 'pm_catalog_status' not in data['source']
    assert len(c['source_version']['month_catalog']['catalogued_months'])==14
    assert c['matched_sites']==1 and c['address_alias_sites']==0 and len(c['source_rows'])==60
    assert [w['clock_valid_days'] for w in c['windows']]==[14,15,14,14]
    assert [w['required_months'] for w in c['windows']]==[[f'{y}-01',f'{y}-02'] for y in (2023,2022,2021,2020)]
    assert all(w['national_months_complete'] and not w['missing_months'] for w in c['windows'])
    assert [(r['expected_days'],r['region_source_hour_rows']) for r in c['monthly_coverage']]==[(2,48),(13,312)]*4
    event=next(r for r in c['daily'] if r['window']=='requested' and r['date']=='2023-02-06')
    assert event['clock_mean']==pytest.approx(56.53333333333333)
    assert c['windows'][1]['clock_full_mean']==pytest.approx(24.702222222222225)
    assert c['windows'][0]['clock_full_mean'] is None and c['case_comparison']['causal_policy_effect'] is None
    assert '8개월' in report.summary(c) and '2022년 15/15일' in report.summary(c)
    assert [r['status'] for r in doc['answer_scope']['items']]==['available','missing','missing']
    assert not c['automatic_numeric_policy_input'] and not c['policy_effect_validated']


def test_real_busan_december_row_replaces_previous_missing_without_seoul_proxy():
    _,_,doc=actual_inputs('26110','airkorea_755','2022-12-31');c=doc['pm_clock_context']
    assert [w['clock_valid_days'] for w in c['windows']]==[15,14,12,14]
    assert c['windows'][0]['clock_full_mean']==pytest.approx(27.56)
    assert c['fixed_stations'][0]['station_code']=='221112' and c['matched_sites']==1
    dec=next(r for r in c['daily'] if r['window']=='requested' and r['date']=='2022-12-31')
    assert dec['clock_mean'] is not None and dec['clock_observed_hour_cells']==15
    assert 'traffic_clock_context' not in doc and all(r['traffic_clock_total'] is None for r in c['daily'])
    assert doc['policy_case_comparison']['announcement']['vehicle_note']


def test_real_gunwi_national_january_file_has_no_region_hour_rows():
    _,_,doc=actual_inputs('47720','airkorea_755','2022-12-31');c=doc['pm_clock_context']
    assert len(c['windows'])==3 and c['matched_sites']==1
    assert [w['clock_valid_days'] for w in c['windows']]==[1,13,13]
    jan=next(r for r in c['monthly_coverage'] if r['window']=='requested' and r['month']=='2023-01')
    assert jan['national_source_available'] and jan['region_source_hour_rows']==jan['valid_pm_hour_cells']==jan['region_observed_days']==0
    assert doc['windows'][0]['valid_days']==1 and c['windows'][0]['clock_full_mean'] is None
    assert all(r['clock_mean'] is None for r in c['daily'] if r['window']=='requested' and r['date'].startswith('2023-01'))
    assert [r['status'] for r in doc['answer_scope']['items']]==['partial','missing','missing']


def test_synthetic_leap_day_zero_and_missing_month_are_distinct():
    args=synthetic_boundary();c=compare(*args)
    assert [r['expected_days'] for r in c['monthly_coverage']]==[7,8,6,9]
    assert next(r for r in c['daily'] if r['date']=='2024-02-29')['clock_mean']==0
    assert next(r for r in c['monthly_coverage'] if r['month']=='2024-02')['published_zero_hour_cells']==24
    material,windows,event,parent,source=deepcopy(args)
    material['rows']=[r for r in material['rows'] if not r['date'].startswith('2023-03')]
    v=material['source_version'];v['verified_sources']=[r for r in v['verified_sources'] if r['month']!='2023-03']
    v['month_catalog']['catalogued_months'].remove('2023-03');refresh(material,windows)
    missing=compare(material,windows,event,parent,source);w=missing['windows'][1]
    assert w['required_months']==['2023-02','2023-03'] and w['missing_months']==['2023-03']
    assert w['national_months_available'] and not w['national_months_complete'] and w['clock_full_mean'] is None
    row=next(r for r in missing['monthly_coverage'] if r['month']=='2023-03')
    assert row['source_id'] is row['source_sha256'] is None and row['region_source_hour_rows']==0
    assert all(r['clock_mean'] is None for r in missing['daily'] if r['date'].startswith('2023-03'))


@pytest.mark.parametrize('field',['month','clock_days','region_rows','source_hash','complete','contract','manifest','month_list'])
def test_rehashed_monthly_context_tampering_is_rejected(february,field):
    doc=deepcopy(february[2]);c=doc['pm_clock_context']
    if field=='month':c['monthly_coverage'][0]['month']='2023-03'
    elif field=='clock_days':c['monthly_coverage'][0]['clock_complete_days']+=1
    elif field=='region_rows':c['monthly_coverage'][0]['region_source_hour_rows']+=1
    elif field=='source_hash':c['monthly_coverage'][0]['source_sha256']='0'*64
    elif field=='complete':c['windows'][0]['national_months_complete']=False
    else:
        catalog=c['source_version']['month_catalog']
        if field=='contract':catalog['contract']['hour_evidence']['printed_page']=143
        elif field=='manifest':catalog['manifest_sha256']='invalid'
        else:catalog['catalogued_months'].pop()
        doc['source_snapshot']['pm_clock']=deepcopy(c['source_version'])
    doc['content_hash']=fingerprint({k:v for k,v in doc.items() if k!='content_hash'})
    with pytest.raises(ValueError):checked(doc)


@pytest.mark.parametrize('relative',['../outside','C:/outside/file','../../Windows/test'])
def test_catalog_paths_cannot_escape_repository(relative):
    with pytest.raises(ValueError):archive._inside(ROOT,relative)


def test_changed_catalog_is_not_admitted_and_falls_back_with_notice(tmp_path,monkeypatch):
    p=tmp_path/archive.MANIFEST;p.parent.mkdir(parents=True);p.write_text('{}','utf-8')
    with pytest.raises(ValueError,match='버전 지문'):archive.verified_archive(tmp_path)
    old=archive.history.load_current_pm_clock('11680');monkeypatch.setattr(archive.history,'load_current_pm_clock',lambda *a:deepcopy(old))
    doc=archive.load_current_pm_clock('11680',tmp_path)
    assert doc['catalog_status']==archive.FALLBACK_NOTE and 'month_catalog' not in doc['source_version']
    assert doc['rows']==old['rows']


def test_three_exports_preserve_monthly_coverage(february):
    doc=february[2];rows=list(csv.DictReader(io.StringIO(csv_report(doc).encode('utf-8').decode('utf-8-sig'))))
    assert [json.loads(r['value_json']) for r in rows if r['section']=='pm_clock_month']==doc['pm_clock_context']['monthly_coverage']
    parts=sorted((int(r['index']),json.loads(r['value_json'])) for r in rows if r['section']=='document_chunk')
    assert json.loads(''.join(v for _,v in parts))==doc
    assert max(len(v.encode('utf-16-le'))//2 for r in rows for v in r.values())<=32767
    assert '비교 창에 필요한 월과 지역 관측' in html_report(doc)
