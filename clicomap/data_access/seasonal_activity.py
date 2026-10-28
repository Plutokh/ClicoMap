"""Reviewed national monthly gas profile; no raw PDF is needed at runtime."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re

from .paths import REPOSITORY
from clicomap.planning.calendar_activity import validate_profile

FOLDER=Path('data/seasonal_activity/2026-10-29')


def load_seasonal_activity(repository=REPOSITORY):
    folder=Path(repository)/FOLDER
    raw=(folder/'profile.json').read_bytes().replace(b'\r\n',b'\n')
    manifest_raw=(folder/'manifest.json').read_bytes().replace(b'\r\n',b'\n')
    def nonfinite(value):raise ValueError('월별 자료에 유한하지 않은 숫자가 있습니다.')
    manifest=json.loads(manifest_raw,parse_constant=nonfinite);profile=json.loads(raw,parse_constant=nonfinite)
    if manifest.get('version')!=1 or manifest.get('hash_basis')!='UTF-8 bytes with LF line endings' or sha256(raw).hexdigest()!=manifest.get('profile_sha256'):
        raise ValueError('월별 가스 이용 자료의 버전·해시가 다릅니다.')
    validate_profile(profile)
    source=profile.get('source',{})
    if source!=manifest.get('source') or not re.fullmatch('[0-9a-f]{64}',source.get('sha256','')) or not source.get('url','').startswith('https://'):
        raise ValueError('월별 가스 이용 자료의 원문 출처를 확인하세요.')
    if source.get('pdf_page')!=64 or source.get('printed_page')!=52 or not profile.get('limits'):
        raise ValueError('월별 자료의 원문 위치와 대용 한계가 필요합니다.')
    if manifest.get('raw_original_required_for_runtime') is not False:
        raise ValueError('실행 환경은 원문PDF 캐시에 의존하지 않아야 합니다.')
    return dict(profile=deepcopy(profile),versions=dict(profile_sha256=sha256(raw).hexdigest(),manifest_sha256=sha256(manifest_raw).hexdigest(),raw_original_required=False))
