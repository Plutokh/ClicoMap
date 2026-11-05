"""Load versioned regional evidence without network calls or implicit fallback."""
import json
from hashlib import sha256
from .paths import DataPaths, REPOSITORY


def load_regional_iam(paths=None):
    paths = paths or DataPaths.from_environment()
    directory = (REPOSITORY/'data/regional_iam/2026-10-30' if paths.data_root == (REPOSITORY/'clicomap/data').resolve()
                 else paths.processed/'regional_iam')
    manifest = json.loads((directory/'data_manifest.json').read_text(encoding='utf-8'))
    values = {}
    for name in ('evidence.json','observations.json'):
        raw = (directory/name).read_bytes()
        if sha256(raw).hexdigest() != manifest[name]:
            raise ValueError('지역 통합평가 자료의 지문이 변경되었습니다: '+name)
        values[name] = json.loads(raw)
    return values['evidence.json'], values['observations.json']
