from copy import deepcopy
from pathlib import Path
import csv,io,json
import pandas as pd
import pytest
from clicomap.data_access import pm_clock_history as archive
from clicomap.planning.pm_clock import compare,checked_context,street_key
from clicomap.planning.question_history import checked,assess
from clicomap.planning.documents import fingerprint
from clicomap.reporting.question_history import html_report,csv_report
from clicomap.reporting import pm_clock as report
from pm_clock_support import refresh,row
from pm_history_support import synthetic_history,actual_inputs

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def actual():return actual_inputs()


def test_older_raw_sources_and_explicit_missing_calendar_reconcile(actual):
    m,v=archive.verified_archive(ROOT)
    assert len(m['sources'])==5 and m['hourly_data_new_download'] is False
    assert all(s['retrieved_at'] is None and s['request'] is None for s in m['sources'] if s['id'] in archive.DATASETS)
    assert v['additional_hour_evidence']['pdf_page']==177 and v['additional_hour_evidence']['printed_page']==171
    assert v['panel']['rows']==31837 and sum(p['urban_rows'] for p in v['profiles'])==764088
    assert sum(p['missing_value_hours'] for p in v['profiles'])==28196 and sum(p['published_zero_hours'] for p in v['profiles'])==963
    a,b=v['daily_reconciliation']['rows']
    assert (a['monthly_rows'],a['base_series_rows'],a['empty_calendar_rows'])==(7750,7750,0)
    assert (b['monthly_rows'],b['base_series_rows'],b['empty_calendar_rows'],b['empty_calendar_regions'])==(7719,7750,31,['47720'])
    assert a['exact_numeric_values_equal'] and b['exact_numeric_values_equal']
    assert checked(actual[2])==actual[2]


def test_actual_four_year_cohort_is_explicitly_an_address_proxy(actual):
    data,request,doc=actual;c=doc['pm_clock_context']
    assert c['version']==2 and c['matched_sites']==c['address_alias_sites']==1
    assert len(c['fixed_station_keys'])==2 and len(c['fixed_comparison_keys'])==1
    assert [(w['clock_valid_days'],w['same_clock_both_days']) for w in c['windows']]==[(14,12),(13,7),(14,0),(14,0)]
    assert [w['traffic_comparison_available'] for w in c['windows']]==[True,True,False,False]
    instrument=c['fixed_stations'][0]
    assert instrument['identity_basis']=='street_address_proxy' and instrument['physical_history_verified'] is False
    assert instrument['addresses']==['서울 강남구 학동로 426','서울특별시 강남구 학동로 426 (삼성동)']
    assert instrument['current_seoul_address']=='강남구 학동로 426(강남구청 별관 1동)'
    assert '대용 연결' in report.summary(c) and '미검증' in report.summary(c)
    assert '2023년 14/15일' in report.summary(c) and '2022년 14/15일' in report.summary(c)
    assert c['case_comparison']['clock_after_minus_before'] is None and c['case_comparison']['causal_policy_effect'] is None
    assert [r['status'] for r in doc['answer_scope']['items']]==['available','missing','missing']
    event={(r['window'],r['date']):r['clock_mean'] for r in c['daily']}
    assert event['prior-2023','2023-01-22']==10.8 and event['prior-2022','2022-01-22']==pytest.approx(34.53333333333333)
    legacy=deepcopy(data)
    from clicomap.data_access.pm_clock import load_pm_clock
    old=load_pm_clock('11680');legacy['pm_clock_data']=old;legacy['source']['pm_clock']=old['source_version']
    before=assess(legacy,request)
    for key in ('windows','daily','availability','limitations','policy_case_comparison','traffic_context','traffic_clock_context','comparability_context','answer_scope'):
        assert before[key]==doc[key],key


def test_synthetic_alias_preserves_raw_rows_and_one_measurement_instrument():
    args=synthetic_history();original=deepcopy(args[0]);c=compare(*args)
    assert args[0]==original and c['matched_sites']==c['address_alias_sites']==1
    assert len(c['fixed_station_keys'])==2 and len(c['source_rows'])==30
    assert all(r['clock_mean']==14 and r['clock_observed_hour_cells']==15 for r in c['daily'])
    assert c['fixed_stations'][0]['current_seoul_address'] is not None


