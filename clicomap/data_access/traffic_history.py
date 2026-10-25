"""Verified TOPIS count panel; never fill missing regions or infer fleet VKT."""
from copy import deepcopy
from pathlib import Path
import json
from urllib.parse import urlsplit
import pandas as pd
from .paths import REPOSITORY
from .replay_predictions import digest,code_digest
from clicomap.utils.file_revision import file_revision

FOLDER=Path('data/traffic_history/2026-10-25')
CODE=('data_access','planning','reporting')


def revisions(repository=REPOSITORY):
    root=Path(repository);folder=root/FOLDER
    files=[folder/'source_manifest.json',folder/'validation-v2.json',folder/'raw/daily-v2.parquet',
           folder/'raw/topis_volume_202501.xlsx',folder/'raw/topis_volume_2025_catalogue.json',
           root/'clicomap/data/raw/road_expansion_2026-10-22/topis_volume_202401.xlsx']
    files += [root/f'clicomap/{part}/traffic_history.py' for part in CODE]
    return tuple(file_revision(p) for p in files)


def load_traffic(region,repository=REPOSITORY):
    root=Path(repository).resolve();folder=root/FOLDER
    if not isinstance(region,str) or len(region)!=5 or not region.isdigit():
        raise ValueError('교통 관측의 시군구 코드를 확인하세요.')
    if not region.startswith('11'):
        return None
    manifest_path=folder/'source_manifest.json';validation_path=folder/'validation-v2.json'
    manifest=json.loads(manifest_path.read_text('utf-8'));validation=json.loads(validation_path.read_text('utf-8'))
    if manifest.get('version')!=1 or validation.get('version')!=2:
        raise ValueError('교통 관측 검수 버전을 확인하세요.')
    sources=manifest['sources']
    if len(sources)!=3 or len({s['id'] for s in sources})!=3:
        raise ValueError('교통 원본 목록이 다릅니다.')
    checked=[]
    for source in sources:
        path=(root/source['path']).resolve()
        url=urlsplit(source['url'])
        if url.scheme!='https' or url.hostname!='topis.seoul.go.kr':
            raise ValueError('교통 원문의 공식 출처 주소를 확인하세요.')
        if not (path.is_relative_to((folder/'raw').resolve()) or
                path==(root/'clicomap/data/raw/road_expansion_2026-10-22/topis_volume_202401.xlsx').resolve()):
            raise ValueError('교통 원본 경로 범위가 다릅니다.')
        if source.get('status')!='downloaded' or digest(path)!=source['sha256'] or path.stat().st_size!=source['bytes']:
            raise ValueError('교통 원본 해시가 검수 기록과 다릅니다.')
        checked.append(dict(id=source['id'],path=source['path'],sha256=source['sha256'],bytes=source['bytes'],url=source['url'],
            observation_month=source.get('observation_month'),publication_date=source.get('publication_date'),reused=source.get('reused',False)))
    if checked!=validation.get('sources'):
        raise ValueError('교통 자료와 본문 검수 출처가 다릅니다.')
    panel_path=(root/validation['panel']['path']).resolve()
    if panel_path!=(folder/'raw/daily-v2.parquet').resolve() or digest(panel_path)!=validation['panel']['sha256']:
        raise ValueError('교통 일별 원장이 검수 기록과 다릅니다.')
    panel=pd.read_parquet(panel_path)
    if len(panel)!=validation['panel']['rows']:
        raise ValueError('교통 원장 행수가 다릅니다.')
    selected=panel.loc[panel.region.eq(region)].copy()
    # JSON conversion preserves nulls; no zero filling or resampling.
    rows=json.loads(selected.to_json(orient='records',force_ascii=False,double_precision=15))
    source=dict(evidence_stage='published_detector_counts_not_policy_effect',
        manifest_sha256=digest(manifest_path),validation_sha256=digest(validation_path),
        panel_sha256=validation['panel']['sha256'],verified_sources=checked,
        code_sha256={f'clicomap/{part}/traffic_history.py':code_digest(root/f'clicomap/{part}/traffic_history.py') for part in CODE},
        measurement_boundary=validation['measurement_boundary'],day_label=validation['day_label'],zeros=validation['zeros'])
    return dict(version=1,region=region,rows=rows,source_version=deepcopy(source))
