"""Verified read-only ERA5 UTC-day panels, independent of frozen daily pipelines."""
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
from urllib.parse import urlsplit
import pandas as pd
import pyarrow.parquet as pq
from .paths import REPOSITORY
from .replay_predictions import digest, code_digest
from clicomap.utils.file_revision import file_revision
from clicomap.planning.weather_clock import CONTRACT, fingerprint

FOLDER=Path('data/weather_clock/2026-10-26')
MANIFEST=FOLDER/'source_manifest.json'
VALIDATION=FOLDER/'validation.json'
REVIEWED_MANIFEST='4bdfdac033e4969cc42c1210204cada42897639ab22fafbbe894b7ad14db6749'
REVIEWED_VALIDATION='934706751fc7be85398380871c3760f45dc5f17c36b6d5b05c1c3d9088243238'
ACQUISITION_NOTE='기존 CDS 원본과 수집 기록을 재사용했습니다. 원본 수집시각은 기록된 값만 보존하며2024년1월은 미확인입니다. 새 기상 관측을 수집한 것이 아닙니다.'


def _inside(root,path):
    candidate=(root/path).resolve()
    if not candidate.is_relative_to(root.resolve()):raise ValueError('기상 근거 경로가 저장소 밖입니다.')
    return candidate


def revisions(repository=REPOSITORY):
    root=Path(repository);files=[root/MANIFEST,root/VALIDATION]
    try:
        m=json.loads((root/MANIFEST).read_text('utf-8'))
        files += [root/s['path'] for k in ('sources','dependencies','panels') for s in m[k]]
    except (OSError,ValueError,KeyError,TypeError):pass
    files += [root/f'clicomap/{part}/weather_clock.py' for part in ('data_access','planning','reporting','dashboard')]
    return tuple(file_revision(p) for p in files)


def verified_archive(repository=REPOSITORY):
    root=Path(repository);m=json.loads((root/MANIFEST).read_text('utf-8'));v=json.loads((root/VALIDATION).read_text('utf-8'))
    if (digest(root/MANIFEST)!=REVIEWED_MANIFEST or digest(root/VALIDATION)!=REVIEWED_VALIDATION or
        m.get('version')!=1 or m.get('contract')!=CONTRACT or v.get('contract')!=CONTRACT or
        m.get('validation')!=dict(path=VALIDATION.as_posix(),sha256=REVIEWED_VALIDATION) or
        v.get('numeric_profile_complete') is not True or v.get('all_months_equal') is not True):
        raise ValueError('검수한 같은 시각 기상 원장 버전이 다릅니다.')
    for group in ('sources','dependencies','panels'):
        if m[group]!=v[group] or len({s['id'] for s in m[group]})!=len(m[group]):raise ValueError('기상 검수 대상·키가 다릅니다.')
        for s in m[group]:
            path=_inside(root,s['path'])
            if path.stat().st_size!=s['bytes'] or digest(path)!=s['sha256']:raise ValueError('기상 원본·의존 자료·시간 원장의 지문이 다릅니다.')
    monthly=[s for s in m['sources'] if 'month' in s]
    if len(monthly)!=14 or len({s['month'] for s in monthly})!=14:raise ValueError('기상 월별 원본 범위가 다릅니다.')
    deps={s['id']:s for s in m['dependencies']}
    for s in monthly:
        receipt=json.loads((root/deps['collection_'+s['month']]['path']).read_text('utf-8'))
        if (receipt['state']!='verified' or receipt['sha256']!=s['sha256'] or receipt['size_bytes']!=s['bytes'] or
            receipt.get('retrieved_at')!=s['retrieved_at'] or receipt['request']!=s['request']):raise ValueError('기존 기상 수집 기록과 원본 연결이 다릅니다.')
    for s in (s for s in m['sources'] if 'month' not in s):
        url=urlsplit(s['url']);final=urlsplit(s['final_url']);stamp=datetime.fromisoformat(s['retrieved_at'])
        if (s['method']!='GET' or s['status']!=200 or url.scheme!='https' or url.hostname!='confluence.ecmwf.int' or
            final.hostname!=url.hostname or final.scheme!='https' or stamp.tzinfo is None):raise ValueError('공식 기상 시각 정의의 수집 근거를 확인하세요.')
    return m,v


