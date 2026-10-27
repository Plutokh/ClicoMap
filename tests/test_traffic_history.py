from copy import deepcopy
from datetime import date,timedelta
import hashlib
import json
from pathlib import Path
import pytest
from clicomap.planning.traffic_history import compare
from clicomap.planning.documents import fingerprint


def material():
    rows=[]
    for year in (2024,2025):
        for offset in range(15):
            day=date(year,1,15)+timedelta(days=offset)
            for site in ('A','B'):
                identity=[site,'합성 '+site,'유입','합성구간','11680',37.5,127.0]
                rows.append(dict(date=day.isoformat(),region='11680',district='강남구',station_id=site,
                    station_name='합성 '+site,direction='유입',movement='합성구간',latitude=37.5,longitude=127.0,
                    station_key=hashlib.sha256(json.dumps(identity,ensure_ascii=False).encode()).hexdigest(),calendar_weekday=day.weekday(),
                    reported_day_label='월화수목금토일'[day.weekday()],valid_hours=24,expected_hours=24,
                    published_zero_hours=1,all_zero_suspect=False,partial_hour_sum=100.,complete_day_count=100.,
                    address='서울시 강남구 합성',source_id=str(year),source_file='synthetic.xlsx',source_sheet='합성',
                    source_row=offset+2,source_sha256='a'*64))
    return dict(version=1,region='11680',rows=rows,source_version=dict(evidence_stage='published_detector_counts_not_policy_effect',verified_sources=[]))


def windows():
    return [dict(id='requested',start='2025-01-15',end='2025-01-29',expected_days=15),
        dict(id='prior-2024',start='2024-01-15',end='2024-01-29',expected_days=15),
        dict(id='prior-2023',start='2023-01-15',end='2023-01-29',expected_days=15)]


def test_fixed_panel_missing_sensor_does_not_become_traffic_drop():
    data=material();before=deepcopy(data)
    missing=next(r for r in data['rows'] if r['date']=='2025-01-24' and r['station_id']=='B')
    missing.update(valid_hours=23,complete_day_count=None,partial_hour_sum=99)
    out=compare(data,windows(),'11680','2025-01-22')
    assert out['matched_sites']==2
    row=next(r for r in out['daily'] if r['date']=='2025-01-24')
    assert row['fixed_panel_count'] is None and row['available_complete_site_sum']==100
    assert row['complete_sites']==1 and row['expected_sites']==2
    assert out['windows'][0]['valid_days']==14 and out['windows'][0]['fixed_panel_full_mean'] is None
    assert out['case_comparison']['rows'][2]['valid_days']==2 and out['case_comparison']['after_minus_before'] is None
    assert out['case_comparison']['event_minus_prior_week']==0
    assert out['case_comparison']['weekday_mix_adjusted'] is False
    assert out['windows'][2]['source_available'] is False and out['windows'][2]['valid_days']==0
    assert before['rows'][0]==data['rows'][0]


def test_changed_geometry_and_never_complete_sites_excluded_not_remapped():
    data=material()
    for row in data['rows']:
        if row['date'].startswith('2024') and row['station_id']=='B':
            row['latitude']=37.6
            identity=[row[k] for k in ('station_id','station_name','direction','movement','region','latitude','longitude')]
            row['station_key']=hashlib.sha256(json.dumps(identity,ensure_ascii=False).encode()).hexdigest()
    out=compare(data,windows(),'11680')
    assert (out['matched_sites'],out['candidate_sites'],out['excluded_sites'])==(1,3,2)
    assert out['windows'][0]['fixed_panel_full_mean']==100
    for row in data['rows']:
        if row['station_id']=='A':row.update(complete_day_count=None,valid_hours=0,partial_hour_sum=None)
    empty=compare(data,windows(),'11680')
    assert empty['matched_sites']==0 and all(r['fixed_panel_count'] is None for r in empty['daily'])