@pytest.mark.parametrize('change',['building','road','name','reference_absent','reference_region','unstructured_address'])
def test_changed_address_or_missing_reference_cannot_be_merged(change):
    m,w,e,_,s=synthetic_history()
    if change.startswith('reference_'):
        if change=='reference_absent':m['source_version']['station_address_reference']=[]
        else:m['source_version']['station_address_reference'][0]['sgg_code']='11110'
    else:
        for i,r in enumerate(m['rows']):
            if not r['date'].startswith('2024'):continue
            address={'building':'서울 강남구 합성로 11','road':'서울 강남구 다른로 10','name':'서울 강남구 합성로 10','unstructured_address':'서울 강남구 합성건물 10'}[change]
            m['rows'][i]=row(r['date'],address=address,name='이전 합성명' if change=='name' else '합성 측정소')
    parent=refresh(m,w)
    if change=='reference_region':
        with pytest.raises(ValueError):compare(m,w,e,parent,s)
    else:
        c=compare(m,w,e,parent,s);assert c['matched_sites']==0 and all(r['clock_mean'] is None for r in c['daily'])
        assert report.exclusion_rows(c)[0]['제외이유']==c['excluded_stations'][0]['reason']


def test_same_address_new_station_code_does_not_inherit_older_instrument():
    m,w,e,_,s=synthetic_history()
    m['rows'] += [row(r['date'],code='999002',address=r['address']) for r in list(m['rows']) if r['date'].startswith('2025')]
    c=compare(m,w,e,refresh(m,w),s)
    assert c['candidate_stations']==2 and c['matched_sites']==1
    assert c['excluded_stations'][0]['station_code']=='999002'


def test_complementary_same_road_hour_rows_are_one_station_not_two():
    m,w,e,_,s=synthetic_history();i=next(i for i,r in enumerate(m['rows']) if r['date']=='2025-01-22')
    second=row('2025-01-22',address='서울 강남구 합성로 10')
    for target,hours in [(m['rows'][i],range(12,24)),(second,range(12))]:
        for h in hours:
            for field in ('hourly_pm25','hourly_raw_text','source_rows'):target[field][h]=None
            target['hourly_status'][h]='row_not_present'
        target['valid_hours']=12;target['day18_mean']=None
    m['rows'].append(second);parent=refresh(m,w)
    p=next(r for r in parent if r['window']=='requested' and r['date']=='2025-01-22');p.update(pm25=12.5,station_count=1)
    c=compare(m,w,e,parent,s);event=next(r for r in c['daily'] if r['window']=='requested' and r['date']=='2025-01-22')
    assert c['matched_sites']==1 and event['clock_mean']==14 and event['clock_observed_hour_cells']==15


@pytest.mark.parametrize('field',['identity_policy','additional_hour_evidence','fixed_comparison_keys','address_alias_sites','fixed_stations','source_rows'])
def test_rehashed_snapshot_must_recompute_identity_and_values(actual,field):
    d=deepcopy(actual[2]);c=d['pm_clock_context']
    if field in ('fixed_comparison_keys','source_rows'):c[field]=[]
    elif field=='address_alias_sites':c[field]=0
    elif field=='fixed_stations':c[field][0]['identity_basis']='exact_raw_address'
    else:c[field]['version' if field=='identity_policy' else 'printed_page']=999
    d['content_hash']=fingerprint({k:v for k,v in d.items() if k!='content_hash'})
    with pytest.raises(ValueError):checked(d)


def test_missing_region_hours_and_december_boundary_are_not_filled():
    material=archive.load_current_pm_clock('47720')
    assert material['version']==2 and not any(r['date'].startswith('2023') for r in material['rows'])
    _,_,busan=actual_inputs('26110','airkorea_755','2022-12-31')
    assert busan['windows'][0]['valid_days']==15 and 'traffic_clock_context' not in busan
    clock=busan['pm_clock_context'];assert clock['version']==2 and clock['windows'][0]['source_available']
    day=next(r for r in clock['daily'] if r['window']=='requested' and r['date']=='2022-12-31')
    assert day['clock_mean'] is None and day['clock_observed_hour_cells']==0
    assert all(r['traffic_clock_total'] is None for r in clock['daily'])


def test_extra_archive_failure_retains_verified_legacy_with_root_notice(monkeypatch):
    def missing(*a):raise ValueError('synthetic extra archive failure')
    monkeypatch.setattr(archive,'verified_archive',missing)
    data,_,doc=actual_inputs()
    assert data['pm_clock_data']['version']==1 and doc['pm_clock_context']['version']==1
    assert doc['source_snapshot']['pm_history_status']==archive.FALLBACK_NOTE
    assert archive.FALLBACK_NOTE in html_report(doc) and doc['windows'][0]['valid_days']==15


