"""Verified older PM originals; preserve the preceding two-month archive and fallback."""
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
import hashlib,json
import pandas as pd
from . import pm_clock as legacy
from .paths import REPOSITORY
from .replay_predictions import digest,code_digest
from clicomap.utils.file_revision import file_revision

FOLDER=Path('data/pm_clock/2026-10-26-history')
PANEL=FOLDER/'raw/hour-cells.parquet'
DATASETS={
    'airkorea_202201':dict(path='airkorea/2022/2022년 1월.xlsx',month='2022-01',sha256='59dd9dec94a121f2fa83d7d90f704f7714cd8677b256b17873bb5823f803f611',bytes=28117965),
    'airkorea_202301':dict(path='airkorea/2023/2023년 1월.xlsx',month='2023-01',sha256='2c7cd0d2fee3e7dfdc2535d9dee1d7a3c2b4a5dc331620563c55aef0ce81dd8e',bytes=30918538)}
HTTP_SOURCES={
    'guideline_2022':(FOLDER/'raw/guideline_2022.pdf','https://www.airkorea.or.kr/jfile/readDownloadFile.do?fileId=1867bddca8666&fileSeq=1&uploadMode=db&useSecurity='),
    'seoul_station_list':(FOLDER/'raw/seoul_station_list.json','https://cleanair.seoul.go.kr/information/monitorListAjax'),
    'seoul_station_landing':(FOLDER/'raw/seoul_station_landing.html','https://cleanair.seoul.go.kr/information/monitorList.do')}
GUIDELINE_SHA='06d5d2c9436798978a122850e146cafb049532d9e71f3b439d6e323d1b17af00'
ADDITIONAL_HOUR_EVIDENCE=dict(source_id='guideline_2022',pdf_page=177,printed_page=171,
    rule='AirKorea/NAMIS 한 시간 자료의 종료시각 표기 예외;02:00:00~02:59:59는03시 자료')
IDENTITY_POLICY=dict(version=1,street_rule='first_two_tokens_parentheses_suffix_whitespace_strict_road_building_v1',
    required_reference='station_boundary_crosswalk_same_code_region_street',physical_history_verified=False,current_seoul_reference_is_historical=False)
DEPENDENCIES={**{k:legacy.DEPENDENCIES[k] for k in ('geography','station_crosswalk','base_pm_daily')},
    'previous_manifest':legacy.FOLDER/'source_manifest.json','previous_validation':legacy.FOLDER/'validation.json',
    'previous_panel':legacy.PANEL,'hour_parser_code':Path('clicomap/data_access/pm_clock.py')}
for _year in (2022,2023):
    for _label,_suffix in [('monthly_metadata','.json'),('monthly_daily','.parquet')]:
        DEPENDENCIES[f'{_label}_{_year}01']=Path(f'clicomap/data/processed/pm_partitions/{_year}_{_year}년 1월{_suffix}')
ACQUISITION_NOTE='2022~2025년1월 PM은 기존 보관본이며 최초 수집 요청·시각은 미확인입니다. 지침과 현재 서울 측정소 목록의 실제 HTTP 수집 기록을 분리합니다.'
PUBLICATION_NOTE=legacy.PUBLICATION_NOTE+' 현재 측정소 목록은 과거 위치·기기 이력이나 연속성을 증명하지 않습니다.'
FALLBACK_NOTE='2022·2023년 추가 원장 또는 주소 대조 근거를 검증하지 못해 기존2024·2025년1월 시간대 비교만 유지합니다. 추가 연도는 미확보이며0이 아닙니다.'


def revisions(repository=REPOSITORY):
    root=Path(repository)
    paths=[FOLDER/'source_manifest.json',FOLDER/'validation.json',PANEL,*DEPENDENCIES.values(),
        *[Path(v['path']) for v in DATASETS.values()],*[p for p,_ in HTTP_SOURCES.values()],Path('clicomap/data_access/pm_clock_history.py')]
    return legacy.revisions(root)+tuple(file_revision(root/p) for p in paths)


