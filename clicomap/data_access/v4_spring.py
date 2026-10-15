"""Reviewed fresh-period comparison; no operational/policy-effect promotion."""
import json
from pathlib import Path
import hashlib
import pandas as pd
from .paths import REPOSITORY

ROOT=REPOSITORY/'data/pm_v4_spring_validation/2026-10-15'


def load_tables(root=ROOT):
    root=Path(root)
    meta=json.loads((root/'evaluation.json').read_text(encoding='utf-8'))
    if meta['point_models_retrained'] or meta['policy_effect_validated']:
        raise ValueError('새 기간 검증의 범위가 다릅니다.')
    digest=lambda path:hashlib.sha256(Path(path).read_bytes()).hexdigest()
    for name,sha in meta['outputs'].items():
        if Path(name).name!=name or digest(root/name)!=sha:raise ValueError('새 기간 검증 원장이 다릅니다.')
    protocol=json.loads((root/'protocol.json').read_text(encoding='utf-8'))
    if digest(root/'protocol.json')!=meta['protocol_sha256']:raise ValueError('동결 평가 기준이 다릅니다.')
    for model in protocol['models'].values():
        if digest(REPOSITORY/model['path'])!=model['sha256']:raise ValueError('동결 모형이 다릅니다.')
    amendment=json.loads((root/'pre_target_io_amendment.json').read_text(encoding='utf-8'))
    for name,sha in protocol['source_code_sha256'].items():
        if digest(root/amendment['original_code_archive'])!=sha or digest(REPOSITORY/name)!=amendment['new_sha256']:
            raise ValueError('모형 검증 코드의 보관 기록이 다릅니다.')
    return (pd.read_csv(root/'metrics.csv'),pd.read_csv(root/'regional_metrics.csv',dtype={'sgg_code':str}),
        pd.read_csv(root/'paired_uncertainty.csv'),meta)
