"""Additional descriptive checks; no model fitting or selection."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
import pandas as pd
from clicomap.pipeline.common import PROCESSED, write_json, write_frame, fingerprint
from scripts.audit_prediction_errors import OUT, metrics


def summarize():
    x=pd.read_parquet(OUT/'region_day_audit.parquet')
    history=pd.read_parquet(PROCESSED/'model_improvement/historic_features.parquet',columns=['date','pm25'])
    details={}
    for year,g in x.groupby('year'):
        g=g.loc[g.pm25.notna()].copy()
        g['cams_error']=g.cams_pm25_forecast-g.pm25
        g['cutoff_error']=g.pm_mean_01_20-g.pm25
        large=g.loc[g.abs_error.ge(20)]
        signal=g.loc[(g.cams_pm25_forecast-g.pm_mean_01_20).ge(20)]
        train=history.loc[history.date.dt.year.lt(year-1),'pm25'].dropna()
        details[str(year)]={'train_target_max':float(train.max()),'train_target_q999':float(train.quantile(.999)),
            'test_rows_above_train_max':int(g.pm25.gt(train.max()).sum()),
            'large_error_rows_cams_closer':int((large.cams_error.abs()<large.abs_error).sum()),
            'large_error_rows_neighbor_median_ge35':int(large.neighbor_pm25_median.ge(35).sum()),
            'large_error_rows_cutoff_missing':int(large.pm_mean_01_20.isna().sum()),
            'large_error_rows_cutoff_already_ge35':int(large.pm_mean_01_20.ge(35).sum()),
            'signal_cams_minus_cutoff_ge20':{'n':len(signal),'model_rmse':float(np.sqrt((signal.error**2).mean())),
                'cams_rmse':float(np.sqrt((signal.cams_error**2).mean())),
                'model_bias':float(signal.error.mean()),'cams_bias':float(signal.cams_error.mean()),
                'model_below_cams_rows':int(signal.prediction.lt(signal.cams_pm25_forecast).sum())},
            'large_fall':metrics(g.loc[g.rise_from_cutoff.le(-20)])}
    write_json(OUT/'signal_diagnostics.json',details)
    selected=pd.read_parquet(OUT/'selected_events.parquet')
    large=pd.read_parquet(OUT/'large_errors.parquet')
    rows=[]
    for event in selected.itertuples():
        g=large.loc[large.event_id.eq(event.event_id)]
        peak=g.loc[g.abs_error.idxmax()]
        rows.append({'event_id':event.event_id,'start':event.start,'end':event.end,'n':len(g),
            'regions':g.sgg_code.nunique(),'year_sse_share':event.year_sse_share,
            'underprediction_rows':int(g.error.lt(0).sum()),'median_neighbor_pm25':g.neighbor_pm25_median.median(),
            'median_cutoff':g.pm_mean_01_20.median(),'median_cams':g.cams_pm25_forecast.median(),
            'median_prediction':g.prediction.median(),'median_actual':g.pm25.median(),
            'median_wind':g.wind_speed_mean_ms.median(),'median_pblh':g.pblh_m.median(),
            'low_ventilation_share':g.low_ventilation_context.mean(),'rapid_rise_share':g.rise_from_cutoff.ge(20).mean(),
            'cams_closer_rows':int((abs(g.cams_pm25_forecast-g.pm25)<g.abs_error).sum()),
            'peak_region':peak.region,'peak_date':peak.date,'peak_actual':peak.pm25,'peak_prediction':peak.prediction,
            'peak_cams':peak.cams_pm25_forecast,'peak_cutoff':peak.pm_mean_01_20,'peak_station_n':peak.station_n})
    write_frame(OUT/'event_context.parquet',pd.DataFrame(rows))
    print(json.dumps(details,ensure_ascii=True),flush=True)


if __name__=='__main__':
    summarize()
