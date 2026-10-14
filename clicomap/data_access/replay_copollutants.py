"""Read frozen retrospective gas observations on their actual KST source day."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

MANIFEST = Path(__file__).resolve().parents[2] / 'data/event_replay/2026-10-14/copollutant_sources.json'
FIELDS = {'no2_ppb': ('NO₂', 'ppb'), 'co_ppm': ('CO', 'ppm'), 'o3_ppb': ('O₃', 'ppb')}
SOURCE_COLUMNS = {'no2_ppb': ('state_no2_day_lag1', 1000.),
                  'co_ppm': ('state_co_day_lag1', 1.), 'o3_ppb': ('state_o3_day_lag1', 1000.)}


def digest(path):
    with Path(path).open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def observation_days(frame):
    """The frozen predictor date is source day +1, not the observation date."""
    columns = ['sgg_code', 'date', *(c for c, _ in SOURCE_COLUMNS.values())]
    out = frame[columns].copy(deep=True)
    out['sgg_code'] = out.sgg_code.astype(str).str.zfill(5)
    out['date'] = pd.to_datetime(out.date, errors='coerce') - pd.Timedelta(days=1)
    if out.date.isna().any() or out.duplicated(['sgg_code', 'date']).any():
        raise ValueError('오염물질 원장의 지역·날짜가 없거나 중복되었습니다.')
    for field, (column, factor) in SOURCE_COLUMNS.items():
        values = pd.to_numeric(out[column], errors='coerce')
        out[field] = values.where(np.isfinite(values) & values.ge(0)) * factor
    return out[['sgg_code', 'date', *FIELDS]]


def load_copollutants(data_root, codes, start, end, manifest_path=MANIFEST):
    manifest = json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    paths = {key: Path(data_root) / item['path'] for key, item in manifest['inputs'].items()}
    for key, path in paths.items():
        if digest(path) != manifest['inputs'][key]['sha256']:
            raise ValueError('오염물질 원장이 확인한 출처 기록과 일치하지 않습니다.')
    quality = json.loads(paths['quality'].read_text(encoding='utf-8'))
    if quality['units']['NO2_CO_O3'] != 'ppm as published by AirKorea' or not quality['convention'].startswith('Prior KST day only;'):
        raise ValueError('오염물질의 단위·관측일 규칙을 확인할 수 없습니다.')
    filters = [('sgg_code', 'in', codes), ('date', '>=', pd.Timestamp(start) + pd.Timedelta(days=1)),
               ('date', '<=', pd.Timestamp(end) + pd.Timedelta(days=1))]
    frame = pd.read_parquet(paths['daily'], columns=['sgg_code', 'date', *(c for c, _ in SOURCE_COLUMNS.values())], filters=filters)
    provenance = dict(manifest, quality_rule='도시대기 측정소별 해당 물질 18시간 이상 → 시군구 측정소 등가 평균',
                      observation_day='원장의 예측 대상일 − 1일 (한국시간)', forecast_availability_verified=False)
    return observation_days(frame), provenance
