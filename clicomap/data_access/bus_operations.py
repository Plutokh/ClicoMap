"""Verified official route settlement records at their published grain."""
from copy import deepcopy
from pathlib import Path
import json
from urllib.parse import urlsplit
import pandas as pd
from .paths import REPOSITORY
from .replay_predictions import digest, code_digest
from clicomap.utils.file_revision import file_revision

FOLDER = Path('data/bus_operations/2026-10-25')
REVIEW_FILES = ('source_manifest.json','validation.json','routes.json','fleet_fuel.json','cost_rules.json')


def revisions(repository=REPOSITORY):
    root = Path(repository)
    return tuple(file_revision(root/FOLDER/name) for name in REVIEW_FILES) + tuple(
        file_revision(p) for p in sorted((root/FOLDER/'raw').glob('*'))) + tuple(
        file_revision(root/f'clicomap/{part}/bus_operations.py') for part in ('data_access','planning','reporting'))


def _checked(repository):
    root = Path(repository).resolve()
    folder = root/FOLDER
    data = {Path(name).stem:json.loads((folder/name).read_text('utf-8')) for name in REVIEW_FILES}
    manifest, validation = data['source_manifest'], data['validation']
    if any(v.get('version')!=1 for v in data.values()):
        raise ValueError('버스 자료 검토 버전을 확인하세요.')
    sources = manifest['sources']
    if len(sources)!=7 or len({s['id'] for s in sources})!=7 or validation['sources']!=sources:
        raise ValueError('버스 원문 목록과 검토 기록이 다릅니다.')
    for source in sources:
        path = (root/source['path']).resolve()
        parsed = urlsplit(source['url'])
        if (parsed.scheme!='https' or parsed.hostname not in ('data.seoul.go.kr','datafile.seoul.go.kr','news.seoul.go.kr') or
                not path.is_relative_to((folder/'raw').resolve()) or
                digest(path)!=source['sha256'] or path.stat().st_size!=source['bytes']):
            raise ValueError('공식 버스 원문 경로·해시를 확인하세요.')
    normalized = validation['normalized']
    path = (root/normalized['path']).resolve()
    if (not path.is_relative_to((folder/'raw').resolve()) or digest(path)!=normalized['sha256'] or
            path.stat().st_size!=normalized['bytes']):
        raise ValueError('버스 일별 검토 원장이 변경되었습니다.')
    if (validation['distance_header']!='운행거리(m)' or
            validation['distance_unit_status']!='unverified_published_header_m' or
            validation['duplicate_keys']!=0 or validation['missing_cells']!=0):
        raise ValueError('거리 단위 미검증·버스 정산 자료 품질 경계를 확인하세요.')
    return root, data, path


def load_routes(region, repository=REPOSITORY):
    if not isinstance(region, str) or len(region)!=5 or not region.isdigit():
        raise ValueError('버스 비교 지역을 확인하세요.')
    if not region.startswith('11'):
        return []
    _, data, _ = _checked(repository)
    return deepcopy(data['routes']['routes'])


def load_operations(region, route, repository=REPOSITORY):
    routes = load_routes(region, repository)
    info = next((r for r in routes if r['route']==route),None)
    if info is None:
        raise ValueError('확보한 서울 노선명을 직접 선택하세요.')
    root, data, path = _checked(repository)
    frame = pd.read_parquet(path, filters=[('route','==',route)]).sort_values('date')
    if (len(frame)!=info['source_days'] or frame.duplicated(['date','route']).any() or
            frame.date.min()!=info['first'] or frame.date.max()!=info['last'] or
            abs(float(frame.trips.sum())-info['trips'])>1e-6 or
            abs(float(frame.distance_as_published.sum())-info['distance_as_published'])>1e-6):
        raise ValueError('선택 노선의 원장과 검수 집계가 다릅니다.')
    source = dict(version=1,retrieved_on=data['source_manifest']['retrieved_on'],
        manifest_sha256=digest(root/FOLDER/'source_manifest.json'),
        review_sha256={name:digest(root/FOLDER/name) for name in REVIEW_FILES[1:]},
        normalized=deepcopy(data['validation']['normalized']),
        verified_sources=deepcopy(data['source_manifest']['sources']),
        code_sha256={f'clicomap/{part}/bus_operations.py':code_digest(root/f'clicomap/{part}/bus_operations.py')
                     for part in ('data_access','planning','reporting')})
    return dict(version=1,route=route,rows=frame.to_dict('records'),
        distance_unit_status=data['validation']['distance_unit_status'],source_version=source,
        supporting_evidence=dict(fleet_fuel=data['fleet_fuel'],cost_rules=data['cost_rules']))
