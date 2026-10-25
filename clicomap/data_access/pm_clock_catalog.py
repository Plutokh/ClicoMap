"""Approved monthly originals, with explicit fallback to the preceding verified archive."""
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
import hashlib,json,re
import pandas as pd
import pyarrow.parquet as pq
from . import pm_clock as legacy
from . import pm_clock_history as history
from .paths import REPOSITORY
from .replay_predictions import digest,code_digest
from clicomap.planning.pm_clock import MONTH_CATALOG_CONTRACT
from clicomap.utils.file_revision import file_revision

FOLDER=Path('data/pm_clock/2026-10-26-months')
MANIFEST=FOLDER/'source_manifest.json';VALIDATION=FOLDER/'validation.json'
REVIEWED_MANIFEST_SHA='47550c1c9efd0451a2c216998c0a07eb673d31f6cc3d7b3ab7411c1c309b3829'
HTTP_SOURCES={
    'guideline_2016_part1':'https://www.keco.or.kr/download.do?uuid=201701170510459480',
    'guideline_2016_landing':'https://www.keco.or.kr/group04/lay1/bbs/S299T713C722/A/164/view.do?article_seq=41832&condition=&cpage=1&keyword=&rows=10'}
GUIDELINE_SHA='ad0cd70b11a002a4c7f8b6a5ee7da343bdcd9675a01ca21e5bddd509a87a0d81'
FALLBACK_NOTE='월 경계 확장 원장·검수 근거를 확인하지 못해 기존 검증 PM 시간 원장만 유지합니다. 추가 월은 미확보이며0이 아닙니다.'
ACQUISITION_NOTE='월별 PM은 기존 보관 원본을 재사용하며 최초 요청·수집일은 미확인입니다.2016지침의2017년 게시일과2026년 실제 다운로드 기록을 구분합니다.'


def _inside(root,relative):
    p=Path(relative)
    if p.is_absolute() or (root/p).resolve().is_relative_to(root.resolve()) is False:raise ValueError('PM 카탈로그의 저장소 내부 경로를 확인하세요.')
    return root/p


def revisions(repository=REPOSITORY):
    root=Path(repository);paths=[MANIFEST,VALIDATION,Path('clicomap/data_access/pm_clock_catalog.py')]
    try:
        if digest(root/MANIFEST)==REVIEWED_MANIFEST_SHA:
            m=json.loads((root/MANIFEST).read_text('utf-8'))
            paths += [Path(s['path']) for s in m['sources']+m['dependencies']+m['panels']]
    except (OSError,ValueError,KeyError,TypeError):pass
    return history.revisions(root)+tuple(file_revision(_inside(root,p)) for p in paths)


def verified_archive(repository=REPOSITORY):
    root=Path(repository)
    if digest(root/MANIFEST)!=REVIEWED_MANIFEST_SHA:raise ValueError('승인한 월별 카탈로그의 버전 지문이 다릅니다.')
    m=json.loads((root/MANIFEST).read_text('utf-8'))
    if m.get('version')!=1 or m.get('contract')!=MONTH_CATALOG_CONTRACT or m.get('acquisition_note')!=ACQUISITION_NOTE:
        raise ValueError('월별 PM 검수·수집 이력 계약이 다릅니다.')
    if m['validation']['path']!=VALIDATION.as_posix() or digest(root/VALIDATION)!=m['validation']['sha256']:
        raise ValueError('월별 PM 검수 결과의 지문이 다릅니다.')
    v=json.loads((root/VALIDATION).read_text('utf-8'))
    if (v.get('version')!=1 or v.get('contract')!=MONTH_CATALOG_CONTRACT or
        any(v.get(k)!=m.get(k) for k in ('sources','dependencies','panels')) or v.get('all_months_equal') is not True):
        raise ValueError('월별 원문·원장·일평균 검수 기록이 다릅니다.')
    for group in ('sources','dependencies','panels'):
        items=m[group]
        if len({s['id'] for s in items})!=len(items):raise ValueError('PM 카탈로그의 출처 키가 중복되었습니다.')
        for s in items:
            p=_inside(root,s['path'])
            if digest(p)!=s['sha256'] or p.stat().st_size!=s['bytes']:raise ValueError('PM 카탈로그 원문·원장·의존 자료의 버전이 다릅니다.')
    dependencies={s['id']:s for s in m['dependencies']};old_months={s['month'] for s in (*legacy.DATASETS.values(),*history.DATASETS.values())}
    datasets=[s for s in m['sources'] if 'month' in s];months=[s['month'] for s in datasets]
    if not datasets or len(set(months))!=len(months) or set(months)&old_months:raise ValueError('PM 원문 월이 기존 원장과 중복되었습니다.')
    for s in datasets:
        month=s['month']
        if not re.fullmatch(r'\d{4}-(?:0[1-9]|1[0-2])',month):raise ValueError('카탈로그 월 형식을 확인하세요.')
        year,number=map(int,month.split('-'));suffix=month.replace('-','')
        if (s['id']!='airkorea_'+suffix or s['path']!=f'airkorea/{year}/{year}년 {number}월.xlsx' or
            s.get('acquisition')!='preexisting_local_archive' or s.get('request') is not None or s.get('retrieved_at') is not None):
            raise ValueError('보관 월별 PM의 원본 경로·미확인 수집 이력을 구분하세요.')
        expected=f'clicomap/data/processed/pm_partitions/{year}_{year}년 {number}월.json'
        if dependencies['monthly_metadata_'+suffix]['path']!=expected:raise ValueError('월별 처리 기록 경로가 다릅니다.')
        meta=json.loads((root/expected).read_text('utf-8'))
        if meta['sha256']!=s['sha256'] or meta['size_bytes']!=s['bytes']:raise ValueError('기존 월별 원본 지문이 다릅니다.')
    proofs={s['id']:s for s in m['sources'] if 'month' not in s}
    if set(proofs)!=set(HTTP_SOURCES):raise ValueError('검토한 과거 시간 표기 근거가 다릅니다.')
    for key,url in HTTP_SOURCES.items():
        s=proofs[key];stamp=datetime.fromisoformat(s['retrieved_at']);final=urlsplit(s['final_url'])
        if (s.get('url')!=url or s.get('method')!='GET' or s.get('status')!=200 or stamp.tzinfo is None or
            final.scheme!='https' or final.hostname!='www.keco.or.kr' or final.username or final.password):
            raise ValueError('과거 시간 표기 근거의 실제 수집 이력이 다릅니다.')
    if proofs['guideline_2016_part1']['sha256']!=GUIDELINE_SHA:raise ValueError('검토한2016지침 원문이 다릅니다.')
    if ({p['id'] for p in m['panels']}!={s['id'] for s in datasets} or
        {p['source_id'] for p in v['profiles']}!={s['id'] for s in datasets}):raise ValueError('월별 원장·검수 범위가 다릅니다.')
    for panel in m['panels']:
        if panel['path']!=(FOLDER/'raw'/(panel['id']+'.parquet')).as_posix():raise ValueError('월별 시간 원장 경로가 다릅니다.')
    return m,v


