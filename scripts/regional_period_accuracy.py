"""Regional week/month/year accuracy of aggregated daily forecasts; no refitting."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import json
import calendar
import numpy as np
import pandas as pd
from clicomap.pipeline.common import ROOT,DATA,fingerprint,write_json,write_frame,validate_keys

SOURCE=DATA/'models/continuous_anchor_blend_v1'
OUT=DATA/'models/regional_period_accuracy_v1'
FREQUENCIES={'week':'W-SUN','month':'M','year':'Y'}


def aggregate(frame,kind):
    """Use identical observed dates for prediction and observed period means."""
    x=frame.copy();validate_keys(x)
    if not np.isfinite(x.prediction).all():raise ValueError('Missing/nonfinite forecast')
    if ((x.pm25.dropna()<0)|(~np.isfinite(x.pm25.dropna()))).any():raise ValueError('Invalid observations')
    x['year']=x.date.dt.year
    period=x.date.dt.to_period(FREQUENCIES[kind])
    x['period_start']=period.dt.start_time
    x['period_end']=period.dt.end_time.dt.normalize()
    paired=x.pm25.notna()
    x['paired_prediction']=x.prediction.where(paired)
    x['error']=(x.prediction-x.pm25).where(paired)
    x['abs_error']=x.error.abs();x['sq_error']=x.error**2
    group=x.groupby(['year','sgg_code','period_start','period_end'],sort=True)
    result=group.agg(requested_days=('date','size'),observed_days=('pm25','count'),
        observation_mean=('pm25','mean'),prediction_mean=('paired_prediction','mean'),
        daily_mae=('abs_error','mean'),daily_mse=('sq_error','mean'),daily_bias=('error','mean')).reset_index()
    result['period_days']=(result.period_end-result.period_start).dt.days+1
    result['full_calendar_period']=result.requested_days.eq(result.period_days)
    result['coverage']=result.observed_days/result.period_days
    result['eligible']=result.full_calendar_period & result.coverage.ge(.8)
    result['error']=result.prediction_mean-result.observation_mean
    result['absolute_error']=result.error.abs();result['daily_rmse']=np.sqrt(result.pop('daily_mse'))
    result['kind']=kind
    result['status']=np.select([~result.full_calendar_period,result.observed_days.eq(0),result.coverage.lt(.8)],
                              ['year_boundary_partial','no_observation','less_than_80pct_days'],default='eligible')
    # Averaging signed daily errors equals the error of paired period means.
    np.testing.assert_allclose(result.error,result.daily_bias,rtol=1e-11,atol=1e-11,equal_nan=True)
    return result


def regional_summary(periods,names):
    out=[]
    for (year,code),g in periods.groupby(['year','sgg_code']):
        annual=g.loc[g.kind.eq('year')].iloc[0]
        record={'year':year,'sgg_code':code,'observed_days':int(annual.observed_days),'day_coverage':annual.coverage,
                'daily_mae':annual.daily_mae,'daily_rmse':annual.daily_rmse,'annual_eligible':bool(annual.eligible),
                'annual_observed_mean':annual.observation_mean,'annual_predicted_mean':annual.prediction_mean,
                'annual_signed_error':annual.error,'annual_absolute_error':annual.absolute_error}
        for kind in ['week','month']:
            all_group=g.loc[g.kind.eq(kind)];valid=all_group.loc[all_group.eligible];e=valid.error
            n_complete=int(all_group.full_calendar_period.sum())
            record.update({f'{kind}_n':len(valid),f'{kind}_available_full_periods':n_complete,
                f'{kind}_summary_eligible':bool(n_complete>0 and len(valid)/n_complete>=.8),
                f'{kind}_mae':e.abs().mean(),f'{kind}_rmse':np.sqrt((e**2).mean()),f'{kind}_bias':e.mean()})
        out.append(record)
    return pd.DataFrame(out).merge(names,on='sgg_code',validate='many_to_one')


def overall(periods,regions):
    result=[]
    for (year,kind),all_group in periods.groupby(['year','kind']):
        q=all_group.loc[all_group.eligible];e=q.error
        r=regions.loc[regions.year.eq(year)]
        field='annual_absolute_error' if kind=='year' else kind+'_mae'
        eligibility='annual_eligible' if kind=='year' else kind+'_summary_eligible'
        values=r.loc[r[eligibility],field]
        result.append({'year':year,'kind':kind,'region_period_n':len(q),'regions_with_eligible_period':q.sgg_code.nunique(),
            'period_mean_mae':e.abs().mean(),'period_mean_rmse':np.sqrt((e**2).mean()),'period_mean_bias':e.mean(),
            'well_covered_regions':len(values),'regional_mae_median':values.median(),
            'regional_mae_p10':values.quantile(.1),'regional_mae_p90':values.quantile(.9),
            'regional_mae_min':values.min(),'regional_mae_max':values.max(),
            'excluded_region_periods':len(all_group)-len(q)})
    return pd.DataFrame(result)


def independent_check(raw,periods):
    """Second calculation from grouped sums (not the mean aggregation above)."""
    passed=0
    for kind,freq in FREQUENCIES.items():
        x=raw.copy();x['year']=x.date.dt.year;x['start']=x.date.dt.to_period(freq).dt.start_time
        valid=x.loc[x.pm25.notna()]
        sums=valid.groupby(['year','sgg_code','start']).agg(obs=('pm25','sum'),pred=('prediction','sum'),n=('pm25','size'))
        expected=(sums.pred-sums.obs)/sums.n
        actual=periods.loc[periods.kind.eq(kind)].set_index(['year','sgg_code','period_start'])
        np.testing.assert_allclose(actual.loc[expected.index,'error'],expected,atol=1e-11,rtol=1e-11)
        assert actual.observed_days.sum()==raw.pm25.notna().sum()
        assert actual.requested_days.sum()==len(raw)
        passed+=len(expected)
    return passed


def run():
    if OUT.exists():raise FileExistsError('Preserve prior regional analysis')
    frozen=json.loads((SOURCE/'freeze.json').read_text(encoding='utf-8'))
    paths=[SOURCE/f'additive_50_{y}.parquet' for y in [2023,2024,2025]]
    for p in paths:
        assert fingerprint(p)['sha256']==frozen['files'][p.name]['sha256']
    props=[f['properties'] for f in json.loads((DATA/'static/sgg.geojson').read_text(encoding='utf-8'))['features']]
    names=pd.DataFrame(props)[['sgg_code','sido_name','sgg_short_name']]
    names['region']=names.sido_name+' '+names.sgg_short_name
    assert names.sgg_code.nunique()==250
    write_json(OUT/'protocol.json',{'sources':[fingerprint(p) for p in paths]+[fingerprint(DATA/'static/sgg.geojson'),fingerprint(Path(__file__).resolve())],
        'model':'additive_50, frozen chronological yearly folds','years':[2023,2024,2025],
        'week':'Monday through Sunday, only whole weeks inside each evaluation year are eligible',
        'month':'calendar month','year':'calendar year',
        'matching':'Prediction and observed means use exactly the same observed dates; never impute missing targets',
        'minimum_period_coverage':.8,'minimum_regional_summary_coverage':.8,
        'annual':'One annual error per region/year, not a reliable within-region annual RMSE estimate',
        'forecast_horizon':'Aggregation of day-ahead forecasts; NOT week/month/year-ahead forecast skill',
        'intervals':'Daily interval endpoints are NOT averaged into aggregate confidence intervals',
        'scope':'2023/2024 development; reused 2025 diagnostic; no new 2026 season evaluated'})
    raw=pd.concat([pd.read_parquet(p,columns=['sgg_code','date','pm25','prediction']) for p in paths],ignore_index=True)
    validate_keys(raw);assert len(raw)==274000
    periods=pd.concat([aggregate(raw,k) for k in FREQUENCIES],ignore_index=True)
    regional=regional_summary(periods,names);pooled=overall(periods,regional)
    checked=independent_check(raw,periods)
    periods=periods.merge(names,on='sgg_code',validate='many_to_one')
    for name,frame in [('period_detail',periods),('regional_summary',regional),('overall_summary',pooled)]:
        write_frame(OUT/f'{name}.parquet',frame)
        frame.to_csv(OUT/f'{name}.csv',index=False,encoding='utf-8-sig')
    regional.loc[regional.year.eq(2025)].to_csv(OUT/'regional_summary_2025.csv',index=False,encoding='utf-8-sig')
    # Strict complete-observation sensitivity keeps the same full-period definition.
    strict=periods.copy();strict['eligible']=strict.full_calendar_period & strict.coverage.eq(1)
    strict_regional=regional_summary(strict,names)
    sensitivity=overall(strict,strict_regional)
    write_frame(OUT/'complete_days_sensitivity.parquet',sensitivity)
    write_json(OUT/'checks.json',{'input_rows':len(raw),'observed_rows':int(raw.pm25.notna().sum()),'region_year_rows':len(regional),
        'regions':int(regional.sgg_code.nunique()),'period_rows':len(periods),'independent_sum_checks':checked,
        'sources_match_frozen_predictions':True,'same_observed_dates_used':True,'all_regions_retained':True,
        'no_new_training_or_targets':True,'excluded_groups':periods.groupby(['year','kind','status']).size().rename('n').reset_index().to_dict(orient='records')})
    print(pooled.to_json(orient='records'),flush=True)
    print(regional.loc[regional.year.eq(2025),['sgg_code','region','week_n','month_n','day_coverage','daily_mae','week_mae','month_mae','annual_absolute_error']].sort_values('annual_absolute_error',ascending=False).head(15).to_json(orient='records',force_ascii=False),flush=True)


if __name__=='__main__':run()
