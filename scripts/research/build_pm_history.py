"""Reconcile older urban hours, preserving explicitly missing region-day calendar rows."""
from pathlib import Path
from copy import deepcopy
import json,sys
import pandas as pd
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.data_access.pm_clock import parse_workbook
from clicomap.data_access.pm_clock_history import FOLDER,PANEL,DATASETS,DEPENDENCIES,IDENTITY_POLICY,ADDITIONAL_HOUR_EVIDENCE
from clicomap.data_access.replay_predictions import digest
from clicomap.pipeline.common import RegionMapper
from collect_pm_clock_sources import save,json_bytes


def reconcile(daily,monthly,global_month,source,region_codes):
    keys=['sgg_code','date'];cols=keys+['pm25','station_count','reporting_stations','valid_hours']
    a=daily[cols].sort_values(keys).reset_index(drop=True)
    pd.testing.assert_frame_equal(a,monthly[cols].sort_values(keys).reset_index(drop=True),check_dtype=False,check_exact=True)
    if not monthly.source_sha256.eq(source['sha256']).all():raise ValueError('월별 PM 원문의 지문이 다릅니다.')
    shared=global_month.merge(a[keys],on=keys,how='inner',validate='one_to_one')
    pd.testing.assert_frame_equal(a,shared[cols].sort_values(keys).reset_index(drop=True),check_dtype=False,check_exact=True)
    if not shared.source_sha256.eq(source['sha256']).all():raise ValueError('통합 PM 원문의 지문이 다릅니다.')
    extra=global_month.merge(a[keys],on=keys,how='left',indicator=True,validate='one_to_one').query('_merge == "left_only"')
    if (not extra.pm25.isna().all() or not extra[['station_count','reporting_stations','valid_hours']].eq(0).all().all() or
        not extra.quality_flag.eq('no_station_data').all() or not extra.is_interpolated.eq(False).all() or
        not extra.source_sha256.isna().all() or not extra.source_file.isna().all()):raise ValueError('지역 관측 없는 달력 행에 값·출처가 생겼습니다.')
    month=pd.Period(source['month'],freq='M');dates=pd.date_range(month.start_time,month.end_time,freq='D')
    expected=pd.MultiIndex.from_product([sorted(region_codes),dates],names=keys)
    actual=pd.MultiIndex.from_frame(global_month[keys])
    if actual.has_duplicates or set(actual)!=set(expected):raise ValueError('통합 PM의 고정 지역·날짜 달력이 다릅니다.')
    return dict(source_id=source['id'],monthly_rows=len(a),base_series_rows=len(global_month),common_rows=len(shared),
        exact_numeric_values_equal=True,empty_calendar_rows=len(extra),empty_calendar_regions=sorted(extra.sgg_code.unique()),
        empty_calendar_rule='PM null/counts0/no_station_data/not_interpolated/null_source; not observed zeros')


def main():
    m=json.loads((ROOT/FOLDER/'source_manifest.json').read_text('utf-8'))
    for s in m['sources']+m['dependencies']:
        p=ROOT/s['path']
        if digest(p)!=s['sha256'] or p.stat().st_size!=s['bytes']:raise ValueError('추가 PM 원문·의존 자료 버전이 다릅니다.')
    mapper=RegionMapper(station_crosswalk=pd.read_parquet(ROOT/DEPENDENCIES['station_crosswalk']))
    base=pd.read_parquet(ROOT/DEPENDENCIES['base_pm_daily']);profiles=[];rows=[];checks=[]
    for s in m['sources']:
        if s['id'] not in DATASETS:continue
        vectors,daily,profile=parse_workbook(ROOT/s['path'],s,mapper);rows+=vectors;profiles.append(profile)
        monthly=pd.read_parquet(ROOT/DEPENDENCIES['monthly_daily_'+s['month'].replace('-','')])
        current=base.loc[base.date.dt.strftime('%Y-%m').eq(s['month'])]
        checks.append(reconcile(daily,monthly,current,s,base.sgg_code.unique()));print(json.dumps(profile,ensure_ascii=False),flush=True)
    frame=pd.DataFrame(rows).sort_values(['region','date','station_key','source_id']).reset_index(drop=True)
    candidate=ROOT/'tmp/planning/pm_history_years/history-candidate.parquet';frame.to_parquet(candidate,index=False);save(ROOT/PANEL,candidate.read_bytes())
    v=dict(version=1,sources=deepcopy(m['sources']),dependencies=deepcopy(m['dependencies']),identity_policy=IDENTITY_POLICY,
        additional_hour_evidence=ADDITIONAL_HOUR_EVIDENCE,panel=dict(path=PANEL.as_posix(),sha256=digest(ROOT/PANEL),rows=len(frame),columns=list(frame)),
        profiles=profiles,daily_reconciliation=dict(all_months_equal=True,rows=checks),
        physical_history_verified=False,current_station_metadata_is_historical=False)
    save(ROOT/FOLDER/'validation.json',json_bytes(v));print(json.dumps(dict(rows=len(frame),reconciliation=checks),ensure_ascii=False))


if __name__=='__main__':main()
