"""Read reviewed public facts; originals are optional local research caches."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from .paths import REPOSITORY
from clicomap.utils.file_revision import file_revision

FOLDER=Path('data/municipal_portfolio/2026-10-28')


def revisions(repository=REPOSITORY):
    return tuple(file_revision(Path(repository)/FOLDER/name) for name in ('catalog.json','manifest.json'))


def load_portfolio(repository=REPOSITORY):
    folder=Path(repository)/FOLDER
    raw=(folder/'catalog.json').read_bytes();manifest=json.loads((folder/'manifest.json').read_text('utf-8'))
    canonical_lf=manifest.get('catalog_hash_basis')=='UTF-8 bytes with LF line endings'
    checked=raw.replace(b'\r\n',b'\n') if canonical_lf else raw
    if manifest.get('version')!=1 or sha256(checked).hexdigest()!=manifest.get('catalog_sha256'):
        raise ValueError('실행 정책의 검토 자료·해시가 다릅니다.')
    catalog=json.loads(raw)
    if catalog.get('version')!='municipal_action_catalog_v1' or len(catalog.get('sources',[]))!=manifest['source_count']:
        raise ValueError('실행 정책 자료의 버전을 확인하세요.')
    # Verify reused tracked derivatives when present; never require ignored caches.
    missing=[]
    for item in catalog['reused']:
        path=(Path(repository)/item['path']).resolve()
        if not path.is_relative_to(Path(repository).resolve()):raise ValueError('근거 경로가 저장소 밖입니다.')
        if path.exists():
            content=path.read_bytes()
            if (sha256(content).hexdigest()!=item['sha256'] and
                sha256(content.replace(b'\r\n',b'\n')).hexdigest()!=item.get('lf_normalized_sha256')):
                raise ValueError('재사용한 공개 검토 자료가 변경됐습니다.')
        else:missing.append(item['path'])
    return dict(catalog=deepcopy(catalog),versions=dict(catalog_sha256=manifest['catalog_sha256'],
        manifest_sha256=sha256((folder/'manifest.json').read_bytes().replace(b'\r\n',b'\n')).hexdigest(),
        reused_derivatives_absent=missing,raw_originals_required_for_runtime=False))