def verified_archive(repository):
    root=Path(repository);m=json.loads((root/FOLDER/'source_manifest.json').read_text('utf-8'));v=json.loads((root/FOLDER/'validation.json').read_text('utf-8'))
    if (m.get('version')!=1 or v.get('version')!=1 or m.get('hourly_data_new_download') is not False or
        m.get('identity_policy')!=IDENTITY_POLICY or m.get('additional_hour_evidence')!=ADDITIONAL_HOUR_EVIDENCE or
        m.get('acquisition_note')!=ACQUISITION_NOTE or m.get('publication_note')!=PUBLICATION_NOTE or
        v.get('sources')!=m.get('sources') or v.get('dependencies')!=m.get('dependencies') or
        v.get('identity_policy')!=IDENTITY_POLICY or v.get('additional_hour_evidence')!=ADDITIONAL_HOUR_EVIDENCE):
        raise ValueError('추가 PM 연도·주소 대조·종료시각 계약이 다릅니다.')
    paths={**{k:Path(s['path']) for k,s in DATASETS.items()},**{k:p for k,(p,_) in HTTP_SOURCES.items()}}
    for group,expected in [(m['sources'],paths),(m['dependencies'],DEPENDENCIES)]:
        if len(group)!=len(expected) or {s['id'] for s in group}!=set(expected):raise ValueError('추가 PM 출처 범위를 확인하세요.')
        for s in group:
            p=root/expected[s['id']]
            if s['path']!=expected[s['id']].as_posix() or digest(p)!=s['sha256'] or p.stat().st_size!=s['bytes']:
                raise ValueError('추가 PM 원문·근거의 경로·해시·바이트가 다릅니다.')
    sources={s['id']:s for s in m['sources']}
    for key,known in DATASETS.items():
        s=sources[key]
        if (any(s.get(k)!=value for k,value in known.items()) or s.get('request') is not None or s.get('retrieved_at') is not None or
            s.get('acquisition')!='preexisting_local_archive'):raise ValueError('보관 PM의 미확인 최초 수집 이력을 구분하세요.')
        meta=json.loads((root/DEPENDENCIES['monthly_metadata_'+key.removeprefix('airkorea_')]).read_text('utf-8'))
        if meta['sha256']!=s['sha256'] or meta['size_bytes']!=s['bytes']:raise ValueError('기존 PM 처리 버전과 다릅니다.')
    for key,(_,url) in HTTP_SOURCES.items():
        s=sources[key];stamp=datetime.fromisoformat(s['retrieved_at']);final=urlsplit(s['final_url'])
        if (s.get('url')!=url or s.get('method')!='GET' or s.get('status')!=200 or stamp.tzinfo is None or
            final.scheme!='https' or final.hostname!=urlsplit(url).hostname or final.username or final.password):
            raise ValueError('공식 주소·시각 근거의 실제 수집 이력이 다릅니다.')
    if sources['guideline_2022']['sha256']!=GUIDELINE_SHA:raise ValueError('검토한2022지침 PDF가 다릅니다.')
    if (v.get('daily_reconciliation',{}).get('all_months_equal') is not True or v['panel']['path']!=PANEL.as_posix() or
        digest(root/PANEL)!=v['panel']['sha256']):raise ValueError('추가 PM 시간 원장·결측 달력 대조가 다릅니다.')
    return m,v


def load_current_pm_clock(region,repository=REPOSITORY):
    root=Path(repository);old=legacy.load_pm_clock(region,root)
    try:
        manifest,validation=verified_archive(root);frame=pd.read_parquet(root/PANEL)
        if set(frame)!=set(legacy.FIELDS) or len(frame)!=validation['panel']['rows'] or frame.duplicated(['source_id','date','station_key']).any():
            raise ValueError('추가 PM 시간 원장 열·행·고유 키가 다릅니다.')
        rows=json.loads(frame.loc[frame.region.eq(region)].to_json(orient='records',force_ascii=False,double_precision=15))
        for row in rows:
            row['valid_hours']=int(row['valid_hours']);row['published_zero_hours']=int(row['published_zero_hours'])
            row['source_rows']=[None if p is None else int(p) for p in row['source_rows']]
        all_rows=sorted(old['rows']+rows,key=lambda r:(r['date'],r['source_id'],r['station_key']))
        references=pd.read_parquet(root/DEPENDENCIES['station_crosswalk'])
        references=references.loc[references.sgg_code.eq(region),['station_code','address_key','sgg_code','주소','source_file','source_sha256']]
        refs=json.loads(references.to_json(orient='records',force_ascii=False));codes={r['station_code'] for r in all_rows}
        seoul=json.loads((root/HTTP_SOURCES['seoul_station_list'][0]).read_text('utf-8'))
        if not isinstance(seoul,list) or len({r['stationId'] for r in seoul})!=len(seoul) or any(r['stationCalss']!='1' for r in seoul):
            raise ValueError('현재 서울 도시대기 목록의 코드·측정망을 확인하세요.')
        current=[{k:r[k] for k in ('stationId','stationNm','stationAdr','beginYear')} for r in seoul if r['stationId'] in codes]
        source=deepcopy(old['source_version']);source.update(version=2,identity_policy=deepcopy(IDENTITY_POLICY),
            additional_hour_evidence=deepcopy(ADDITIONAL_HOUR_EVIDENCE),station_address_reference=refs,current_seoul_reference=current,
            history_manifest_sha256=digest(root/FOLDER/'source_manifest.json'),history_validation_sha256=digest(root/FOLDER/'validation.json'),
            history_panel_sha256=validation['panel']['sha256'],acquisition_note=ACQUISITION_NOTE,publication_note=PUBLICATION_NOTE)
        source['verified_sources']+=deepcopy(manifest['sources'])
        existing={d['id']:d for d in source['verified_dependencies']}
        for dep in manifest['dependencies']:
            if dep['id'] in existing and existing[dep['id']]!=dep:raise ValueError('새 원장과 기존 의존 자료 버전이 다릅니다.')
            existing[dep['id']]=deepcopy(dep)
        source['verified_dependencies']=list(existing.values())
        source['source_row_limits'].update({p['source_id']:p['raw_rows']+1 for p in validation['profiles']})
        source['region_day_sha256']={stamp:hashlib.sha256(json.dumps([r for r in all_rows if r['date']==stamp],ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest() for stamp in sorted({r['date'] for r in all_rows})}
        source['code_sha256']['clicomap/data_access/pm_clock_history.py']=code_digest(root/'clicomap/data_access/pm_clock_history.py')
        return dict(version=2,region=region,rows=all_rows,source_version=source)
    except (OSError,ValueError,TypeError,KeyError):
        old['history_status']=FALLBACK_NOTE;return old
