"""Explicit, replayable historical concentration reference; never a forecast."""
from copy import deepcopy
from datetime import date
import hashlib
import numpy as np
import pandas as pd
from .policy_history import quality_checked_observations


def annual_reference(frame, region, source_hash, as_of=None):
    data = frame.loc[frame.sgg_code.astype(str).str.zfill(5).eq(str(region))].copy()
    if data.empty:
        return None
    data['date'] = pd.to_datetime(data.date, errors='coerce')
    if (data.date.isna().any() or data.date.duplicated().any() or data.date.dt.tz is not None
            or not data.date.eq(data.date.dt.normalize()).all()):
        raise ValueError('고유한 한국시간 일별 관측이 필요합니다.')
    if 'timezone' in data and not data.timezone.eq('Asia/Seoul').all():
        raise ValueError('한국시간 관측이 필요합니다.')
    data = quality_checked_observations(data)
    data['pm25'] = pd.to_numeric(data.pm25, errors='coerce').where(lambda v: np.isfinite(v) & v.ge(0))
    for year in sorted(data.date.dt.year.unique(), reverse=True):
        if year >= (as_of or date.today()).year:
            continue
        current = data.loc[data.date.dt.year.eq(year), 'pm25'].dropna()
        expected = len(pd.date_range(f'{year}-01-01', f'{year}-12-31'))
        if len(current) / expected >= .75:
            return dict(mode='observed', region=str(region), year=int(year), mean=float(current.mean()),
                valid_days=len(current), expected_days=expected, source_hash=source_hash,
                source='AirKorea 유효 실측 일평균의 시군구 연평균',
                source_url='https://www.airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123',
                interpretation='historical_reference_not_counterfactual_or_future_prediction')
    return None


def apply_reference(profile, context):
    result = deepcopy(profile)
    if context:
        result.update(reference_pm25=context['mean'], reference_pm25_context=deepcopy(context))
    return result


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