def test_three_exports_include_raw_addresses_and_complete_snapshot(actual):
    d=actual[2];assert '도로명·번호 대조(대용)' in html_report(d)
    rows=list(csv.DictReader(io.StringIO(csv_report(d).lstrip('\ufeff'))))
    parts=sorted((int(r['index']),json.loads(r['value_json'])) for r in rows if r['section']=='document_chunk')
    assert json.loads(''.join(v for _,v in parts))==d
    assert sum(r['section']=='pm_clock_source_row' for r in rows)==60
    assert all(len(v.encode('utf-16-le'))//2<=32767 for r in rows for v in r.values())
    assert report.identity_rows(d['pm_clock_context'])[0]['현장위치와기기연속성']=='미검증'


@pytest.mark.parametrize('address',['서울 강남구 학동로 426','서울특별시 강남구 학동로 426 (삼성동)','서울 강남구 월드컵로14길 41-2'])
def test_strict_street_number_key(address):assert street_key(address)


@pytest.mark.parametrize('address',['학동로426','서울 강남구 학동로 426 5층','서울 강남구 삼성동123','서울 강남구 학동로','서울 강남구'])
def test_unstructured_or_extra_location_tokens_are_not_discarded(address):assert street_key(address)==''


def test_zero_pm_is_not_missing_under_address_aliases():
    m,w,e,_,s=synthetic_history()
    m['rows']=[row(r['date'],values=[0]*24,address=r['address']) for r in m['rows']]
    c=compare(m,w,e,refresh(m,w),s)
    assert c['matched_sites']==1 and all(r['clock_mean']==0 and r['clock_published_zero_hour_cells']==15 for r in c['daily'])


@pytest.mark.parametrize('change',['pm25','station_count','valid_hours','quality_flag','source_file','source_sha256','is_interpolated','missing_row','duplicate'])
def test_empty_calendar_reconciliation_rejects_fabricated_values_or_incomplete_dates(monkeypatch,change):
    monkeypatch.syspath_prepend(str(ROOT/'scripts/research'))
    from build_pm_history import reconcile
    base=pd.DataFrame(dict(sgg_code=['11680']*31,date=pd.date_range('2023-01-01','2023-01-31'),pm25=[2.5]+[None]*30,
        station_count=[1]+[0]*30,reporting_stations=[1]+[0]*30,valid_hours=[24]+[0]*30,
        quality_flag=['valid']+['no_station_data']*30,is_interpolated=[False]*31,
        source_file=['synthetic.xlsx']+[None]*30,source_sha256=['a'*64]+[None]*30))
    monthly=base.iloc[:1].copy();source=dict(id='synthetic_202301',month='2023-01',sha256='a'*64)
    assert reconcile(monthly,monthly,base,source,['11680'])['empty_calendar_rows']==30
    bad=base.copy()
    if change=='missing_row':bad=bad.iloc[:-1]
    elif change=='duplicate':bad=pd.concat([bad,bad.iloc[-1:]],ignore_index=True)
    else:bad.loc[1,change]={'pm25':0,'station_count':1,'valid_hours':24,'quality_flag':'valid','source_file':'synthetic.xlsx','source_sha256':'a'*64,'is_interpolated':True}[change]
    with pytest.raises((ValueError,AssertionError)):reconcile(monthly,monthly,bad,source,['11680'])


def test_archive_tamper_and_fabricated_reused_retrieval_are_rejected(tmp_path):
    import shutil
    m,_=archive.verified_archive(ROOT)
    files=[archive.FOLDER/'source_manifest.json',archive.FOLDER/'validation.json',archive.PANEL]
    files += [Path(s['path']) for s in m['sources']+m['dependencies']]
    for relative in files:
        dest=tmp_path/relative;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/relative,dest)
    archive.verified_archive(tmp_path)
    panel=tmp_path/archive.PANEL
    with panel.open('ab') as stream:stream.write(b'synthetic tamper')
    with pytest.raises(ValueError):archive.verified_archive(tmp_path)
    shutil.copyfile(ROOT/archive.PANEL,panel)
    m['sources'][0]['retrieved_at']='2026-10-26T00:00:00+09:00'
    v=json.loads((tmp_path/archive.FOLDER/'validation.json').read_text('utf-8'));v['sources']=deepcopy(m['sources'])
    (tmp_path/archive.FOLDER/'source_manifest.json').write_text(json.dumps(m,ensure_ascii=False),'utf-8')
    (tmp_path/archive.FOLDER/'validation.json').write_text(json.dumps(v,ensure_ascii=False),'utf-8')
    with pytest.raises(ValueError):archive.verified_archive(tmp_path)