def test_published_all_zero_and_partial_cells_are_not_completed_or_interpolated():
    data=material()
    row=next(r for r in data['rows'] if r['date']=='2025-01-22' and r['station_id']=='A')
    row.update(complete_day_count=None,partial_hour_sum=0,published_zero_hours=24,all_zero_suspect=True)
    out=compare(data,windows(),'11680','2025-01-22')
    assert out['case_comparison']['rows'][1]['fixed_panel_full_mean'] is None
    assert out['case_comparison']['event_minus_prior_week'] is None
    assert any(r['published_zero_hours']==24 and r['all_zero_suspect'] for r in out['source_rows'])
    assert out['source_rows'][0]['published_zero_hours']==1


@pytest.mark.parametrize('change',['region','date','weekday','duplicate','negative','incomplete','changed_identity'])
def test_bad_grain_quality_and_identity_rejected(change):
    data=material();row=data['rows'][0]
    if change=='region':row['region']='11110'
    elif change=='date':row['date']='2024-01-15T00:00:00'
    elif change=='weekday':row['calendar_weekday']=99
    elif change=='duplicate':data['rows'].append(deepcopy(row))
    elif change=='negative':row['complete_day_count']=-1
    elif change=='incomplete':row['valid_hours']=23
    else:row['station_name']='다른 지점'
    with pytest.raises(ValueError):compare(data,windows(),'11680')


def test_history_integration_freezes_portable_context_and_retains_old_metrics():
    from clicomap.planning.question_history import assess,checked
    from clicomap.reporting.question_history import html_report,csv_report
    from planning_support import observations_only_history
    data,request=observations_only_history()
    plain=assess(data,request)
    data['traffic_data']=material();data['source']['traffic_history']=deepcopy(data['traffic_data']['source_version'])
    current=assess(data,request);checked(current)
    for key in ('windows','daily','availability','limitations'):
        assert current[key]==plain[key]
    assert current['traffic_context']['automatic_numeric_policy_input'] is False
    assert '동시 도로 활동량 관측' in html_report(current)
    assert '동시 도로 활동량 관측' not in html_report(plain)
    assert 'traffic_context' in csv_report(current)
    for key,value in [('matched_sites',99),('policy_effect_validated',True),('causal_policy_effect',10)]:
        bad=deepcopy(current);bad['traffic_context'][key]=value
        bad['content_hash']=fingerprint({k:v for k,v in bad.items() if k!='content_hash'})
        with pytest.raises(ValueError,match='교통 비교'):checked(bad)


def test_actual_sources_and_same_case_direct_workbook_sum():
    from clicomap.data_access.traffic_history import load_traffic
    from clicomap.data_access.question_history import load_history
    from clicomap.planning.question_history import assess,checked
    import openpyxl
    data=load_history('11680',event_id='airkorea_1026')
    request=dict(question='강남구2025년1월22일 실제 관측',region='11680',region_name='서울 강남구',start='2025-01-15',days=15,event_id='airkorea_1026')
    doc=assess(data,request);checked(doc);traffic=doc['traffic_context']
    assert traffic['matched_sites']==12 and traffic['candidate_sites']==20
    chosen={(r['station_id'],r['direction'],r['movement']) for r in traffic['stations']}
    path=Path('data/traffic_history/2026-10-25/raw/topis_volume_202501.xlsx')
    book=openpyxl.load_workbook(path,read_only=True,data_only=True)
    totals={20250115:[],20250122:[]}
    for row in book['2025년 01월'].iter_rows(min_row=2,values_only=True):
        if row[0] in totals and (row[3],row[4],row[5]) in chosen:
            assert len(row[6:])==24 and all(type(v) in (int,float) for v in row[6:])
            totals[row[0]].append(sum(row[6:]))
    book.close()
    assert [len(totals[k]) for k in totals]==[12,12]
    assert sum(totals[20250122])==635008 and sum(totals[20250115])==607822
    assert traffic['case_comparison']['event_minus_prior_week']==27186
    assert traffic['case_comparison']['after_minus_before'] is None
    assert load_traffic('26110') is None
    assert traffic['windows'][0]['valid_days']==11 and traffic['windows'][1]['valid_days']==6
    from clicomap.reporting.traffic_history import summary,chart_svg
    assert '635,008대/일' in summary(traffic) and '27,186대/일' in summary(traffic)
    assert '전후 평균 차이는 미산출' in summary(traffic) and '공고일=0' in chart_svg(traffic)


