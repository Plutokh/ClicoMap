"""Read-only verified archived station packets for descriptive question context."""
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
from urllib.parse import urlsplit
from .paths import REPOSITORY
from .replay_predictions import digest,code_digest
from clicomap.utils.file_revision import file_revision
from clicomap.planning.surface_reference import CONTRACT,verify_source

FOLDER=Path('data/surface_reference/2026-10-26')
MANIFEST=FOLDER/'source_manifest.json';VALIDATION=FOLDER/'validation.json'
REVIEWED_MANIFEST='76eb9f1dd4b35054dfe5a123445f0118e0a61c7cd54884c88cdd806361c31690'
REVIEWED_VALIDATION='89c52cc8778655036766f6727450fdd12d5ffe86cea027c478d8b0ab291b1767'


def _inside(root,name):
    path=(root/name).resolve()
    if not path.is_relative_to(root.resolve()):raise ValueError('지상 근거 경로가 저장소 밖입니다.')
    return path


def revisions(repository=REPOSITORY):
    root=Path(repository);files=[root/MANIFEST,root/VALIDATION]
    try:
        m=json.loads((root/MANIFEST).read_text('utf-8'))
        for group in ('source_files','definitions','dependencies','packets'):
            for source in m[group]:
                files.append(_inside(root,source['path']))
                if source.get('receipt'):files.append(_inside(root,source['receipt']['path']))
    except (OSError,ValueError,TypeError,KeyError):pass
    files += [root/f'clicomap/{part}/surface_reference.py' for part in ('data_access','planning','reporting','dashboard')]
    return tuple(file_revision(p) for p in files)


def verified_archive(repository=REPOSITORY):
    root=Path(repository)
    if digest(root/MANIFEST)!=REVIEWED_MANIFEST or digest(root/VALIDATION)!=REVIEWED_VALIDATION:
        raise ValueError('검수한 지상 보관 원장 버전이 다릅니다.')
    m=json.loads((root/MANIFEST).read_text('utf-8'));v=json.loads((root/VALIDATION).read_text('utf-8'))
    if m['contract']!=CONTRACT or v['contract']!=CONTRACT or m['validation']!=dict(path=VALIDATION.as_posix(),sha256=REVIEWED_VALIDATION):
        raise ValueError('지상 원장의 검수 계약이 다릅니다.')
    for group in ('source_files','definitions','dependencies','packets'):
        if m[group]!=v[group]:raise ValueError('지상 검수 대상 목록이 다릅니다.')
        for source in m[group]:
            path=_inside(root,source['path'])
            if path.stat().st_size!=source['bytes'] or digest(path)!=source['sha256']:raise ValueError('지상 원본·파생 파일의 지문이 다릅니다.')
            if source.get('receipt'):
                receipt=source['receipt'];p=_inside(root,receipt['path'])
                if p.stat().st_size!=receipt['bytes'] or digest(p)!=receipt['sha256']:raise ValueError('지상 원 수집 영수증이 다릅니다.')
                proof=json.loads(p.read_text('utf-8'));url=urlsplit(proof['url'])
                if (proof['status']!=200 or proof['method']!='GET' or proof['url']!=source['url'] or
                    proof['sha256']!=source['sha256'] or proof['bytes']!=source['bytes'] or
                    proof['retrieved_at']!=source['retrieved_at'] or datetime.fromisoformat(proof['retrieved_at']).tzinfo is None or url.scheme!='https'):
                    raise ValueError('지상 출처와 실제 GET 기록이 다릅니다.')
    for source in m['station_sources'].values():verify_source(source)
    return m,v


def load_reference(region,repository=REPOSITORY):
    if not str(region).startswith(('11','26')):return None
    root=Path(repository);m,_=verified_archive(root)
    source=next(s for s in m['station_sources'].values() if str(region).startswith(s['region_prefix']))
    source=deepcopy(source)
    packet=next(p for p in m['packets'] if p['station']==source['station'])
    payload=_inside(root,packet['path']).read_bytes()
    source['code_sha256']={f'clicomap/{part}/surface_reference.py':code_digest(root/f'clicomap/{part}/surface_reference.py') for part in ('data_access','planning','reporting')}
    # Keep only compressed bytes in the UI material cache; no I/O in the planner.
    return dict(version=1,region=region,archive=payload,source_version=source)
