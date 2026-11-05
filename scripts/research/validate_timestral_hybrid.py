"""Validate the frozen 2025-proposed range on next-day 2026 winter/spring targets."""
import argparse
import io
import json
from pathlib import Path
import sys
import zipfile

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from clicomap.pipeline.common import RegionMapper
from clicomap.pipeline.observations import normalize_pm
from clicomap.research_validation.normal_context import WEATHER, features
from clicomap.research_validation.policy_reliability import Ridge, checked_panel, interval_radius
from scripts.research.compare_timestral_pm25 import ARCHIVE, EVIDENCE, WINDOW, digest, interval_score, verify

BUNDLE = ROOT / 'data/timestral_hybrid/2026-11-03'
WORK = ROOT / 'tmp/planning/hybrid58'
PROCESSED = ROOT / 'clicomap/data/processed'
REFERENCE = ROOT / 'data/timestral_hindcast/2026-11-03/paired_forecasts_2025.parquet'


def protocol():
    return json.loads((BUNDLE/'protocol.json').read_text(encoding='utf-8'))


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False)+'\n', encoding='utf-8')


def input_panel():
    historic = json.loads((EVIDENCE/'evaluation.json').read_text(encoding='utf-8'))['sources']
    spring = json.loads((ROOT/'data/pm_v4_spring_validation/2026-10-15/first_target_access.json').read_text(encoding='utf-8'))['input_hashes']
    hashes = {k.replace('\\','/'):v for k,v in (historic | spring).items()}
    history_pm = PROCESSED/'pm25_sgg_daily.parquet'
    history_weather = PROCESSED/'weather_sgg_daily.parquet'
    archive = ROOT/'tmp/planning/regional-evidence/sources/airkorea-2026-reviewed.zip'
    crosswalk = PROCESSED/'station_boundary_crosswalk.parquet'
    weather_files = [PROCESSED/'era5_validation_2026/era5_sgg_daily_kst_2026-01_2026-02.csv',
                     ROOT/'tmp/planning/regional-evidence/spring-weather/era5_sgg_daily_kst_2026-03_2026-04.csv']
    sources = {}
    for path in [history_pm,history_weather,archive,crosswalk,*weather_files]:
        key = path.relative_to(ROOT).as_posix()
        verify(path, hashes[key])
        sources[key] = hashes[key]
    mapper = RegionMapper(station_crosswalk=pd.read_parquet(crosswalk))
    daily = [pd.read_parquet(history_pm)]
    with zipfile.ZipFile(archive) as book:
        for month in range(1,5):
            member = f'2026년 {month}월.xlsx'
            print('Reading',member,flush=True)
            raw = pd.read_excel(io.BytesIO(book.read(member)),engine='calamine',
                                usecols=['지역','망','측정소코드','측정일시','PM25','주소'])
            observed, unmatched, _ = normalize_pm(raw, mapper)
            if not unmatched.empty or not (observed.date.dt.to_period('M')==f'2026-{month:02d}').all():
                raise ValueError('Monthly coverage or station mapping changed')
            daily.append(observed.assign(is_interpolated=False))
    weather = pd.concat([pd.read_parquet(history_weather), *[
        pd.read_csv(path, dtype={'sgg_code':str}, parse_dates=['date']) for path in weather_files]],ignore_index=True)
    panel, quality = checked_panel(pd.concat(daily,ignore_index=True), weather)
    return panel, sources, quality


def replay(region_panel, selected):
    # The historical benchmark adds three lags/transforms to its base feature set.
    table = region_panel.set_index('date').sort_index()
    table = table.reindex(pd.date_range(table.index.min(),'2026-05-01')).rename_axis('date').reset_index()
    target, x = features(table[['date','pm25']], table[['date',*WEATHER]])
    previous = x.pm_lag_1
    valid = target.pm25.notna() & previous.notna()
    training = valid & (x.index<'2024-07-01')
    calibration = valid & (x.index>='2024-07-01') & (x.index<'2025-01-01')
    if selected['model']=='persistence':
        center = previous.copy()
    else:
        if selected['model']=='ridge_augmented':
            x['pm_lag_3'] = target.pm25.shift(3)
            x['pm_prior_ewm_7'] = previous.ewm(span=7,min_periods=7).mean()
            met = table.set_index('date')
            for key in ['u10_ms','v10_ms','dewpoint_temperature_2m_c']:
                x[key+'_lag_1'] = met[key].shift(1)
            for key in ['pblh_m','precipitation_mm']:
                x['log_'+key+'_lag_1'] = np.log1p(x[key+'_lag_1'])
        elif selected['model']!='ridge_original_features':
            raise ValueError('Unknown archived point model')
        model = Ridge.fit(x.loc[training],target.pm25.loc[training],selected['alpha'])
        center = pd.Series(np.maximum(0.,model.predict(x)),index=x.index)
    radius = interval_radius(target.pm25.loc[calibration]-center.loc[calibration])
    threshold = target.pm25.loc[valid & (x.index<'2024-01-01')].quantile(.8)
    return pd.DataFrame(dict(observed=target.pm25,previous=previous,center=center,
                             baseline_lower=(center-radius).clip(lower=0),baseline_upper=center+radius,
                             training_p80=threshold))