def test_source_corruption_fails_without_fabricating_or_erasing_pm(monkeypatch):
    import clicomap.data_access.question_history as module
    def broken(region):raise ValueError('synthetic source corruption')
    monkeypatch.setattr(module,'load_traffic',broken)
    data=module.load_history('11680')
    assert not data['observed'].empty and 'traffic_data' not in data
    assert '미확보' in data['source']['traffic_history_status'] and 'ValueError' in data['source']['traffic_history_error']


@pytest.mark.parametrize('change',['original_bytes','foreign_url','panel_path','raw_revision'])
def test_verified_source_and_cache_guards(tmp_path,change):
    import shutil
    from clicomap.data_access.traffic_history import load_traffic,revisions,FOLDER,CODE
    root=Path.cwd();folder=root/FOLDER
    manifest=json.loads((folder/'source_manifest.json').read_text('utf-8'))
    files=[FOLDER/'source_manifest.json',FOLDER/'validation-v2.json',FOLDER/'raw/daily-v2.parquet']
    files += [Path(s['path']) for s in manifest['sources']]
    files += [Path(f'clicomap/{part}/traffic_history.py') for part in CODE]
    for name in files:
        target=tmp_path/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(root/name,target)
    assert load_traffic('11680',tmp_path)['rows']
    before=revisions(tmp_path)
    if change in ('original_bytes','raw_revision'):
        target=tmp_path/manifest['sources'][1]['path'];target.write_bytes(target.read_bytes()+b'changed')
    elif change=='foreign_url':
        manifest['sources'][1]['url']='https://unverified.example/traffic'
        (tmp_path/FOLDER/'source_manifest.json').write_text(json.dumps(manifest),'utf-8')
    else:
        path=tmp_path/FOLDER/'validation-v2.json';doc=json.loads(path.read_text('utf-8'))
        doc['panel']['path']='../outside.parquet';path.write_text(json.dumps(doc),'utf-8')
    assert revisions(tmp_path)!=before
    with pytest.raises(ValueError):load_traffic('11680',tmp_path)


def test_observed_seoul_address_aliases_preserve_source_and_do_not_map_gyeonggi(tmp_path):
    import openpyxl
    from scripts.research.build_traffic_history import parse
    book=openpyxl.Workbook();sheet=book.active
    sheet.append(['일자','요일','지점명','지점번호','방향','구분']+[f'{h}시' for h in range(24)])
    locations=book.create_sheet('수집지점 주소 및 좌표');locations.append(['지점번호','명칭','유형','위도','경도','주소',None,None,None])
    addresses=['서울시 노원구 합성','서울특별시 노원구 합성','서울시, 노원구 합성','서울 노원구 합성','경기도 노원구 합성']
    for i,address in enumerate(addresses):
        sheet.append([20250101,'일','합성',str(i),'유입','합성구간']+[1]*24)
        locations.append([str(i),'합성','합성',37.5,127.,address,None,None,None])
    path=tmp_path/'source.xlsx';book.save(path)
    result=parse(path,dict(observation_month='2025-01',id='synthetic',sha256='a'*64,path='synthetic.xlsx'),{'노원구':'11350'})
    assert list(result.region)==['11350']*4+[''] and list(result.address)==addresses


def test_corrected_mapping_keeps_v1_frozen_and_adds_only_reviewed_alias_sites():
    from clicomap.data_access.traffic_history import load_traffic
    from clicomap.data_access.replay_predictions import digest
    folder=Path('data/traffic_history/2026-10-25')
    old=json.loads((folder/'validation.json').read_text('utf-8'));new=json.loads((folder/'validation-v2.json').read_text('utf-8'))
    assert digest(Path(old['panel']['path']))==old['panel']['sha256']
    assert all(m['unmapped_rows']==620 for m in old['months']) and all(m['unmapped_rows']==496 for m in new['months'])
    assert any(r['station_id']=='D-10' for r in load_traffic('11350')['rows'])
    assert any(r['station_id']=='B-32' for r in load_traffic('11500')['rows'])
