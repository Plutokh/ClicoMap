"""Lagged observed inputs for fixed nonlinear quantile-boosting candidates."""
import numpy as np
import pandas as pd

from .timestral_covariate_inputs import GAS_FIELDS,WEATHER_FIELDS,VARIANTS


def features(gases,weather,variant):
    if variant not in VARIANTS:raise ValueError('Unknown input variant')
    spec=VARIANTS[variant]
    for frame in (gases,weather):
        if not isinstance(frame.index,pd.DatetimeIndex) or frame.index.has_duplicates or not frame.index.is_monotonic_increasing or frame.index.tz is not None:
            raise ValueError('Unique daily source labels required')
        if not frame.index.equals(pd.date_range(frame.index.min(),frame.index.max())):raise ValueError('Reindex calendar gaps first')
    if not gases.index.equals(weather.index) or not weather.publication_delay_hours_assumed.eq(spec['delay_hours']).all():raise ValueError('Covariate date/delay alignment differs')
    if weather.publication_time_verified.any():raise ValueError('Historical release times unverified')
    aligned=pd.concat([gases[GAS_FIELDS].shift(spec['delay_hours']//24),weather[WEATHER_FIELDS]],axis=1)
    result=pd.DataFrame(index=gases.index)
    for field in spec['fields']:
        values=aligned[field]
        if np.isinf(values).any():raise ValueError('Infinite observed covariate')
        past=values.shift(1)
        result[field+'_latest']=past;result[field+'_previous']=values.shift(2)
        result[field+'_mean3']=past.rolling(3,min_periods=1).mean();result[field+'_mean7']=past.rolling(7,min_periods=1).mean()
        result[field+'_delta']=past-values.shift(2)
    return result
