"""Pure future-weather feature and known-covariate contracts for the frozen study."""
from datetime import timedelta
import math

import numpy as np
import pandas as pd

from .gfs_forecast_inputs import FIELDS,target_window,utc

GRIDS=('1p00','0p25')
KNOWN=('temperature_c','wind_speed_ms')


def snapshot_features(day,records):
    expected={(grid,field) for grid in GRIDS for field in FIELDS};rows={(r['resolution'],r['field']):r for r in records}
    if len(records)!=len(rows) or set(rows)!=expected:raise ValueError('Exactly two grids and six physical fields required')
    start,_=target_window(day);valid=start+timedelta(hours=9);result={}
    for (grid,field),r in rows.items():
        if r['observed'] is not False or r['source_kind']!='archived_forecast' or r['hour']!=18 or utc(r['valid_utc'])!=valid or utc(r['object_modified'])>start:
            raise ValueError('Target weather must be an admitted forecast at09KST, not a later observation')
        value=float(r['value'])
        if not math.isfinite(value):raise ValueError('Nonfinite numerical forecast')
        result[grid+'_'+field]=value
    for grid in GRIDS:
        group=[rows[(grid,field)] for field in FIELDS]
        supports={(r['latitude'],r['longitude'],r['origin_utc'],r['valid_utc']) for r in group}
        if len(supports)!=1:raise ValueError('Future covariates must share a grid point, forecast origin and valid time')
        wind=math.hypot(result[grid+'_u10_ms'],result[grid+'_v10_ms'])
        result[grid+'_wind_speed_ms']=wind
        result[grid+'_dewpoint_depression_c']=result[grid+'_temperature_c']-result[grid+'_dewpoint_c']
        result[grid+'_ventilation_10m_pblh_proxy']=wind*result[grid+'_pblh_m']
    return result


def known_windows(history,targets,forecasts,grid,*,delay_hours=0,days=96):
    """C,97 channels: strictly past09KST observations + next09KST NWP.

    Physical report time and an assumed publication delay control the past mask.
    The reported daily label never moves when an availability scenario changes.
    """
    if grid not in (*GRIDS,'both') or delay_hours not in (0,48) or days!=96:raise ValueError('Use registered grid, delay and context')
    if any(not isinstance(f.index,pd.DatetimeIndex) or f.index.tz is not None or f.index.has_duplicates for f in (history,forecasts)):
        raise ValueError('Unique naive KST day labels are required')
    outputs=[];grids=GRIDS if grid=='both' else (grid,)
    for value in targets:
        target=pd.Timestamp(value)
        if target.tz is not None or target!=target.normalize():raise ValueError('Target must be one explicit KST calendar day')
        past=pd.date_range(target-pd.Timedelta(days=days),target-pd.Timedelta(days=1));rows=history.reindex(past)
        # A label d refers to the observation at d09KST, not d00UTC as a cutoff.
        report_time=(past.tz_localize('Asia/Seoul')+pd.Timedelta(hours=9)).tz_convert('UTC')
        cutoff=target.tz_localize('Asia/Seoul').tz_convert('UTC');available=report_time+pd.Timedelta(hours=delay_hours)<=cutoff
        channels=[]
        for prefix in grids:
            for field in KNOWN:
                values=rows[field].to_numpy(float,copy=True);values[~available]=np.nan
                if target not in forecasts.index:raise ValueError('No exact target forecast; do not carry a previous forecast forward')
                future=float(forecasts.loc[target,prefix+'_'+field])
                if not math.isfinite(future):raise ValueError('Missing registered target forecast')
                channels.append(np.r_[values,future])
        outputs.append(np.stack(channels))
    return np.stack(outputs).astype(np.float32)