def load_clock(region,repository=REPOSITORY):
    root=Path(repository);m,v=verified_archive(root);panels={p['id']:p for p in m['panels']}
    grid=json.loads((root/panels['weights']['path']).read_text('utf-8'))
    if region not in grid['regions']:raise ValueError('기상 공간 경계에 지역이 없습니다.')
    rows=[]
    for panel in m['panels']:
        if panel['id']=='weights':continue
        path=root/panel['path']
        if pq.read_metadata(path).num_rows!=panel['rows']:raise ValueError('기상 시간 원장 행 수가 다릅니다.')
        frame=pd.read_parquet(path,filters=[('region','==',region)])
        if list(frame)!=['region','utc_date','source_id','source_time_offset','values']:raise ValueError('UTC 기상 원장의 열이 다릅니다.')
        for row in frame.to_dict('records'):
            row['source_time_offset']=int(row['source_time_offset'])
            row['values']={f:[None if x is None or pd.isna(x) else float(x) for x in vector] for f,vector in row['values'].items()}
            rows.append(row)
    rows.sort(key=lambda r:r['utc_date'])
    if len({r['utc_date'] for r in rows})!=len(rows):raise ValueError('UTC 기상 원장 날짜가 중복되었습니다.')
    source=dict(contract=deepcopy(CONTRACT),region=region,manifest_sha256=REVIEWED_MANIFEST,validation_sha256=REVIEWED_VALIDATION,
        verified_sources=deepcopy(m['sources']),verified_dependencies=deepcopy(m['dependencies']),verified_panels=deepcopy(m['panels']),
        base_weather_sha256=next(d['sha256'] for d in m['dependencies'] if d['id']=='base_weather_daily'),
        native_grid=dict(latitude=grid['latitude'],longitude=grid['longitude'],order=grid['order']),region_weights=grid['regions'][region],
        region_day_sha256={r['utc_date']:fingerprint(r) for r in rows},profiles=deepcopy(v['profiles']),
        daily_reconciliation=deepcopy(v['daily_reconciliation']),acquisition_note=ACQUISITION_NOTE,
        code_sha256={f'clicomap/{part}/weather_clock.py':code_digest(root/f'clicomap/{part}/weather_clock.py') for part in ('data_access','planning','reporting')})
    verify_snapshot(source,root)
    return dict(version=1,region=region,rows=rows,source_version=source)


def verify_snapshot(source,repository=REPOSITORY):
    """Verify archived metadata and regional checksum without recalculating any values."""
    root=Path(repository)
    if digest(root/MANIFEST)!=REVIEWED_MANIFEST or digest(root/VALIDATION)!=REVIEWED_VALIDATION:raise ValueError('기상 검수 영수증 버전이 다릅니다.')
    m=json.loads((root/MANIFEST).read_text('utf-8'));v=json.loads((root/VALIDATION).read_text('utf-8'))
    expected=dict(contract=CONTRACT,manifest_sha256=REVIEWED_MANIFEST,validation_sha256=REVIEWED_VALIDATION,
        verified_sources=m['sources'],verified_dependencies=m['dependencies'],verified_panels=m['panels'],
        profiles=v['profiles'],daily_reconciliation=v['daily_reconciliation'],acquisition_note=ACQUISITION_NOTE,
        base_weather_sha256=next(d['sha256'] for d in m['dependencies'] if d['id']=='base_weather_daily'))
    if any(source.get(k)!=value for k,value in expected.items()):raise ValueError('기상 출처 스냅샷이 검수 원문과 다릅니다.')
    regional={k:source[k] for k in ('region','native_grid','region_weights','region_day_sha256')}
    if fingerprint(regional)!=m['regional_checksums'].get(source['region']):raise ValueError('지역 기상 격자·날짜 지문이 검수 원장과 다릅니다.')