def prepare():
    WORK.mkdir(parents=True,exist_ok=True)
    panel,sources,quality=input_panel()
    selections=json.loads((ARCHIVE/'model_selection.json').read_text(encoding='utf-8'))
    choices={s['region']:s['selection'] for s in selections}
    archived=pd.read_parquet(REFERENCE).set_index(['region','date']).sort_index()
    rows,contexts=[],[]
    for region,part in panel.groupby('sgg_code',sort=True):
        frame=replay(part,choices[region])
        check=frame.loc['2025'].dropna(subset=['observed','previous'])
        reference=archived.loc[region]
        if not check.index.equals(reference.index):
            raise ValueError('Archived calendar mismatch for '+region)
        np.testing.assert_allclose(check[['observed','center','baseline_lower','baseline_upper','training_p80']],
            reference[['observed','selected_pretest','selected_pretest_lower','selected_pretest_upper','training_p80']],rtol=1e-9,atol=1e-9)
        fc=frame.loc['2026'].dropna(subset=['previous'])
        pos=frame.index.get_indexer(fc.index)
        windows=np.lib.stride_tricks.sliding_window_view(frame.observed.to_numpy(),WINDOW)
        context=windows[pos-WINDOW].astype(np.float32)
        np.testing.assert_allclose(context[:,-1],fc.previous,rtol=1e-7)
        contexts.append(context)
        rows.append(fc.assign(region=region).rename_axis('date').reset_index())
    pairs=pd.concat(rows,ignore_index=True)
    if pairs.region.nunique()!=250 or len(archived)!=88914 or len(choices)!=250:
        raise ValueError('Incomplete national replay')
    pairs.to_parquet(WORK/'pairs.parquet',index=False)
    np.save(WORK/'contexts.npy',np.concatenate(contexts))
    history=panel.loc[panel.date.ge('2025-12-01'),['sgg_code','date','pm25']]
    history.rename(columns={'sgg_code':'region'}).to_parquet(WORK/'observations.parquet',index=False)
    write_json(WORK/'inputs.json',dict(source_sha256=sources,quality=quality,
        selection_sha256=digest(ARCHIVE/'model_selection.json'),archive_sha256=digest(REFERENCE),
        replayed_2025_rows=len(archived),protocol_sha256=digest(BUNDLE/'protocol.json')))
    print('Prepared',len(pairs),'forecasts including last as-of date',flush=True)


def combine(center, quantiles):
    """Translate the two native tail distances independently; concentrations start at zero."""
    center = np.asarray(center,dtype=float)
    quantiles = np.asarray(quantiles,dtype=float)
    if (quantiles.shape != (len(center),3) or not np.isfinite(quantiles).all()
            or not np.isfinite(center).all() or (center<0).any() or (np.diff(quantiles,axis=1)<0).any()):
        raise ValueError('Invalid center or unordered Timestral quantiles')
    low,median,high = quantiles.T
    return np.maximum(0.,center+(low-median)),center+(high-median)


