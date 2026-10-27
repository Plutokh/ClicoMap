"""Admit reconciled monthly originals; --rebuild independently regenerates their panels."""
from pathlib import Path
from datetime import datetime
from urllib.parse import urlsplit
import argparse,json,sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
import pandas as pd
from clicomap.data_access import pm_clock as legacy,pm_clock_history as history
from clicomap.data_access.pm_clock_catalog import FOLDER,MANIFEST,VALIDATION,HTTP_SOURCES,GUIDELINE_SHA,ACQUISITION_NOTE
from clicomap.planning.pm_clock import MONTH_CATALOG_CONTRACT
from clicomap.data_access.replay_predictions import digest
from clicomap.pipeline.common import RegionMapper
from build_pm_history import reconcile


def encoded(value):return (json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf-8')
def save(path,raw):
    if path.exists():
        if path.read_bytes()!=raw:raise ValueError('기존 검수 원장·원문을 덮어쓰지 않습니다: '+str(path))
    else:path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
def record(key,path):return dict(id=key,path=path.as_posix(),bytes=(ROOT/path).stat().st_size,sha256=digest(ROOT/path))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--profiles',type=Path,required=True)
    parser.add_argument('--sources',type=Path,required=True);parser.add_argument('--rebuild',action='store_true');args=parser.parse_args()
    profiles=json.loads(args.profiles.read_text('utf-8'))
    if not profiles or not all(p.get('profile_complete') is True for p in profiles):raise ValueError('모든 월별 원본·일평균 대조를 완료해야 합니다.')
    legacy.verified_archive(ROOT);history.verified_archive(ROOT)
    prior_months={s['month'] for s in (*legacy.DATASETS.values(),*history.DATASETS.values())}
    if len({p['month'] for p in profiles})!=len(profiles) or {p['month'] for p in profiles}&prior_months:raise ValueError('이미 보관한 월을 중복 추가하지 않습니다.')
    dependency_paths={k:history.DEPENDENCIES[k] for k in ('geography','station_crosswalk','base_pm_daily','hour_parser_code')}
    dependency_paths.update(history_manifest=history.FOLDER/'source_manifest.json',history_validation=history.FOLDER/'validation.json',history_panel=history.PANEL)
    sources=[];panels=[];checks=[];approved=[]
    base=pd.read_parquet(ROOT/dependency_paths['base_pm_daily'])
    mapper=RegionMapper(station_crosswalk=pd.read_parquet(ROOT/dependency_paths['station_crosswalk']))
    for entry in sorted(profiles,key=lambda p:p['month']):
        s=entry['source'].copy();month=entry['month'];year,number=map(int,month.split('-'));suffix=month.replace('-','')
        if s['id']!='airkorea_'+suffix or s['path']!=f'airkorea/{year}/{year}년 {number}월.xlsx':raise ValueError('월별 원문 경로·키가 다릅니다.')
        path=ROOT/s['path']
        if digest(path)!=s['sha256'] or path.stat().st_size!=s['bytes']:raise ValueError('원본 바이트 버전이 다릅니다.')
        for label,extension in [('monthly_metadata','.json'),('monthly_daily','.parquet')]:
            expected=f'clicomap/data/processed/pm_partitions/{year}_{year}년 {number}월{extension}'
            if entry['metadata_path' if extension=='.json' else 'daily_path']!=expected:raise ValueError('검수한 월별 처리 경로가 다릅니다.')
            dependency_paths[label+'_'+suffix]=Path(expected)
        meta=json.loads((ROOT/entry['metadata_path']).read_text('utf-8'))
        if meta['sha256']!=s['sha256'] or meta['size_bytes']!=s['bytes']:raise ValueError('기존 월별 처리 기록의 원본이 다릅니다.')
        candidate=(ROOT/entry['panel']['path']).resolve()
        if not candidate.is_relative_to((ROOT/'tmp/planning/pm_hour_catalog').resolve()):raise ValueError('검수 후보 경로를 확인하세요.')
        if args.rebuild:
            rows,daily,profile=legacy.parse_workbook(path,s,mapper)
            frame=pd.DataFrame(rows).sort_values(['region','date','station_key','source_id']).reset_index(drop=True)
            check=reconcile(daily,pd.read_parquet(ROOT/entry['daily_path']),base.loc[base.date.dt.strftime('%Y-%m').eq(month)],s,base.sgg_code.unique())
            if profile!=entry['profile'] or check!=entry['reconciliation']:raise ValueError('원본 재집계와 선행 검수 결과가 다릅니다.')
            candidate=ROOT/'tmp/planning/pm_hour_catalog'/('rebuild-'+s['id']+'.parquet');frame.to_parquet(candidate,index=False)
        if digest(candidate)!=entry['panel']['sha256']:raise ValueError('검수한 월별 후보 원장이 다릅니다.')
        frame=pd.read_parquet(candidate)
        if (set(frame)!=set(legacy.FIELDS) or len(frame)!=entry['profile']['station_days'] or
            frame.duplicated(['source_id','date','station_key']).any() or not frame.source_id.eq(s['id']).all() or
            not frame.date.str.startswith(month).all() or entry['reconciliation']['exact_numeric_values_equal'] is not True):
            raise ValueError('월별 원장의 구조·기존 일평균 검수 결과가 다릅니다.')
        target=FOLDER/'raw'/(s['id']+'.parquet');save(ROOT/target,candidate.read_bytes())
        panels.append(dict(**record(s['id'],target),rows=len(frame)));approved.append(entry['profile']);checks.append(entry['reconciliation'])
        sources.append(dict(**s,acquisition='preexisting_local_archive',request=None,retrieved_at=None))
    for key,url in HTTP_SOURCES.items():
        filename=key+('.pdf' if key.endswith('part1') else '.html');p=args.sources/filename
        r=json.loads(p.with_name(p.name+'.source.json').read_text('utf-8'));stamp=datetime.fromisoformat(r['retrieved_at']);final=urlsplit(r['final_url'])
        if (r['url']!=url or r['method']!='GET' or r['status']!=200 or stamp.tzinfo is None or final.scheme!='https' or final.hostname!='www.keco.or.kr' or
            digest(p)!=r['sha256'] or p.stat().st_size!=r['bytes']):raise ValueError('시간 표기 문서의 실제 수집 이력이 다릅니다.')
        if key.endswith('part1') and r['sha256']!=GUIDELINE_SHA:raise ValueError('시각 정의를 검토한 지침 PDF가 다릅니다.')
        if key.endswith('landing') and not all(t in p.read_text('utf-8') for t in ('대기오염측정망 설치 운영지침(2016)','2017-01-17','201701170510459480')):
            raise ValueError('지침 공식 게시물 본문·첨부를 확인하세요.')
        target=FOLDER/'raw'/filename;save(ROOT/target,p.read_bytes())
        source={k:r[k] for k in ('url','method','status','final_url','retrieved_at','content_type','bytes','sha256')}
        source.update(id=key,path=target.as_posix(),acquisition='actual_http_download');sources.append(source)
        save((ROOT/target).with_name(filename+'.source.json'),encoded(source))
    dependencies=[record(k,p) for k,p in dependency_paths.items()]
    common=dict(version=1,contract=MONTH_CATALOG_CONTRACT,sources=sources,dependencies=dependencies,panels=panels)
    validation=dict(**common,profiles=approved,all_months_equal=True,daily_reconciliation=checks)
    save(ROOT/VALIDATION,encoded(validation))
    manifest=dict(**common,acquisition_note=ACQUISITION_NOTE,validation=dict(path=VALIDATION.as_posix(),sha256=digest(ROOT/VALIDATION),bytes=(ROOT/VALIDATION).stat().st_size))
    save(ROOT/MANIFEST,encoded(manifest))
    print(json.dumps(dict(manifest_sha256=digest(ROOT/MANIFEST),validation_sha256=digest(ROOT/VALIDATION),months=len(panels),station_days=sum(p['rows'] for p in panels),sources=len(sources),dependencies=len(dependencies)),ensure_ascii=False))


if __name__=='__main__':main()
