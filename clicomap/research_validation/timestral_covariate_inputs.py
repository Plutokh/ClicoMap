"""Past-only observed covariates for a registered Timestral comparison."""
import numpy as np
import pandas as pd

from .forecast_covariates import GASES, MEANS, past_covariate_windows

GAS_FIELDS=[field for field,_,_ in GASES.values()]
WEATHER_FIELDS=[field for field,*_ in MEANS.values()]
VARIANTS={
    'pm_only':dict(fields=[],delay_hours=0),
    'gases':dict(fields=GAS_FIELDS,delay_hours=0),
    'weather':dict(fields=WEATHER_FIELDS,delay_hours=0),
    'combined':dict(fields=GAS_FIELDS+WEATHER_FIELDS,delay_hours=0),
    'combined_delay48h':dict(fields=GAS_FIELDS+WEATHER_FIELDS,delay_hours=48),
}


def observed_inputs(gases,weather,target_dates,variant,window=96):
    """One region; source labels stay dates, not rows of available observations.

    Weather must already be aligned to KST input-day cutoffs and the requested
    release-delay scenario. Gas delay is applied in calendar days before windows.
    This is a release-time assumption, not certified historical availability.
    """
    if variant not in VARIANTS:raise ValueError('Unknown registered input variant')
    spec=VARIANTS[variant]
    if not spec['fields']:return None
    for table in (gases,weather):
        if not isinstance(table.index,pd.DatetimeIndex) or table.index.has_duplicates or table.index.tz is not None or not table.index.is_monotonic_increasing:
            raise ValueError('One region and unique daily covariate dates required')
    if not weather.publication_delay_hours_assumed.eq(spec['delay_hours']).all():raise ValueError('Wrong weather publication-delay scenario')
    if weather.publication_time_verified.any():raise ValueError('Observed archive cannot certify real-time availability')
    days=pd.date_range(min(gases.index.min(),weather.index.min()),max(gases.index.max(),weather.index.max()))
    gas=gases[GAS_FIELDS].reindex(days).shift(spec['delay_hours']//24)
    met=weather[WEATHER_FIELDS].reindex(days)
    data=pd.concat([gas,met],axis=1)
    result=past_covariate_windows(data,target_dates,spec['fields'],window)
    if np.isinf(result).any():raise ValueError('Invalid observed input')
    return result