def paired_uncertainty(test):
    """Resample 7-day blocks jointly across districts, preserving missing days."""
    dates = pd.date_range(test.date.min(),test.date.max())
    def matrix(series):
        table=test.assign(value=series).pivot(index='date',columns='region',values='value')
        return table.reindex(dates).fillna(0).to_numpy(dtype=float)

    high=test.observed.gt(test.training_p80)
    n,high_n=matrix(np.ones(len(test))),matrix(high)
    base_hit=test.observed.between(test.baseline_lower,test.baseline_upper)
    hybrid_hit=test.observed.between(test.hybrid_lower,test.hybrid_upper)
    base_high,hybrid_high=matrix(high & base_hit),matrix(high & hybrid_hit)
    delta=matrix(interval_score(test.observed,test.hybrid_lower,test.hybrid_upper)
                 -interval_score(test.observed,test.baseline_lower,test.baseline_upper))
    rng=np.random.default_rng(20261103)
    starts=rng.integers(len(dates),size=(1000,int(np.ceil(len(dates)/7))))
    indices=((starts[:,:,None]+np.arange(7))%len(dates)).reshape(1000,-1)[:,:len(dates)]
    weights=np.array([np.bincount(index,minlength=len(dates)) for index in indices],dtype=float)
    denominator=weights@high_n
    denominator[denominator==0]=np.nan
    coverage_change=np.nanmedian((weights@hybrid_high)/denominator,axis=1)-np.nanmedian((weights@base_high)/denominator,axis=1)
    valid=weights@n
    valid[valid==0]=np.nan
    score_change=np.nanmean((weights@delta)/valid,axis=1)
    return dict(block_days=7,replicates=1000,seed=20261103,
                high_coverage_delta_95=np.quantile(coverage_change,[.025,.975]).tolist(),
                interval_score_delta_95=np.quantile(score_change,[.025,.975]).tolist())


def score():
    settings = protocol()
    inputs = json.loads((WORK/'inputs.json').read_text(encoding='utf-8'))
    run = json.loads((WORK/'run.json').read_text(encoding='utf-8'))
    verify(BUNDLE/'protocol.json',inputs['protocol_sha256'])
    for file,key in [('contexts.npy','input_sha256'),('pairs.parquet','keys_sha256'),('forecasts.npy','forecast_sha256')]:
        verify(WORK/file,run[key])
    pairs = pd.read_parquet(WORK/'pairs.parquet')
    quantiles = np.load(WORK/'forecasts.npy')
    pairs['hybrid_lower'],pairs['hybrid_upper'] = combine(pairs.center,quantiles)
    pairs[['q05','q50','q95']] = quantiles
    test = pairs.loc[pairs.date.between(settings['evaluation_start'],settings['evaluation_end']) & pairs.observed.notna()].copy()
    if test.duplicated(['region','date']).any() or test.region.nunique()!=250:
        raise ValueError('Unpaired evaluation')
    records=[]
    for period,frame in [('all',test),*test.groupby(test.date.dt.strftime('%Y-%m'))]:
        for region,part in frame.groupby('region'):
            high=part.observed.gt(part.training_p80)
            for method in ('baseline','hybrid'):
                lo,hi=part[method+'_lower'],part[method+'_upper']
                hit=part.observed.between(lo,hi)
                records.append(dict(period=period,region=region,method=method,n=len(part),high_n=int(high.sum()),
                    mae=(part.center-part.observed).abs().mean(),coverage=hit.mean(),high_coverage=hit[high].mean(),
                    width=(hi-lo).mean(),interval_score=interval_score(part.observed,lo,hi).mean()))
    metrics=pd.DataFrame(records)
    by_period={}
    for period,frame in metrics.groupby('period'):
        by_period[period]={}
        for method,part in frame.groupby('method'):
            by_period[period][method]=dict(n=int(part.n.sum()),high_n=int(part.high_n.sum()),regions=len(part),
                high_regions=int(part.high_n.gt(0).sum()),mae=part.mae.mean(),coverage=part.coverage.median(),
                high_coverage=part.high_coverage.median(),interval_score=part.interval_score.mean(),width=part.width.mean())
    base,hybrid=(by_period['all'][m] for m in ('baseline','hybrid'))
    gates=dict(unchanged_center=base['mae']==hybrid['mae'],
               high_coverage=hybrid['high_coverage']-base['high_coverage']>=settings['minimum_high_coverage_gain'],
               interval_score=hybrid['interval_score']<=base['interval_score']*settings['maximum_interval_score_ratio'])
    result=dict(protocol=settings,inputs=inputs,run=run,by_period=by_period,gates={k:bool(v) for k,v in gates.items()},
                demo_eligible=all(gates.values()),historical_only=True,paired_uncertainty=paired_uncertainty(test))
    metrics.to_csv(WORK/'regional_metrics.csv',index=False)
    pairs.to_parquet(WORK/'forecast_days.parquet',index=False)
    result['files']={k:digest(WORK/k) for k in ['forecast_days.parquet','observations.parquet','regional_metrics.csv']}
    write_json(WORK/'evaluation.json',result)
    print(json.dumps(dict(all=by_period['all'],gates=result['gates']),indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=['prepare','score'])
    if parser.parse_args().stage=='prepare':
        prepare()
    else:
        score()
