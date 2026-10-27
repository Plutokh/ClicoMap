"""Reviewed TOPIS link-hour aggregates; no detector-count or fleet-VKT join."""
from pathlib import Path
import json
import re
from urllib.parse import urlsplit
import pandas as pd

from .paths import REPOSITORY
from .replay_predictions import digest, code_digest
from clicomap.utils.file_revision import file_revision

FOLDER = Path('data/traffic_speed/2026-10-25')
CODE = ('data_access', 'planning', 'reporting')


def revisions(repository=REPOSITORY):
    root = Path(repository)
    files = ['source_manifest.json', 'validation-v2.json', 'links-v2.json', 'raw/link_days-v2.parquet',
             'raw/topis_speed_202501.xlsx', 'raw/topis_speed_202401.xlsx',
             'raw/topis_speed_2025_catalogue.json', 'raw/topis_speed_2024_catalogue.json',
             'method_sources.json','raw/seoul_2025_annual_method.html','raw/seoul_speed_portal.html']
    return tuple(file_revision(root/FOLDER/p) for p in files) + tuple(
        file_revision(root/f'clicomap/{part}/traffic_speed.py') for part in CODE)


def _checked(repository):
    root = Path(repository).resolve(); folder = root/FOLDER
    manifest_path = folder/'source_manifest.json'; validation_path = folder/'validation-v2.json'
    manifest = json.loads(manifest_path.read_text('utf-8'))
    validation = json.loads(validation_path.read_text('utf-8'))
    if (manifest.get('version') != 1 or validation.get('version') != 2 or
            validation.get('structured_panel_ready') is not True or
            validation.get('source_manifest_sha256') != digest(manifest_path)):
        raise ValueError('속도 자료의 원문·검수 버전을 확인하세요.')
    sources = manifest['sources']
    if len(sources) != 4 or len({s['id'] for s in sources}) != 4:
        raise ValueError('속도 원본 목록이 다릅니다.')
    for source in sources:
        path = (root/source['path']).resolve(); url = urlsplit(source['url'])
        if (not path.is_relative_to((folder/'raw').resolve()) or url.scheme != 'https' or
                url.hostname != 'topis.seoul.go.kr' or source.get('status') != 'downloaded' or
                digest(path) != source['sha256'] or path.stat().st_size != source['bytes']):
            raise ValueError('속도 원본의 경로·공식 출처·해시가 다릅니다.')
    for key, name in [('panel', 'raw/link_days-v2.parquet'), ('index', 'links-v2.json')]:
        path = (root/validation[key]['path']).resolve()
        if path != (folder/name).resolve() or digest(path) != validation[key]['sha256']:
            raise ValueError('속도 원장 또는 링크 목록이 검수 기록과 다릅니다.')
    methods=json.loads((folder/'method_sources.json').read_text('utf-8'))
    if methods.get('version')!=1 or len(methods['sources'])!=2:
        raise ValueError('속도 방법 설명 원문의 목록이 다릅니다.')
    for source in methods['sources']:
        path=(root/source['path']).resolve();url=urlsplit(source['url'])
        if (not path.is_relative_to((folder/'raw').resolve()) or url.scheme!='https' or
            url.hostname not in ('www.seoul.go.kr','data.seoul.go.kr') or
            digest(path)!=source['sha256'] or path.stat().st_size!=source['bytes']):
            raise ValueError('속도 방법 설명 원문의 공식 출처·해시가 다릅니다.')
    source_version = dict(evidence_stage='published_link_hourly_aggregates_not_fleet_speeds',
        manifest_sha256=digest(manifest_path), validation_sha256=digest(validation_path),
        panel_sha256=validation['panel']['sha256'], verified_sources=sources,method_sources=methods['sources'],
        hour_labels={p['month']: p['hour_labels'] for p in validation['profiles']},
        code_sha256={f'clicomap/{part}/traffic_speed.py': code_digest(root/f'clicomap/{part}/traffic_speed.py') for part in CODE},
        hourly_alignment_verified=False, point_detector_link_join_verified=False,
        fleet_vkt_distribution_observed=False, distance_unit_verified=False)
    return root, folder, validation, source_version


def _region(region):
    if not isinstance(region, str) or not re.fullmatch(r'\d{5}', region):
        raise ValueError('속도 자료의 시군구 코드를 확인하세요.')
    return region.startswith('11')


def load_links(region, repository=REPOSITORY):
    if not _region(region): return []
    _, folder, _, _ = _checked(repository)
    rows = json.loads((folder/'links-v2.json').read_text('utf-8'))
    selected = [r for r in rows if r['region'] == region]
    # A link with renamed metadata remains one selectable ID; row identity is checked later.
    result = {}
    for row in sorted(selected, key=lambda r: (r['last_date'], r['first_date'])):
        result[row['link_id']] = row
    return sorted(result.values(), key=lambda r: (r['road'], r['link_id']))


def load_speed(region, link_id, repository=REPOSITORY):
    if not _region(region): return None
    if not isinstance(link_id, str) or not re.fullmatch(r'\d{10}', link_id):
        raise ValueError('속도 링크 ID는10자리입니다.')
    root, _, validation, source = _checked(repository)
    frame = pd.read_parquet(root/validation['panel']['path'], filters=[('region', '==', region), ('link_id', '==', link_id)])
    if frame.empty: raise ValueError('선택 지역에 연결한 속도 링크가 없습니다.')
    rows = json.loads(frame.to_json(orient='records', force_ascii=False, double_precision=15))
    return dict(version=1, region=region, link_id=link_id, rows=rows, source_version=source)
