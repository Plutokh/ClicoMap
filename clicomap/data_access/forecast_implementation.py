"""Read forecast inputs and feature contributions bound to their outlook archive."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
from math import fsum, isclose, isfinite

import pandas as pd

from .paths import REPOSITORY


SCHEMA = 'forecast_implementation_traces_v2'
PARAMETERS_FILE = 'ridge-parameters.json'
GROUPS = ('features', 'filled_features', 'contributions')
TERMS = ('intercept', 'prior_pm', 'calendar', 'weather', 'floor')
MODELS = {'persistence', 'ridge_original_features', 'ridge_augmented'}


@dataclass(frozen=True)
class ForecastTraces:
    rows: pd.DataFrame
    ridge: dict


def load_traces(paths, source_files, selection_digest):
    directory = (REPOSITORY / 'data/forecast_implementation/2026-11-17'
                 if paths.data_root == (REPOSITORY / 'clicomap/data').resolve()
                 else paths.processed / 'forecast_implementation')
    manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
    if (manifest['schema'] not in (SCHEMA, 'forecast_implementation_traces_v1') or manifest['source_files'] != source_files
            or manifest['selection_sha256'] != selection_digest):
        raise ValueError('이 특성별 계산 자료의 원장 또는 중심 모형 선택이 일치하지 않습니다.')
    data = (directory / 'center-traces.parquet').read_bytes()
    if sha256(data).hexdigest() != manifest['sha256']:
        raise ValueError('특성별 계산 자료의 파일 지문이 일치하지 않습니다.')
    records = pd.read_parquet(BytesIO(data))
    if (list(records.index.names) != ['region', 'date'] or not records.index.is_unique
            or len(records) != manifest['rows'] or records.index.get_level_values('region').nunique() != manifest['regions']
            or not {*TERMS, 'center', 'upper_increment', 'method'} <= set(records)
            or not set(records['method']) <= MODELS):
        raise ValueError('특성별 계산 자료의 행과 모형을 확인하세요.')
    models = {}
    if manifest['schema'] == SCHEMA:
        parameters = (directory / PARAMETERS_FILE).read_bytes().replace(b'\r\n', b'\n')
        if sha256(parameters).hexdigest() != manifest['ridge_parameters_sha256']:
            raise ValueError('Ridge 학습 계수의 파일 지문이 일치하지 않습니다.')
        models = json.loads(parameters)
        expected = records.loc[records.method.ne('persistence'), 'method'].groupby(level='region').first().to_dict()
        if not isinstance(models, dict) or {key: model['method'] for key, model in models.items()} != expected:
            raise ValueError('Ridge 학습 계수의 지역과 모형이 일치하지 않습니다.')
    return ForecastTraces(records, models)


def trace_for(records, region, day, *, center, upper):
    """Confirm that feature contributions reassemble the saved point prediction."""
    try:
        row = records.rows.loc[(region, pd.Timestamp(day))]
    except KeyError:
        return None
    if not isclose(center, row['center'], abs_tol=1e-9, rel_tol=1e-9):
        raise ValueError('특성별 계산 자료와 보관 중심 예측값이 다릅니다.')
    if not isclose(upper, center+row['upper_increment'], abs_tol=1e-9, rel_tol=1e-9):
        raise ValueError('특성별 계산 자료와 보관 예측 상한이 다릅니다.')
    values = row.dropna().to_dict()
    contributions = {key.removeprefix('contributions.'): value for key, value in values.items()
                     if key.startswith('contributions.')}
    if (not contributions or not isclose(center, fsum(row[k] for k in TERMS), abs_tol=1e-9, rel_tol=1e-9)
            or not isclose(center, fsum([row['intercept'], row['floor'], *contributions.values()]), abs_tol=1e-9, rel_tol=1e-9)):
        raise ValueError('특성별 기여의 합과 보관 중심 예측값이 다릅니다.')
    features = {key: values.get('features.'+key) for key in contributions}
    filled = {key: values['filled_features.'+key] for key, value in features.items() if value is None}
    fit = records.ridge.get(region)
    standardization = {}
    if fit:
        parameters = fit['features']
        if set(parameters) != set(contributions) or fit['method'] != row['method']:
            raise ValueError('보관 특성과 Ridge 학습 계수가 일치하지 않습니다.')
        for key, contribution in contributions.items():
            median, mean, scale, coefficient = (parameters[key][name] for name in ('median', 'mean', 'scale', 'coefficient'))
            if not all(isfinite(value) for value in (median, mean, scale, coefficient)) or scale <= 0:
                raise ValueError('Ridge 특성의 학습 척도를 확인하세요.')
            used = filled.get(key, features[key])
            z = (used-mean)/scale
            if ((key in filled and not isclose(used, median, abs_tol=1e-9, rel_tol=1e-9))
                    or not isclose(z*coefficient, contribution, abs_tol=1e-9, rel_tol=1e-9)):
                raise ValueError('Ridge 특성의 결측 처리·표준화와 기여가 일치하지 않습니다.')
            standardization[key] = dict(used=used, mean=mean, scale=scale, z=z, coefficient=coefficient)
    return {'method': row['method'], 'center': float(center), 'upper_increment': float(row['upper_increment']),
            **{key: float(row[key]) for key in TERMS}, 'features': features,
            'filled_features': filled, 'contributions': contributions, 'standardization': standardization,
            'alpha': fit['alpha'] if fit else None}