def load_current_pm_clock(region,repository=REPOSITORY):
    root=Path(repository);old=history.load_current_pm_clock(region,root)
    try:
        if old['version']!=2:raise ValueError('선행 주소 대조 원장을 확인하세요.')
        manifest,validation=verified_archive(root);rows=[]
        for panel in manifest['panels']:
            path=root/panel['path'];metadata=pq.read_metadata(path)
            if metadata.num_rows!=panel['rows']:raise ValueError('PM 월별 시간 원장 행 수가 다릅니다.')
            frame=pd.read_parquet(path,filters=[('region','==',region)])
            if set(frame)!=set(legacy.FIELDS) or frame.duplicated(['source_id','date','station_key']).any():
                raise ValueError('PM 월별 시간 원장 열·키가 다릅니다.')
            selected=json.loads(frame.to_json(orient='records',force_ascii=False,double_precision=15))
            for row in selected:
                if row['source_id']!=panel['id'] or row['region']!=region:raise ValueError('월별 원장 지역·원본 연결이 다릅니다.')
                row['valid_hours']=int(row['valid_hours']);row['published_zero_hours']=int(row['published_zero_hours'])
                row['source_rows']=[None if p is None else int(p) for p in row['source_rows']]
            rows+=selected
        all_rows=sorted(old['rows']+rows,key=lambda r:(r['date'],r['source_id'],r['station_key']))
        if len({(r['date'],r['station_key']) for r in all_rows})!=len(all_rows):raise ValueError('이전 원장과 추가 월의 측정소·날짜가 중복되었습니다.')
        source=deepcopy(old['source_version']);source['verified_sources']+=deepcopy(manifest['sources'])
        deps={d['id']:d for d in source['verified_dependencies']}
        for dep in manifest['dependencies']:
            if dep['id'] in deps and deps[dep['id']]!=dep:raise ValueError('선행 원장과 월별 카탈로그 의존 버전이 다릅니다.')
            deps[dep['id']]=deepcopy(dep)
        source['verified_dependencies']=list(deps.values())
        source['month_catalog']=dict(contract=deepcopy(MONTH_CATALOG_CONTRACT),manifest_sha256=digest(root/MANIFEST),
            validation_sha256=digest(root/VALIDATION),catalogued_months=sorted(s['month'] for s in source['verified_sources'] if 'month' in s))
        source['source_row_limits'].update({p['source_id']:p['raw_rows']+1 for p in validation['profiles']})
        source['region_day_sha256']={stamp:hashlib.sha256(json.dumps([r for r in all_rows if r['date']==stamp],ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest() for stamp in sorted({r['date'] for r in all_rows})}
        source['acquisition_note']=ACQUISITION_NOTE
        source['code_sha256']['clicomap/data_access/pm_clock_catalog.py']=code_digest(root/'clicomap/data_access/pm_clock_catalog.py')
        return dict(version=2,region=region,rows=all_rows,source_version=source)
    except (OSError,ValueError,TypeError,KeyError):
        old['catalog_status']=FALLBACK_NOTE;return old
