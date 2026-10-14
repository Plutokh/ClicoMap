"""Verified chronological PM hindcasts, never an operational or policy forecast."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

REPOSITORY = Path(__file__).resolve().parents[2]
DATA = REPOSITORY / 'data/event_replay/2026-10-14/predictions.csv'
MANIFEST = DATA.with_name('prediction_sources.json')
NUMBERS = ('pm25_prediction', 'pm25_prediction_lower', 'pm25_prediction_upper', 'prediction_observed_ref')
PLOT_NUMBERS = (*NUMBERS[:3], 'prediction_error')
DATES = ('date', 'prediction_input_date', 'prediction_train_end', 'prediction_calibration_end')


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def code_digest(path):
    return hashlib.sha256(Path(path).read_bytes().replace(b'\r\n',b'\n')).hexdigest()


def validate_ledger(frame):
    frame = frame.copy(deep=True)
    required = {'sgg_code', *NUMBERS, *DATES, 'prediction_model', 'prediction_test_year',
                'prediction_status', 'prediction_inputs_imputed'}
    if not required <= set(frame):
        raise ValueError('모델 추정 원장의 필수 항목이 없습니다.')
    frame['sgg_code'] = frame.sgg_code.astype(str).str.zfill(5)
    for column in DATES:
        frame[column] = pd.to_datetime(frame[column], errors='coerce')
    if frame.date.isna().any() or frame.duplicated(['sgg_code', 'date']).any():
        raise ValueError('모델 추정 원장의 지역·날짜가 없거나 중복되었습니다.')
    for column in NUMBERS:
        frame[column] = pd.to_numeric(frame[column], errors='coerce')
        if (frame[column].notna() & (~np.isfinite(frame[column]) | frame[column].lt(0))).any():
            raise ValueError('모델 추정 원장의 농도·범위가 유효하지 않습니다.')
    present = frame.pm25_prediction.notna()
    year = pd.to_numeric(frame.prediction_test_year, errors='coerce')
    train_limit = pd.to_datetime((frame.date.dt.year-1).astype(str)+'-06-30')
    calibration_limit = pd.to_datetime((frame.date.dt.year-1).astype(str)+'-12-31')
    chronological = (year.eq(frame.date.dt.year) & frame.prediction_input_date.eq(frame.date-pd.Timedelta(days=1))
        & frame.prediction_train_end.le(train_limit) & frame.prediction_train_end.lt(frame.prediction_calibration_end)
        & frame.prediction_calibration_end.le(calibration_limit) & frame.prediction_calibration_end.lt(frame.date))
    bounds = (frame.pm25_prediction_lower.le(frame.pm25_prediction) & frame.pm25_prediction.le(frame.pm25_prediction_upper))
    models = frame.prediction_model.isin(['persistence','ridge_original_features','ridge_augmented'])
    if (present & (~chronological | ~bounds | frame.prediction_observed_ref.isna() | ~models
                   | ~frame.prediction_status.eq('evaluated') | ~frame.prediction_inputs_imputed.isin([True,False]))).any():
        raise ValueError('모델 추정의 시간 분리·관측·범위를 확인하지 못했습니다.')
    return frame


def attach_predictions(daily, predictions=None):
    """Match the evaluated target to current quality-scoped observations; keep gaps."""
    if predictions is None or predictions.empty:
        result = daily.copy(deep=True)
        for key in (*NUMBERS, *DATES[1:], 'prediction_model', 'prediction_test_year', 'prediction_inputs_imputed'):
            result[key] = pd.NaT if key in DATES else np.nan
        result['prediction_status'] = 'unavailable'
    else:
        ledger = validate_ledger(predictions).rename(columns={'sgg_code':'region'})
        result = daily.merge(ledger, on=['region','date'], how='left', validate='one_to_one')
        result['prediction_status'] = result.prediction_status.fillna('unavailable')
        present = result.pm25_prediction.notna()
        agrees = np.isclose(result.pm25, result.prediction_observed_ref, rtol=0, atol=1e-10, equal_nan=False)
        invalid = present & (~agrees | result.pm25.isna())
        result.loc[invalid, 'prediction_status'] = 'observed_reference_mismatch'
        result.loc[invalid, list(NUMBERS[:3])] = np.nan
    result['prediction_error'] = result.pm25 - result.pm25_prediction
    return result


def comparison_summary(daily):
    """Only this selected region/window; positive error means underprediction."""
    paired = daily.loc[daily.prediction_error.notna()]
    n = len(paired)
    return dict(matched_days=n, expected_days=len(daily),
        mae=float(paired.prediction_error.abs().mean()) if n else None,
        rmse=float(np.sqrt(np.mean(paired.prediction_error**2))) if n else None,
        bias=float(paired.prediction_error.mean()) if n else None,
        underpredicted_days=int(paired.prediction_error.gt(0).sum()),
        overpredicted_days=int(paired.prediction_error.lt(0).sum()),
        interval_coverage=float(paired.pm25.between(paired.pm25_prediction_lower,paired.pm25_prediction_upper).mean()) if n else None,
        imputed_days=int(paired.prediction_inputs_imputed.eq(True).sum()))


def load_prediction_replay(data_root, codes, start, end, *, data_path=DATA, manifest_path=MANIFEST):
    metadata = json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    if metadata.get('version') != 1 or metadata.get('production_enabled') is not False or metadata.get('policy_effect_validated') is not False:
        raise ValueError('모델 추정 원장의 검증 범위를 확인할 수 없습니다.')
    if digest(data_path) != metadata['ledger_sha256']:
        raise ValueError('모델 추정 원장이 확인한 출처 기록과 다릅니다.')
    for item in metadata['inputs'].values():
        if digest(Path(data_root)/item['path']) != item['sha256']:
            raise ValueError('현재 관측·기상 자료가 모델 재현에 사용한 자료와 다릅니다.')
    for name, expected in metadata['source_code_sha256'].items():
        if code_digest(REPOSITORY/name) != expected:
            raise ValueError('모델 재현 코드가 출처 기록과 다릅니다.')
    frame = pd.read_csv(data_path, dtype={'sgg_code':str}, float_precision='round_trip')
    frame = validate_ledger(frame)
    selected = frame.sgg_code.isin(codes) & frame.date.between(pd.Timestamp(start),pd.Timestamp(end))
    years = set(range(pd.Timestamp(start).year,pd.Timestamp(end).year+1))
    metadata = dict(metadata)
    metadata['folds'] = [f for f in metadata['folds'] if f['region'] in codes and f['test_year'] in years]
    metadata['exclusions'] = [f for f in metadata['exclusions'] if f['region'] in codes and f['test_year'] in years]
    return frame.loc[selected].copy(), metadata
